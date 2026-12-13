"""Windows credential storage and the lifetime of a single desktop connection."""
import ctypes
import subprocess
import tempfile
from pathlib import Path

import pywintypes
import win32api
import win32cred
import win32job
import win32process

from connect import CLIENT, ROOT, prepare_profile, valid_key, wait_for_poll
from workers import codex_environment


class Vault:
    def __init__(self, tunnel_id):
        self.target = "AgentHub/OpenAI/" + tunnel_id

    def load(self):
        try:
            item = win32cred.CredRead(self.target, win32cred.CRED_TYPE_GENERIC)
        except pywintypes.error as e:
            if e.winerror == 1168:
                return None
            raise
        return item["CredentialBlob"].decode("utf-16-le")

    def save(self, key):
        if not valid_key(key):
            raise ValueError("运行密钥格式不正确")
        win32cred.CredWrite(dict(Type=win32cred.CRED_TYPE_GENERIC, TargetName=self.target,
                                 UserName="AgentHub", CredentialBlob=key,
                                 Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE), 0)

    def forget(self):
        try:
            win32cred.CredDelete(self.target, win32cred.CRED_TYPE_GENERIC, 0)
        except pywintypes.error as e:
            if e.winerror != 1168:
                raise


def other_client():
    """Match only this installation's tunnel client. Do not inspect credentials or arguments."""
    buf = ctypes.create_unicode_buffer(32768)
    for pid in win32process.EnumProcesses():
        if not pid:
            continue
        try:
            handle = win32api.OpenProcess(0x1000, False, pid)
        except pywintypes.error:
            continue
        try:
            length = ctypes.c_ulong(len(buf))
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(
                    ctypes.c_void_p(int(handle)), 0, buf, ctypes.byref(length)):
                if Path(buf.value) == CLIENT:
                    return True
        finally:
            handle.Close()
    return False


def lifetime_job():
    job = win32job.CreateJobObject(None, "")
    kind = win32job.JobObjectExtendedLimitInformation
    info = win32job.QueryInformationJobObject(job, kind)
    info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, kind, info)
    return job


def watch(repo, tunnel_id, key, remember, stop, post):
    """One owner. Never replay a proposal or launch a Codex worker on reconnect."""
    delay = 3
    try:
        if not valid_key(key):
            post("auth", "请填写完整的运行密钥")
            return
        if other_client():
            post("busy", "旧版隧道仍在运行，请先退出旧黑窗口，再点连接。")
            return
        with tempfile.TemporaryDirectory() as temp:
            profile = prepare_profile(temp, tunnel_id)
            url_file = Path(temp) / "health.url"
            cmd = [CLIENT, "run", *profile, "--mcp.stdio-send-initialized-notification",
                   "--health.url-file", url_file, "--control-plane.initial-poll-timeout", "3s",
                   "--log.level", "warn"]
            env = dict(codex_environment(), CONTROL_PLANE_API_KEY=key, AGENTHUB_BOUND_REPO=str(repo))
            while not stop.is_set():
                post("connecting", "正在连接 OpenAI 隧道…")
                url_file.unlink(missing_ok=True)
                job = lifetime_job()
                try:
                    proc = subprocess.Popen(cmd, env=env, creationflags=subprocess.CREATE_NO_WINDOW,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL)
                    try:
                        win32job.AssignProcessToJobObject(job, int(proc._handle))
                        if not wait_for_poll(proc, url_file, stop=stop) or stop.is_set():
                            return
                        if remember:
                            try:
                                Vault(tunnel_id).save(key)
                                post("saved", "")
                            except Exception:
                                post("warning", "本次已连接，Windows 未能保存密钥。下次需要重新输入。")
                            remember = False
                        post("online", "隧道已连接")
                        delay = 3
                        while not stop.wait(6):
                            if not wait_for_poll(proc, url_file, timeout=12, stop=stop):
                                return
                    finally:
                        if proc.poll() is None:
                            proc.terminate()
                        proc.wait(timeout=5)
                except PermissionError as error:
                    post("auth", "认证失败，请检查运行密钥和隧道权限。" if not str(error).startswith(
                        ("401", "403")) else str(error))
                    return
                except (RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
                    if str(error).startswith("429"):
                        delay = 60
                    reason = "请求限流" if str(error).startswith("429") else "连接中断，请检查网络"
                    post("retry", f"{reason}，{delay} 秒后重试")
                finally:
                    job.Close()
                if stop.wait(delay):
                    return
                delay = min(60, delay * 2)
    except Exception as error:
        post("error", f"隧道启动失败（{type(error).__name__}），请检查客户端、隧道 ID 和文件权限。")
    finally:
        post("ended", "")
