"""Static verification and isolated final project snapshots. Never execute project code."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from workers import git


def private_path(path):
    return any(p in (".ssh", ".aws", ".gnupg", ".npmrc", ".pypirc", ".netrc",
                     "credentials", "credentials.json", "id_rsa", "id_ed25519", "secrets.json",
                     "secrets.toml", "auth.json", "tunnel-id.txt")
               or (p.startswith(".env") and p not in (".env.example", ".env.sample", ".env.template"))
               or p.endswith((".pem", ".p12", ".pfx", ".key", ".kdbx"))
               for p in path.casefold().split("/"))


class Scripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.kind = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "script" and not fields.get("src"):
            self.kind = (fields.get("type") or "text/javascript").lower()

    def handle_data(self, data):
        if self.kind in ("text/javascript", "application/javascript", "module"):
            self.parts.append((data, self.kind == "module"))

    def handle_endtag(self, tag):
        if tag == "script":
            self.kind = None


def verify(changes):
    checked, skipped = [], []
    for path, text in changes.items():
        suffix = Path(path).suffix.lower()
        if suffix == ".py":
            compile(text.lstrip("\ufeff"), path, "exec", dont_inherit=True)
        elif suffix == ".json":
            json.loads(text.lstrip("\ufeff"))
        elif suffix in (".js", ".cjs", ".mjs", ".html", ".htm"):
            parts = [(text, suffix != ".cjs")]
            if suffix in (".html", ".htm"):
                parser = Scripts()
                parser.feed(text)
                parser.close()
                parts = parser.parts
            node = shutil.which("node.exe")
            if not node or not parts:
                skipped.append(path)
                continue
            for source, module in parts:
                env = {k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT","TEMP","TMP")}
                result = subprocess.run([node, "--check", "--input-type=" + ("module" if module else "commonjs"), "-"],
                                        cwd=Path(__file__).parent, input=source.encode(), capture_output=True,
                                        env=env, timeout=15, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                if result.returncode:
                    raise ValueError(f"{path} JS 语法检查失败\n{result.stderr.decode('utf8','replace')[:700]}")
        else:
            skipped.append(path)
            continue
        checked.append(path)
    return "仅检查语法（HTML 仅内联 JS）：" + ("、".join(checked) or "无") + (
        "。未检查：" + "、".join(skipped) if skipped else "") + "。未执行项目代码或功能测试。"


def token(record):
    digest = hashlib.sha256(record["base"].encode() + record["patch"] + record["report"].encode()).hexdigest()
    return f"deliver-{record['id']}-{digest[:16]}"


def folder(hub, job):
    return hub.state / str(int(job)) / "成品"


def publish(hub, record, changes, summary, validate):
    destination = folder(hub, record["id"])
    destination.parent.mkdir(exist_ok=True, parents=True)
    if destination.exists():
        raise ValueError("交付目录已存在，拒绝覆盖")
    if hub.head() != record["base"]:
        raise ValueError("基线已改变，请基于最新提交重新派工")
    checks = verify(changes)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        root = Path(tmp) / "snapshot"
        root.mkdir()
        omitted = []
        if changes:
            items = {}
            for entry in git(hub.repo, "ls-tree", "-r", "-z", "-l", record["base"]).split(b"\0"):
                if not entry:
                    continue
                meta, raw = entry.split(b"\t", 1)
                name = raw.decode()
                mode, kind, oid, size = meta.split()
                if mode not in (b"100644", b"100755") or private_path(name):
                    omitted.append(name)
                    continue
                validate(name)
                if name not in changes:
                    items[name] = (oid, int(size))
            if sum(v[1] for v in items.values()) > 1024**3 or len(items) > 50000:
                raise ValueError("项目超过本机快照上限（1 GiB 或 5 万个文件），请缩小项目")
            # Use only object IDs obtained from Git. No checkout hooks, filters or links.
            with tempfile.TemporaryFile() as requests:
                requests.writelines(oid + b"\n" for oid, _ in items.values())
                requests.seek(0)
                with subprocess.Popen(["git", "-C", str(hub.repo), "cat-file", "--batch"],
                                      stdin=requests, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as proc:
                    try:
                        for name, (oid, size) in items.items():
                            header = proc.stdout.readline().split()
                            if header != [oid,b"blob",str(size).encode()]:
                                raise ValueError("读取 Git 快照失败")
                            path = root / name
                            path.parent.mkdir(parents=True,exist_ok=True)
                            with path.open("xb") as out:
                                left = size
                                while left:
                                    chunk = proc.stdout.read(min(left, 512*1024))
                                    if not chunk:
                                        raise ValueError("Git 对象不完整")
                                    out.write(chunk)
                                    left -= len(chunk)
                            if proc.stdout.read(1) != b"\n":
                                raise ValueError("Git 对象格式错误")
                    finally:
                        proc.stdout.close()
                        if proc.wait(timeout=8):
                            raise ValueError("Git 导出失败")
            for name, text in changes.items():
                validate(name)
                path = root / name
                path.parent.mkdir(parents=True,exist_ok=True)
                with path.open("xb") as f:
                    f.write(text.encode())
        info = f"# 交付说明\n\n{summary}\n\n## 本机校验\n\n{checks}\n\n基线 {record['base']}\n"
        if omitted:
            info += f"\n已跳过 {len(omitted)} 个敏感路径、符号链接或子模块。"
        if not changes:
            info += "\n\n## 分析报告\n\n" + record["report"]
        (destination.parent / "交付说明.md" if changes else root / "交付说明.md").write_text(info,encoding="utf8")
        root.rename(destination)
    return checks, len(omitted)
