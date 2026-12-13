"""AgentHub desktop. Qt widgets live on the UI thread, the tunnel and approved jobs do not."""
import os
import delivery
from pathlib import Path
import activity
import projects
from history import History
import model_settings as models
import json
import queue
import sys
import threading

import win32api
import win32event
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QInputDialog, QComboBox, QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QSystemTrayIcon, QVBoxLayout, QWidget,
)

from hub import CONFIG, ROOT, Hub, Proposal, safe_display
from session import Vault, other_client, valid_key, watch

STYLE = """
QWidget {color:#162943; font: 14px "Microsoft YaHei UI";}
QMainWindow,QDialog {background:#f3f6fa;}
QFrame#panel,QListWidget,QPlainTextEdit,QLineEdit {background:white; border:1px solid #dae3ee; border-radius:10px;}
QLabel {background:transparent;}
QLabel#brand {font:bold 24px "Segoe UI"; color:#122846;}
QLabel#title {font:bold 17px "Microsoft YaHei UI";}
QLabel#muted {color:#516783; font-size:13px;}
QPushButton {background:#fff; padding:7px 14px; border:1px solid #cad6e3; border-radius:7px;}
QPushButton:hover {background:#e9f1f8;}
QPushButton#primary {background:#006c64; color:white; border-color:#006c64;}
QPushButton#primary:hover {background:#005651;}
QPushButton#light {background:transparent; color:#365c80; border:0;}
QPushButton:disabled,QPushButton#primary:disabled {background:#e7edf3; color:#748399; border-color:#e7edf3;}
QLineEdit {padding:9px; border-radius:6px;}
QComboBox {background:#f7fafc; padding:6px 10px; border:1px solid #cad6e3; border-radius:6px;}
QComboBox:hover {border-color:#006c64;}
QComboBox QAbstractItemView {background:white; selection-background-color:#d6f2ec; selection-color:#075f59;}
QCheckBox {spacing:7px;}
QListWidget,QPlainTextEdit {padding:7px;}
QListWidget::item {padding:10px; border-radius:6px;}
QListWidget::item:selected {background:#e3f3f1;color:#075f59;}
QMenu {background:white; padding:6px;}
QMenu::item {padding:7px 20px;}
QMenu::item:selected {background:#e3f3f1;}
"""
STATUS = dict(pending="旧版未执行", queued="已排队", running="开发中", review="交给 GPT 审查",
              rejected="已拒绝", blocked="需 GPT 调整", publishing="正在打包", delivered="已交付")
HELP = """先开 Clash，再启动 AgentHub。显示“隧道已连接”后，在网页版 ChatGPT 选择 @AgentHub，直接描述最终想要的成品。

新建项目会自动建立 Git 仓库和首次提交。「切换项目」也能接入已有文件夹。双击任一批次查看 Agent 的指令、实时消息、文件及审查记录。保留原生会话时，Codex 会在本机保存包含文件快照的输入。\n\n推荐说法
“请确认项目后自行派工、检查和返工。完成后使用 delivery_plan 交付成品，只向我说明如何体验、验证结果和遗留问题。”

模型和推理强度在桌面修改后自动保存，所有项目的新任务立即生效。勾选「允许提高强度」时，网页端只能使用相同模型且强度不低于你的选择。取消勾选即可锁定强度。已排队的任务不变。\n\n本机自动执行新任务，每批最多 3 个 Codex 任务，消耗 ChatGPT 账户额度或可用积分。请只连接你信任的工作区和项目。网页版可以选择本项目的已提交文件交给 Codex，读取任务、报告及补丁。

已交付后点‘打开成品’，原仓库保持原样。静态检查不会自动运行项目代码。网页版需主动查询结果，聊天停止时可以让它继续上次的任务。

关闭窗口收起到托盘。断开可暂停后续调度，已经启动的本机任务继续运行。"""


def icon():
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#006c64"))
    p.drawRoundedRect(0, 0, 64, 64, 15, 15)
    p.setPen(QPen(QColor("#ffffff"), 5))
    p.drawLine(17, 44, 32, 17)
    p.drawLine(32, 17, 47, 44)
    p.drawLine(17, 44, 47, 44)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#a4f5d3"))
    for x, y in [(17, 44), (32, 17), (47, 44)]:
        p.drawEllipse(x-7, y-7, 14, 14)
    p.end()
    return QIcon(pix)


