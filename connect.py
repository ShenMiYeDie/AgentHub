"""Start the official tunnel client with an ephemeral profile and a masked runtime key."""
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from tkinter import simpledialog

import httpx

ROOT = Path(__file__).resolve().parent
CLIENT = ROOT / "tunnel" / "tunnel-client.exe"


def prepare_profile(directory, tunnel_id):
    if not re.fullmatch("tunnel_[a-fA-F0-9]{32}", tunnel_id):
        raise ValueError("请填写 Platform 提供的 tunnel_ 开头的隧道 ID")
    command = subprocess.list2cmdline([Path(sys.executable).with_name("python.exe").as_posix(), (ROOT / "hub.py").as_posix(), "serve"])
    profile = ["--profile-dir", directory, "--profile", "agenthub"]
    subprocess.run([CLIENT, "init", *profile, "--sample", "sample_mcp_stdio_local",
                    "--tunnel-id", tunnel_id, "--mcp-command", command,
                    "--health-listen-addr", "127.0.0.1:0"], check=True, stdout=subprocess.DEVNULL, timeout=20,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    return profile


def valid_key(key):
    return bool(re.fullmatch(r"sk-[A-Za-z0-9_-]{20,}", key) and not key.startswith("sk-admin"))


def runtime_environment():
    while True:
        key = simpledialog.askstring(
            "AgentHub · 连接 OpenAI",
            "请粘贴完整的 Platform 运行密钥（sk- 开头）。\n"
            "请使用原始密钥，列表中带省略号的预览无法使用。\n"
            "密钥仅用于本次连接，取消可退出。", show="*")
        if key is None:
            raise SystemExit(0)
        key = key.strip()
        if valid_key(key):
            env = dict(os.environ, CONTROL_PLANE_API_KEY=key)
            env.pop("OPENAI_ADMIN_KEY", None)
            return env
        print("密钥格式不完整或类型不符，请复制原始运行密钥。")


def wait_for_poll(tunnel, url_file, timeout=55, stop=None):
    """A ready local MCP process can still receive 401 on every remote poll."""
    deadline = time.monotonic() + timeout
    last_status = None
    with httpx.Client(trust_env=False, timeout=2) as client:
        while time.monotonic() < deadline:
            if tunnel.poll() is not None:
                raise RuntimeError("隧道启动失败，请查看上方客户端提示。")
            if stop is not None:
                if stop.wait(0.5):
                    return False
            else:
                time.sleep(0.5)
            if not url_file.exists():
                continue
            url = url_file.read_text(encoding="utf-8").strip().rstrip("/")
            if not re.fullmatch(r"http://127[.]0[.]0[.]1:[0-9]+", url):
                continue
            try:
                health = client.get(url + "/health?details=true").json()
            except (httpx.TransportError, ValueError):
                continue
            details = health.get("components", {}).get("control-plane", {}).get("details", {})
            last_status = details.get("http_status")
            if last_status == 401:
                raise PermissionError("401  OpenAI 未接受运行密钥，请核对原始密钥和所属组织。")
            if last_status == 403:
                raise PermissionError("403  请核对运行密钥及账号的 Tunnels Read 和 Use 权限。")
            if last_status == 429:
                raise RuntimeError("429  隧道轮询受到速率限制，请稍后再启动。")
            if health.get("ready") and details.get("last_success") and not details.get("consecutive_failures"):
                return True
    raise RuntimeError(f"尚未确认隧道成功轮询，HTTP 状态为 {last_status or '未知'}。")


@contextmanager
def connect():
    saved = ROOT / "tunnel-id.txt"
    tunnel_id = saved.read_text(encoding="utf-8-sig").strip() if saved.exists() else input("Tunnel ID  ").strip()
    print(f"AgentHub 专用隧道  {tunnel_id}")
    with tempfile.TemporaryDirectory() as temp:
        profile = prepare_profile(temp, tunnel_id)
        print("在 https://platform.openai.com/settings/organization/api-keys 获取运行密钥。")
        url_file = Path(temp) / "health.url"
        command = [CLIENT, "run", *profile, "--mcp.stdio-send-initialized-notification",
                   "--health.url-file", url_file, "--control-plane.initial-poll-timeout", "3s",
                   "--log.level", "warn"]
        while True:
            env = runtime_environment()
            url_file.unlink(missing_ok=True)
            print("正在验证隧道轮询，请稍候…", flush=True)
            with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL) as tunnel:
                try:
                    try:
                        wait_for_poll(tunnel, url_file)
                    except PermissionError as error:
                        tunnel.terminate()
                        print(error, flush=True)
                        if input("回车重新输入密钥，Q 退出  ").strip().lower() == "q":
                            raise SystemExit(1)
                        continue
                    print("AgentHub 已连接，OpenAI 隧道轮询成功。", flush=True)
                    yield tunnel
                    return
                finally:
                    if tunnel.poll() is None:
                        tunnel.terminate()
