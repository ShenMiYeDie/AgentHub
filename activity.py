"""Local, per-agent event journal. Record only public progress and validated responses."""
from datetime import datetime
import json
from pathlib import Path
import re
import uuid

PREF = Path(__file__).resolve().parent / "state" / "native-sessions.txt"


def keep_sessions():
    return not PREF.exists() or PREF.read_text(encoding="ascii").strip() == "on"


def set_sessions(on):
    PREF.parent.mkdir(exist_ok=True)
    PREF.write_text("on" if on else "off", encoding="ascii")


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS events(
        seq INTEGER PRIMARY KEY, job INTEGER NOT NULL, slot INTEGER NOT NULL,
        at TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS events_lookup ON events(job,slot,seq)")


def note(hub, job, slot, kind, body):
    if kind not in ("reply", "submission"):
        body = re.sub(r"sk-[\w-]{18,}", "[密钥已隐藏]", str(body))
    with hub.db() as db:
        db.execute("INSERT INTO events(job,slot,at,kind,body) VALUES (?,?,?,?,?)",
                   (job, slot, datetime.now().astimezone().isoformat(timespec="seconds"), kind, body))


def stream(hub, job, slot):
    with hub.db() as db:
        return db.execute("SELECT * FROM events WHERE job=? AND slot=? ORDER BY seq", (job,slot)).fetchall()


def progress(event, emit, keep):
    kind = event.get("type")
    if kind == "thread.started":
        if keep:
            try:
                key = str(uuid.UUID(event.get("thread_id", "")))
            except (ValueError, TypeError, AttributeError):
                return
            emit("session", key)
        else:
            emit("status", "已启动临时会话")
    elif kind == "turn.started":
        emit("status", "Codex 已接收指令，正在处理")
    elif kind == "turn.completed":
        usage = event.get("usage") or {}
        counts = [f"{label} {usage[key]}" for key, label in
                  (("input_tokens", "输入"), ("output_tokens", "输出"))
                  if isinstance(usage.get(key), int)]
        emit("status", "本轮返回" + (" · " + " / ".join(counts) + " tokens" if counts else ""))
    elif kind == "error":
        emit("status", str(event.get("message") or "CLI 返回错误")[:800])
    elif kind in ("item.started", "item.completed"):
        item = event.get("item", {})
        item_type = item.get("type")
        if item_type == "agent_message" and kind == "item.completed":
            text = item.get("text", "")
            if text and not text.lstrip().startswith(("{", "[")):
                emit("message", text[:12000])
        elif item_type in ("command_execution", "file_change", "mcp_tool_call", "web_search"):
            emit("status", item_type + (" 开始" if kind == "item.started" else " 结束"))


def run_one(hub, job, slot, task, context, worker, keep):
    def emit(kind, body):
        note(hub, job, slot, kind, body)
    emit("start", "开始执行")
    try:
        answer = worker(task, context, emit=emit, keep=keep)
        emit("reply", answer.model_dump_json())
        if answer.blocked or (task["outputs"] and not answer.changes):
            emit("failed", "受阻或缺少输出")
        else:
            emit("done", "已返回结果")
        return answer
    except Exception as exc:
        emit("failed", str(exc)[:1800])
        raise