def label(text, name=""):
    obj = QLabel()
    obj.setTextFormat(Qt.PlainText)
    obj.setObjectName(name)
    obj.setText(text)
    return obj


def button(text, action, name=""):
    obj = QPushButton(text)
    obj.setObjectName(name)
    obj.setAutoDefault(False)
    obj.clicked.connect(lambda: action())
    return obj


def row(layout, *items):
    group = QHBoxLayout()
    group.setSpacing(9)
    for item in items:
        if item is None:
            group.addStretch()
        else:
            group.addWidget(item)
    layout.addLayout(group)


def decision_text(hub, record):
    plan = Proposal.model_validate_json(record["proposal"])
    msg = [f"仓库    {hub.repo}", f"提交    {record['base']}", f"目标    {plan.goal}",
           "共享输入    " + ("、".join(plan.files) or "无")]
    if plan.include_tree:
        msg.append("还将发送前 500 个已跟踪文件名。")
    if plan.parent:
        parent = hub.row(plan.parent)
        msg.append(f"继承任务 #{plan.parent} 的报告和候选文件    " +
                   ("、".join(json.loads(parent["changes"])) or "无"))
    for i, t in enumerate(plan.tasks, 1):
        msg.extend(["", f"{i}  /  {t.role}", t.instruction, "允许修改    " + ("、".join(t.outputs) or "无")])
    msg.extend(["", "所有子任务共享上述材料和输出文件原文。结果供网页端读取，不自动合并或跑测试。"])
    return safe_display("\n".join(msg))


