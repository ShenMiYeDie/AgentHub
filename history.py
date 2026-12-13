"""Local live history for a batch. No model calls; the desktop keeps dispatching."""
import json
import os
import re
import uuid

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QLabel, QMessageBox,
                               QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget)
import activity
import delivery
from hub import safe_display


def legacy_parts(row, tasks):
    # The old writer appended reports in assignment order, even for repeated roles.
    parts = re.split(r"(?m)^### (core|ui|tests|inspect)(?: 失败)?\s*$", row["report"])
    if parts[1::2] != [t["role"] for t in tasks]:
        return []
    return [s.strip() for s in parts[2::2]]


def local_text(text):
    return safe_display(str(text))


def viewer():
    text = QPlainTextEdit()
    text.setReadOnly(True)
    return text


def show_text(widget, value):
    if widget.toPlainText() == value:
        return
    bar = widget.verticalScrollBar()
    position = bar.value()
    follow = bar.maximum() > 0 and position == bar.maximum()
    widget.setPlainText(value)
    bar.setValue(bar.maximum() if follow else position)


class History(QDialog):
    def __init__(self, parent, hub, job, status, describe):
        super().__init__(parent)
        self.hub, self.status, self.describe = hub, status, describe
        self.resize(905, 660)
        self.setMinimumSize(680, 490)
        self.setWindowTitle("AgentHub · 协作记录")
        self.setStyleSheet("""
            QTabWidget::pane {border:0; margin-top:6px;}
            QTabBar::tab {background:#e3eaf3; padding:9px 16px; margin-right:3px; border-radius:6px;}
            QTabBar::tab:selected {background:#006c64; color:white;}
            QPlainTextEdit {padding:12px; font-size:14px; selection-background-color:#00786e;}
        """)
        body = QVBoxLayout(self)
        body.setContentsMargins(20,18,20,18)
        body.setSpacing(12)
        top = QHBoxLayout()
        self.batch = QComboBox()
        self.batch.setMinimumWidth(275)
        self.batch.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.status_line = QLabel()
        self.status_line.setTextFormat(Qt.PlainText)
        top.addWidget(self.batch,1)
        top.addWidget(self.status_line)
        body.addLayout(top)
        self.tabs = QTabWidget()
        body.addWidget(self.tabs,1)
        self.hint = QLabel("工作记录仅在本机查看。公开消息到达时自动更新。")
        self.hint.setObjectName("muted")
        self.hint.setWordWrap(True)
        body.addWidget(self.hint)
        buttons = QHBoxLayout()
        body.addLayout(buttons)
        self.native = QPushButton("在 Codex 打开")
        self.resume = QPushButton("复制续聊命令")
        self.native.clicked.connect(self.open_native)
        self.resume.clicked.connect(self.copy_command)
        buttons.addWidget(self.native)
        buttons.addWidget(self.resume)
        buttons.addStretch()
        self.open_final = QPushButton("打开这版成品")
        self.open_final.clicked.connect(lambda: parent.open_delivery(self.job))
        buttons.addWidget(self.open_final)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        for btn in (self.native,self.resume,self.open_final,close):
            btn.setAutoDefault(False)
        self.job = job
        self.stamp = None
        self.thread_id = None
        self.batch.currentIndexChanged.connect(self.choose)
        self.tabs.currentChanged.connect(self.controls)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.finished.connect(self.timer.stop)
        self.refresh()
        self.timer.start(900)

    def choose(self, index):
        if index >= 0:
            self.job = self.batch.itemData(index)
            self.stamp = None
            self.refresh()

    def controls(self, *args):
        idx = self.tabs.currentIndex()
        active = 1 <= idx <= len(getattr(self,"agents",[]))
        self.thread_id = getattr(self, "threads", {}).get(idx)
        self.native.setVisible(active)
        self.resume.setVisible(active)
        self.native.setEnabled(bool(self.thread_id))
        self.resume.setEnabled(bool(self.thread_id))
        if active:
            self.hint.setText(self.notes.get(idx, "等待 Agent 返回公开消息…"))
        else:
            self.hint.setText("只展示 AgentHub 收到的派工、回复和审查记录。历史批次可从上方列表切换。")

    def open_native(self):
        if self.thread_id:
            try:
                os.startfile("codex://threads/" + str(uuid.UUID(self.thread_id)))
            except OSError:
                QMessageBox.information(self, "无法打开会话", "请改用「复制续聊命令」，在终端中运行。")

    def copy_command(self):
        if self.thread_id:
            key = str(uuid.UUID(self.thread_id))
            command = f'codex resume --include-non-interactive --sandbox read-only {key}'
            QApplication.clipboard().setText(command)
            self.hint.setText("已复制。建议在任务结束后粘贴到终端。手动追问的内容不会自动回写给网页版。")

    def rebuild(self, tasks):
        self.tabs.blockSignals(True)
        while self.tabs.count():
            w = self.tabs.widget(0)
            self.tabs.removeTab(0)
            w.deleteLater()
        self.threads, self.notes = {}, {}
        self.overview = viewer()
        self.tabs.addTab(self.overview,"概览")
        self.agents = []
        for i,t in enumerate(tasks):
            w = viewer()
            self.agents.append(w)
            self.tabs.addTab(w, f"Agent {chr(65 + i)}")
        self.review = viewer()
        self.tabs.addTab(self.review,"审查与返工")
        self.files = QComboBox()
        self.files.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.files.currentIndexChanged.connect(self.load_file)
        self.preview = viewer()
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0,0,0,0)
        layout.addWidget(self.files)
        layout.addWidget(self.preview,1)
        self.tabs.addTab(widget,"输出文件")
        self.tabs.blockSignals(False)

    def load_file(self,*args):
        key = self.files.currentData()
        self.preview.setPlainText(self.content.get(key,"暂无文件。"))

    def refresh(self):
        with self.hub.db() as db:
            tip = db.execute("SELECT MAX(id),count(*) FROM jobs").fetchone()
            seq = db.execute("SELECT max(seq) FROM events WHERE job=?", (self.job,)).fetchone()[0]
            status = db.execute("SELECT status FROM jobs WHERE id=?", (self.job,)).fetchone()[0]
            stamp = (self.job,tuple(tip),seq,status)
            if stamp == self.stamp:
                return
            rows = db.execute("""SELECT id,status,created,json_extract(proposal,'$.goal') AS goal,
                   json_extract(proposal,'$.parent') AS parent, json_extract(proposal,'$.review_note') AS note
                   FROM jobs ORDER BY id DESC""").fetchall()
        rebuild = not self.stamp or self.stamp[0] != self.job
        self.stamp = stamp
        self.batch.blockSignals(True)
        self.batch.clear()
        for entry in rows:
            self.batch.addItem(f"#{entry['id']}   {local_text(entry['goal'])[:68]}", entry["id"])
        self.batch.setCurrentIndex(self.batch.findData(self.job))
        self.batch.blockSignals(False)
        row = self.hub.row(self.job)
        plan = json.loads(row["proposal"])
        tasks = plan["tasks"]
        if rebuild:
            self.rebuild(tasks)
        settings = self.hub.settings(self.job) or []
        self.status_line.setText(f"{self.hub.repo.name}   /   {self.status.get(row['status'], row['status'])}")
        self.open_final.setVisible(row["status"] == "delivered")
        self.content = {}
        legacy = legacy_parts(row,tasks)
        overview = [self.describe(self.hub,row), "\n批次报告", row["report"] or "尚未汇总，请点各 Agent 查看进展。"]
        show_text(self.overview,local_text("\n".join(overview)))
        changed = json.loads(row["changes"])
        for i,task in enumerate(tasks,1):
            events = activity.stream(self.hub,self.job,i)
            opts = settings[i-1] if i <= len(settings) else {}
            profile = f"{opts['model']} / {opts['reasoning_effort']}" if opts else "未记录模型"
            name = chr(64+i)
            lines = [f"Agent {name}    {task['role']}    ·    {profile}", "",
                     "GPT 派工", task["instruction"], "",
                     "计划输出    " + ("、".join(task["outputs"]) or "无"),""]
            self.notes[i] = "接收公开进度和最终答复。若 CLI 没有发出中间消息，处理时只显示状态。"
            for event in events:
                kind, body = event["kind"],event["body"]
                prefix = event["at"][11:19] + "    "
                if kind == "session":
                    self.threads[i] = body
                    self.notes[i] = "会话 " + body + "    ·    建议在任务结束后续聊"
                    body = "已建立 Codex 会话"
                elif kind == "reply":
                    reply = json.loads(body)
                    for change in reply["changes"]:
                        self.content[f"{name}   /   {change['path']}"] = change["text"]
                    body = "Codex 回复\n" + reply["report"]
                    if reply["changes"]:
                        body += "\n\n已返回    " + "、".join(x["path"] for x in reply["changes"])
                elif kind == "message":
                    body = "Codex 消息\n" + body
                lines.extend([prefix + body, ""])
            if not events:
                if row["status"] in ("queued","running"):
                    lines.append("等待启动或准备输入文件…")
                else:
                    self.notes[i] = "旧版没有保存原生会话或逐条进度。内容来自当时的派工和批次报告。"
                    part = legacy[i-1] if legacy else "未保存可单独对应的回复，请查看概览。"
                    if "timed out after 1800 seconds" in part:
                        part = "运行超过 30 分钟，已超时。完整错误见概览。"
                    lines.extend(["历史报告摘录", part])
            latest = events[-1]["kind"] if events else None
            suffix = {"done":"完成","failed":"受阻"}.get(latest, "处理中" if events and status=="running" else task["role"])
            self.tabs.setTabText(i, f"{name} · {suffix}")
            show_text(self.agents[i-1],local_text("\n".join(lines)))
        live_paths = {key.split("   /   ",1)[1] for key in self.content}
        for path,text in changed.items():
            if path not in live_paths:
                label = "累计候选"
                self.content[f"{label}   /   {path}"] = text
        if row["patch"]:
            self.content["累计补丁   /   candidate.patch"] = row["patch"].decode("utf-8","replace")
        selected = self.files.currentData()
        self.files.blockSignals(True)
        self.files.clear()
        for key in self.content:
            self.files.addItem(key,key)
        self.files.setCurrentIndex(max(0,self.files.findData(selected)))
        self.files.blockSignals(False)
        if rebuild or selected != self.files.currentData() or (selected and self.content.get(selected) != self.preview.toPlainText()):
            self.load_file()
        chain = []
        related = {self.job}
        for entry in rows:
            if entry["id"] in related and entry["parent"]:
                related.add(entry["parent"])
        for entry in reversed(rows):
            if entry["parent"] in related:
                related.add(entry["id"])
            if entry["id"] not in related:
                continue
            tag = "   ·   当前" if entry["id"] == self.job else ""
            source = f"从 #{entry['parent']} 接续" if entry["parent"] else "首次派工"
            chain.append(f"#{entry['id']}    {source}    ·    {self.status.get(entry['status'],'')}{tag}")
            if entry["note"]:
                chain.append("GPT 审查意见\n" + entry["note"])
            chain.extend([entry["goal"],""])
            for e in activity.stream(self.hub,entry["id"],0):
                if e["kind"] == "delivery":
                    chain.extend(["GPT 交付说明", e["body"], ""])
            if entry["status"] == "delivered":
                directory = delivery.folder(self.hub, entry["id"])
                chain.append(f"成品目录    {directory}\n")
        chain.append("仅记录网页端实际提交的审查意见、返工目标和交付说明。可在顶部选择相关批次查看原始指令。")
        show_text(self.review,local_text("\n".join(chain)))
        self.controls()
