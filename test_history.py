import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import activity
import desktop as d
import projects
import workers
from hub import Hub, Proposal
from history import History
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton, QMessageBox, QFileDialog


class Projects(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_create_and_reopen(self):
        p = projects.create(self.root,"校园试验 03")
        before = workers.git(p,"rev-parse","HEAD")
        self.assertEqual(workers.git(p,"ls-files"),b"README.md\n")
        self.assertEqual(workers.git(p,"status","--porcelain"),b"")
        projects.initialize(p)
        self.assertEqual(before,workers.git(p,"rev-parse","HEAD"))
        for bad in ("CON","..","a/../b",".git","校园试验 03","c:\\test","a."):
            with self.assertRaises(ValueError):
                projects.create(self.root,bad)

    def test_plain_and_unborn(self):
        (self.root/"README.md").write_bytes(b"private")
        projects.initialize(self.root)
        self.assertEqual(workers.git(self.root,"ls-tree","HEAD"),b"")
        self.assertEqual((self.root/"README.md").read_bytes(),b"private")
        child=self.root/"empty"
        child.mkdir()
        workers.git(child,"init","-q")
        self.assertEqual(projects.repository_kind(child),"unborn")
        (child/"draft.txt").write_bytes(b"already staged")
        workers.git(child,"add","draft.txt")
        projects.initialize(child)
        self.assertEqual(workers.git(child,"ls-tree","HEAD"),b"")
        self.assertEqual(workers.git(child,"show",":draft.txt"),b"already staged")
        self.assertEqual(projects.repository_kind(child),"ready")


class Activity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch.object(activity,"PREF",self.root/"native.txt"))
        self.enterContext(patch.object(d.models,"PREFERENCES",self.root/"settings.json"))
        self.enterContext(patch.object(d, "CONFIG",self.root/"project.txt"))
        self.enterContext(patch("hub.ROOT",self.root))
        self.app=QApplication.instance() or QApplication([])
        self.hub=Hub(projects.create(self.root,"old"))
        self.w=d.Window(self.hub,"fake")
        self.w.timer.stop()
        self.w.set_state("offline")
        self.w.show()

    def tearDown(self):
        if self.w.dialog:
            self.w.dialog.reject()
        self.w.tray.hide()
        self.w.hide()
        self.w.deleteLater()
        self.app.processEvents()

    def test_create_ui_and_switch_back(self):
        def fill():
            dlg=QApplication.activeModalWidget()
            fields=dlg.findChildren(QLineEdit)
            fields[0].setText("新建测试")
            fields[1].setText(str(self.root))
            next(b for b in dlg.findChildren(QPushButton) if b.text()=="创建并切换").click()
            if dlg.isVisible():
                dlg.reject()
        d.QTimer.singleShot(0,fill)
        self.w.create_project()
        target=self.root/"新建测试"
        self.assertEqual(self.w.hub.repo,target)
        self.assertEqual(self.w.hub.board()["recent"],[])
        self.assertEqual(Path(d.CONFIG.read_text(encoding="utf8")),target)
        fresh=self.root/"空白目录"
        fresh.mkdir()
        for path in (fresh,self.hub.repo):
            with patch.object(QFileDialog,"getExistingDirectory",return_value=str(path)), \
                 patch.object(QMessageBox,"exec",return_value=QMessageBox.Yes):
                self.w.select_project()
            self.assertEqual(self.w.hub.repo,path)
            self.assertTrue((path/"README.md").is_file())

    def test_live_follow(self):
        plan=Proposal(request_id="job-one",goal="demo",files=[],tasks=[
            dict(role="core",instruction=t,outputs=[t+".txt"]) for t in ("oak","maple","pine")])
        job=self.hub.submit(plan)["job"]
        self.w.refresh()
        self.w.details()
        dlg=self.w.dialog
        events=threading.Event()
        release=threading.Event()
        def worker(task,context,*,emit,keep):
            label=task["instruction"]
            if label=="oak":
                emit("message","live event")
                events.set()
                release.wait(6)
            return workers.Answer(blocked=False,report=label+" report",changes=[dict(path=label+".txt",text=label)])
        with patch("hub.codex_task",side_effect=worker):
            thread=threading.Thread(target=self.hub.run,args=(job,))
            thread.start()
            try:
                self.assertTrue(events.wait(3))
                dlg.refresh()
                self.assertIn("live event",dlg.agents[0].toPlainText())
                self.assertNotIn("live event",dlg.agents[1].toPlainText())
            finally:
                release.set()
                thread.join(10)
        self.assertEqual(self.hub.row(job)["status"],"review")
        dlg.refresh()
        self.assertEqual(dlg.files.count(),4)
        self.assertIn("maple report",dlg.agents[1].toPlainText())
        self.assertNotIn("oak report",dlg.agents[1].toPlainText())
        result=self.hub.submit(plan.model_copy(update=dict(parent=job,request_id="job-two",review_note="review this")))
        dlg.refresh()
        self.assertIn("review this",dlg.review.toPlainText())
        self.assertEqual(result["job"],2)
        cmd=self.hub.result(job)["delivery_plan"]
        cmd["tasks"][0]["instruction"]="Ready to view"
        self.hub.submit(Proposal(**cmd))
        dlg.refresh()
        self.assertIn("Ready to view",dlg.review.toPlainText())
        self.assertTrue(dlg.open_final.isVisible())

    def test_cli_stream(self):
        events=[]
        emitted=lambda *a: events.append(a)
        code="""import json,sys
sys.stdin.read()
for e in [dict(type='thread.started',thread_id='01234567-0123-0123-0123-0123456789ab'),
dict(type='item.completed',item=dict(type='reasoning',text='private')),
dict(type='item.completed',item=dict(type='agent_message',text='progress')),
dict(type='item.completed',item=dict(type='agent_message',text=json.dumps(dict(report='ok',blocked=False,changes=[])))),
dict(type='turn.completed')]:
 print(json.dumps(e),flush=True)"""
        reply=workers.stream_cli([sys.executable,"-c",code],self.root,workers.codex_environment(),"hello",emitted,True,5)
        self.assertEqual(reply.report,"ok")
        self.assertIn(("message","progress"),events)
        self.assertNotIn("private",str(events))
        self.assertEqual(events[0][0],"session")
        self.w.native_toggle.setChecked(False)
        self.assertFalse(activity.keep_sessions())
        self.assertIn("--ephemeral",workers.worker_command("test","s","gpt-6.3-astra","high",False))
        with self.assertRaises(TimeoutError):
            workers.stream_cli([sys.executable,"-c","import time;time.sleep(5)"],self.root,
                               workers.codex_environment(),"",emitted,False,.3)

if __name__=="__main__":
    unittest.main()