class Window(QMainWindow):
    def __init__(self, hub, tunnel_id, wake=None):
        super().__init__()
        self.hub, self.tid, self.wake = hub, tunnel_id, wake
        self.vault = Vault(tunnel_id)
        self.events = queue.Queue()
        self.stop = self.running = self.dialog = self.next_hub = None
        self.closing = self.online = self.pending_forget = False
        self.delivered = None
        self.last = None
        self.setWindowTitle("AgentHub · 本机调度")
        self.resize(815, 680)
        self.setMinimumSize(685, 525)
        body = QWidget()
        self.setCentralWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(14)
        mark = label("")
        mark.setPixmap(self.windowIcon().pixmap(32, 32))
        self.state = label("尚未连接")
        row(layout, mark, label("AgentHub", "brand"), None, self.state,
            button("使用说明", lambda: QMessageBox.information(self, "怎样使用 AgentHub", HELP), "light"))

        card = QFrame()
        card.setObjectName("panel")
        panel = QVBoxLayout(card)
        panel.setContentsMargins(18, 15, 18, 16)
        self.project = label(hub.repo.name, "title")
        self.path = label(str(hub.repo), "muted")
        self.path.setWordWrap(True)
        self.new_project = button("新建项目", self.create_project)
        self.switch = button("切换项目", self.select_project)
        self.link = button("连接", self.toggle, "primary")
        row(panel, self.project, None, self.new_project, self.switch, self.link)
        panel.addWidget(self.path)
        self.login = QLineEdit()
        self.login.setPlaceholderText("粘贴 sk- 开头的隧道运行密钥，然后点右上方「连接」")
        self.login.setMaxLength(1000)
        self.login.setEchoMode(QLineEdit.Password)
        self.login.returnPressed.connect(self.toggle)
        panel.addWidget(self.login)
        self.note = label("首次连接成功后，密钥将保存在当前账户的 Windows 凭据管理器中。", "muted")
        self.note.setWordWrap(True)
        panel.addWidget(self.note)
        layout.addWidget(card)

        settings = QFrame()
        settings.setObjectName("panel")
        group = QVBoxLayout(settings)
        group.setContentsMargins(18, 13, 18, 13)
        self.model = QComboBox()
        self.model.setMinimumWidth(172)
        self.effort = QComboBox()
        self.effort.setMinimumWidth(103)
        self.raise_ok = QCheckBox("允许提高强度")
        self.raise_ok.setToolTip("让网页端在同一模型上选更高的推理强度。取消勾选可锁定当前档位。")
        self.policy_note = label("", "muted")
        self.policy_note.setWordWrap(True)
        row(group, label("Codex 模型"), self.model, None, label("推理强度"), self.effort, None, self.raise_ok)
        group.addWidget(self.policy_note)
        layout.addWidget(settings)
        self.catalog = models.catalog()
        for slug in self.catalog:
            self.model.addItem(slug.replace("gpt-", "GPT-").rsplit("-",1)[0]+" "+slug.rsplit("-",1)[1].title(), slug)
        self.load_prefs()
        self.model.currentIndexChanged.connect(self.change_model)
        self.effort.currentIndexChanged.connect(self.save_prefs)
        self.raise_ok.toggled.connect(self.save_prefs)

        self.count = label("", "muted")
        self.native_toggle = QCheckBox("保留 Codex 会话")
        self.native_toggle.setChecked(activity.keep_sessions())
        self.native_toggle.setToolTip("新任务会在本机 Codex 历史中保留包含输入文件的会话。关闭后仅保留 AgentHub 工作记录。")
        self.native_toggle.toggled.connect(self.change_sessions)
        self.open_job = button("协作记录", self.details)
        self.open_final = button("打开成品", self.open_delivery, "primary")
        self.open_final.setEnabled(False)
        row(layout, label("自动协作", "title"), self.count, None, self.native_toggle, self.open_job, self.open_final)
        self.jobs = QListWidget()
        self.jobs.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.jobs.setTextElideMode(Qt.ElideRight)
        self.jobs.itemDoubleClicked.connect(lambda item: self.details())
        layout.addWidget(self.jobs, 1)
        self.footer = label("自动派工消耗 Codex 额度，成品单独保存。", "muted")
        self.footer.setWordWrap(True)
        self.footer.setMinimumWidth(280)
        self.reset = button("忘记密钥", self.forget, "light")
        row(layout, self.footer, self.reset, button("收起到托盘", self.hide_tray),
            button("退出", self.exit_app))
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.menu = QMenu(self)
        self.menu.addAction("打开 AgentHub", self.reveal)
        self.menu.addAction("退出", self.exit_app)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.clicked)
        self.tray.messageClicked.connect(self.reveal)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(350)

    def load_prefs(self):
        rule = models.policy()
        self.model.setCurrentIndex(self.model.findData(rule["model"]))
        self.fill_efforts(rule["reasoning_effort"])
        self.raise_ok.setChecked(rule["allow_higher"])
        self.show_prefs(rule)

    def fill_efforts(self, selected):
        levels = self.catalog[self.model.currentData()]
        self.effort.blockSignals(True)
        self.effort.clear()
        for level in levels:
            self.effort.addItem(models.EFFORTS[level], level)
        self.effort.setCurrentIndex(levels.index(selected) if selected in levels else len(levels)-1)
        self.effort.blockSignals(False)

    def change_model(self, index):
        self.fill_efforts(self.effort.currentData())
        self.save_prefs()

    def show_prefs(self, rule):
        choices = " / ".join(models.EFFORTS[s] for s in rule["allowed_efforts"])
        self.policy_note.setText(f"新任务使用 {rule['model']}  ·  可用强度 {choices}  ·  所有项目生效，自动保存")

    def save_prefs(self, *args):
        try:
            models.save(self.model.currentData(),self.effort.currentData(),self.raise_ok.isChecked())
            self.show_prefs(models.policy())
        except Exception:
            self.policy_note.setText("设置未保存，请检查模型列表或目录权限。")

    def clicked(self, reason):
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.reveal()

    def reveal(self):
        self.showNormal()
        target = self.dialog or self
        target.raise_()
        target.activateWindow()

    def hide_tray(self):
        if self.tray.isVisible():
            self.hide()
        else:
            self.showMinimized()

    def closeEvent(self, event):
        if self.closing:
            event.accept()
            return
        event.ignore()
        self.hide_tray()

    def notify(self, msg):
        self.footer.setText(msg)
        if not self.isVisible() and self.tray.isVisible():
            self.tray.showMessage("AgentHub", msg)

    def set_state(self, msg, ok=False):
        self.online = ok
        self.state.setText("●  " + msg)
        self.state.setStyleSheet("color:" + ("#00746a" if ok else "#96520b"))
        self.tray.setToolTip(f"AgentHub · {self.hub.repo.name}\n{msg}")

    def bootstrap(self):
        if other_client():
            self.set_state("检测到旧版连接")
            self.note.setText("请先关闭旧版黑窗口，再在这里连接。验证成功后将密钥存入 Windows 凭据管理器。")
            return
        try:
            if self.vault.load():
                self.toggle()
            else:
                self.login.setFocus()
        except Exception:
            self.note.setText("无法读取 Windows 凭据，可手动输入密钥连接。")

    def toggle(self):
        if self.stop:
            self.disconnect()
            return
        key = self.login.text().strip()
        remember = bool(key)
        if not key:
            try:
                key = self.vault.load()
            except Exception:
                key = None
        if not key or not valid_key(key):
            self.login.show()
            self.login.setFocus()
            self.set_state("请填写完整的隧道运行密钥")
            return
        if other_client():
            self.set_state("旧版隧道仍在运行")
            self.note.setText("请先关闭旧版黑窗口，再点连接。")
            return
        self.login.clear()
        self.login.hide()
        self.note.setText("验证成功后将保存到 Windows 凭据管理器。" if remember else "正在使用 Windows 已保存的密钥。")
        self.set_state("正在启动")
        self.stop = threading.Event()
        self.link.setText("断开")
        threading.Thread(target=watch, args=(self.hub.repo, self.tid, key, remember, self.stop,
                         lambda t, m: self.events.put((t, m))), daemon=True).start()

    def disconnect(self):
        self.stop.set()
        self.link.setEnabled(False)
        self.switch.setEnabled(False)
        self.reset.setEnabled(False)
        self.set_state("正在断开…")

    def forget(self):
        if QMessageBox.question(self, "忘记密钥", "断开隧道并删除本机保存的密钥？这不会撤销平台上的密钥。",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.login.clear()
        if self.stop:
            self.disconnect()
            self.pending_forget = True
        else:
            self.delete_key()

    def delete_key(self):
        self.pending_forget = False
        try:
            self.vault.forget()
            self.note.setText("已移除本机保存的密钥。下次连接成功后将重新保存。")
        except Exception:
            self.note.setText("无法删除凭据，请检查 Windows 凭据管理器。")
        self.login.show()


    def change_sessions(self,on):
        try:
            activity.set_sessions(on)
            self.footer.setText("新任务将保留原生会话及输入快照。" if on else "新任务仅保留本机协作记录。")
        except OSError:
            self.native_toggle.blockSignals(True)
            self.native_toggle.setChecked(not on)
            self.native_toggle.blockSignals(False)
            self.footer.setText("设置保存失败，请检查目录权限。")

    def create_project(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("AgentHub · 新建项目")
        dlg.resize(585,265)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(20,18,20,18)
        layout.setSpacing(10)
        layout.addWidget(label("项目名称","title"))
        name = QLineEdit()
        name.setPlaceholderText("输入新文件夹的名称")
        layout.addWidget(name)
        layout.addWidget(label("保存位置"))
        base = ROOT.parent if self.hub.repo.parent == ROOT else self.hub.repo.parent
        parent = QLineEdit(str(base))
        def choose():
            selected = QFileDialog.getExistingDirectory(dlg, "选择保存位置", parent.text())
            if selected:
                parent.setText(selected)
        row(layout, parent, button("浏览…", choose))
        hint = label("","muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        def update():
            hint.setText("将创建 " + str(Path(parent.text()) / (name.text() or "项目名")) +
                         "\n自动生成 README 和首次提交。切换后，网页端可在此项目自动派工。")
        name.textChanged.connect(update)
        parent.textChanged.connect(update)
        update()
        def submit():
            if self.running or self.closing or self.next_hub:
                hint.setText("当前有任务正在运行，请等待完成后切换。")
                return
            try:
                if not parent.text().strip() or not Path(parent.text()).is_absolute():
                    raise ValueError("请选择保存位置。")
                path = projects.create(parent.text(),name.text())
                target = Hub(path)
                target.head()
            except (ValueError,OSError) as exc:
                hint.setText("未能创建项目  " + str(exc)[:260])
                return
            dlg.accept()
            self.switch_to(target)
        row(layout, None, button("取消",dlg.reject), button("创建并切换",submit,"primary"))
        name.returnPressed.connect(submit)
        name.setFocus()
        dlg.exec()

    def select_project(self):
        path = QFileDialog.getExistingDirectory(self, "选择项目文件夹（也可以是空目录）", str(self.hub.repo.parent))
        if not path or self.running or self.dialog or self.next_hub or self.closing:
            return
        try:
            kind = projects.repository_kind(path)
            if Path(path).resolve() == self.hub.repo:
                return
            if kind == "ready":
                detail = "打开现有 Git 项目，仅使用已提交的文件。"
            else:
                detail = ("此目录尚无独立的 Git 提交。将初始化仓库，空目录会自动生成 README。"
                          "已有文件和暂存内容都不会被自动提交，也不会传给网页端。")
            msg = f"{path}\n\n{detail}\n连接后网页端可自动派工并消耗 Codex 额度，读取该项目历史和补丁。确认切换？"
            prompt = QMessageBox(self)
            prompt.setWindowTitle("切换项目")
            prompt.setTextFormat(Qt.PlainText)
            prompt.setText(msg)
            prompt.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
            prompt.setDefaultButton(QMessageBox.No)
            if prompt.exec() != QMessageBox.Yes or self.running or self.dialog or self.closing:
                return
            if kind != "ready":
                projects.initialize(path)
            target = Hub(path)
            target.head()
        except (ValueError,OSError) as exc:
            QMessageBox.warning(self, "不能切换", "请检查仓库或目录权限。\n" + str(exc)[:260])
            return
        self.switch_to(target)

    def switch_to(self, target):
        self.next_hub = target
        if self.stop:
            self.disconnect()
        else:
            self.apply_switch(False)

    def apply_switch(self, reconnect):
        target, self.next_hub = self.next_hub, None
        try:
            tmp = CONFIG.with_suffix(".tmp")
            tmp.write_text(str(target.repo), encoding="utf-8")
            tmp.replace(CONFIG)
        except OSError:
            QMessageBox.warning(self, "无法保存项目", "切换失败，仍保留原项目。")
            return
        self.hub = target
        self.project.setText(target.repo.name)
        self.path.setText(str(target.repo))
        self.last = None
        self.jobs.clear()
        self.delivered = None
        self.open_final.setEnabled(False)
        self.notify("已切换项目，网页端下次查询即可看到。")
        if reconnect:
            self.bootstrap()

    def details(self):
        item = self.jobs.currentItem()
        if item is not None:
            self.show_record(self.hub.row(item.data(Qt.UserRole)))

    def show_record(self, record):
        if self.dialog or self.next_hub or self.closing:
            return
        dlg = self.dialog = History(self,self.hub,record["id"],STATUS,decision_text)
        dlg.finished.connect(self.dismiss)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def dismiss(self, code):
        self.dialog.deleteLater()
        self.dialog = None

    def open_delivery(self, job=None):
        if job is None:
            job = self.delivered
        if job is None:
            return
        path = delivery.folder(self.hub,job)
        if path.is_dir() and self.hub.row(job)["status"] == "delivered":
            os.startfile(str(path))
        else:
            self.footer.setText("找不到该版本的成品目录。")

    def execute(self, hub, job):
        try:
            hub.run(job)
        except Exception:
            self.events.put(("local_error", f"任务 #{job} 调度异常，请检查任务记录。"))
        finally:
            self.events.put(("done", ""))

    def refresh(self):
        with self.hub.db() as db:
            rows = db.execute("SELECT id,status,proposal FROM jobs ORDER BY id DESC LIMIT 15").fetchall()
            newest = db.execute("SELECT MAX(id) FROM jobs WHERE status='delivered'").fetchone()[0]
        if newest != self.delivered or self.last is None:
            self.open_final.setEnabled(newest is not None)
            self.open_final.setText(f"打开成品  #{newest}" if newest else "暂无成品")
            self.delivered = newest
            if newest and self.last is not None:
                self.notify(f"成品 #{newest} 已交付，点击「打开成品」体验。")
        stamp = [(r["id"], r["status"]) for r in rows]
        if stamp != self.last:
            current = self.jobs.currentItem()
            selected = current.data(Qt.UserRole) if current else None
            self.last = stamp
            self.jobs.clear()
            for r in rows:
                goal = " ".join(safe_display(json.loads(r["proposal"])["goal"]).split())
                item = QListWidgetItem(f"#{r['id']}     {STATUS.get(r['status'], '未知')}      {goal[:90]}")
                item.setData(Qt.UserRole, r["id"])
                self.jobs.addItem(item)
                if selected == r["id"]:
                    self.jobs.setCurrentItem(item)
            if rows and not self.jobs.currentItem():
                self.jobs.setCurrentRow(0)
            self.open_job.setEnabled(bool(rows))
            self.count.setText("网页端负责审查与返工")
        if self.running or self.next_hub or self.closing or not self.online or QApplication.activeModalWidget():
            return
        job = self.hub.queued()
        if job is not None:
            self.running = job
            self.switch.setEnabled(False)
            self.new_project.setEnabled(False)
            threading.Thread(target=self.execute, args=(self.hub, job), daemon=True).start()

    def handle(self, kind, msg):
        if kind == "done":
            self.running = None
        elif kind == "local_error":
            self.footer.setText(msg)
        elif kind == "ended":
            requested = self.stop.is_set()
            self.stop = None
            self.link.setEnabled(True)
            self.link.setText("连接")
            if requested:
                self.set_state("已断开")
            if self.pending_forget:
                self.delete_key()
            if self.next_hub and not self.closing:
                self.apply_switch(True)
        elif self.stop and self.stop.is_set():
            return
        elif kind in ("auth", "busy", "error"):
            self.set_state("连接未成功")
            self.note.setText(msg)
            self.login.show()
            self.reveal()
        elif kind in ("saved", "warning"):
            self.note.setText(msg or "密钥已保存在 Windows 凭据管理器，下次启动会自动连接。")
        else:
            self.set_state(msg, kind == "online")

    def tick(self):
        if self.wake and win32event.WaitForSingleObject(self.wake, 0) == 0:
            self.reveal()
        while not self.events.empty():
            self.handle(*self.events.get_nowait())
        if self.closing:
            if not self.stop:
                self.timer.stop()
                self.tray.hide()
                QApplication.exit(0)
            return
        self.switch.setEnabled(not (self.running or self.next_hub or self.dialog or
                                    (self.stop and self.stop.is_set())))
        self.new_project.setEnabled(self.switch.isEnabled())
        self.reset.setEnabled(not self.next_hub and not (self.stop and self.stop.is_set()))
        try:
            self.refresh()
        except Exception:
            self.footer.setText("读取任务失败，请检查本机项目状态。")

    def exit_app(self):
        if self.running:
            self.reveal()
            self.notify("仍有本机任务在执行，完成后可退出。")
            return
        if self.dialog:
            self.dialog.reject()
        self.closing = True
        self.setEnabled(False)
        if self.stop:
            self.disconnect()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(icon())
    wake = win32event.CreateEvent(None, False, False, r"Local\AgentHubRaise")
    mutex = win32event.CreateMutex(None, False, r"Local\AgentHubDesktop")
    if win32api.GetLastError() == 183:
        win32event.SetEvent(wake)
        return
    try:
        tunnel_file = ROOT / "tunnel-id.txt"
        if not tunnel_file.exists():
            import re
            tid, ok = QInputDialog.getText(None, "AgentHub · 首次连接", "请填入 tunnel_ 开头的隧道 ID（不是运行密钥）")
            if not ok:
                return
            if not re.fullmatch(r"tunnel_[a-fA-F0-9]{32}", tid.strip()):
                QMessageBox.warning(None, "格式错误", "请使用专用隧道 ID，运行密钥只在连接窗口输入。")
                return
            tunnel_file.write_text(tid.strip(), encoding="ascii")
        tid = tunnel_file.read_text(encoding="utf-8-sig").strip()
        repo = CONFIG.read_text(encoding="utf-8").strip() if CONFIG.exists() else ROOT / "demo"
        try:
            hub = Hub(repo)
            hub.head()
        except Exception:
            QMessageBox.warning(None, "项目不可用", "上次的项目无法打开，请重新选择 Git 仓库。")
            path = QFileDialog.getExistingDirectory(None, "选择 Git 仓库")
            if not path:
                return
            if projects.repository_kind(path) != "ready":
                if QMessageBox.question(None,"初始化项目","创建首次 Git 提交并连接？已有文件不会自动加入。",
                                        QMessageBox.Yes | QMessageBox.No,QMessageBox.No) != QMessageBox.Yes:
                    return
                projects.initialize(path)
            hub = Hub(path)
            hub.head()
            CONFIG.write_text(str(hub.repo), encoding="utf-8")
        window = Window(hub, tid, wake)
        window.show()
        window.bootstrap()
    except Exception as error:
        QMessageBox.critical(None, "AgentHub", f"启动失败（{type(error).__name__}），请检查项目、隧道配置和依赖。")
        return
    app.exec()


if __name__ == "__main__":
    main()
