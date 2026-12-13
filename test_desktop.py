r"""Run with .venv\Scripts\python.exe -m unittest -v test_desktop on Windows."""
import os
import secrets
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import desktop as d
import session
import projects
import model_settings as models
import workers
from connect import wait_for_poll
from hub import Hub, Proposal, ROOT

def fake_key():
    return "sk-" + secrets.token_hex(50)


class TunnelTests(unittest.TestCase):
    def test_local_temporary_credential(self):
        v = session.Vault("test-" + secrets.token_hex(12))
        self.assertIsNone(v.load())
        try:
            key = fake_key()
            v.save(key)
            self.assertTrue(v.load() == key)
        finally:
            v.forget()
        self.assertIsNone(v.load())

    def test_probe(self):
        proc = MagicMock()
        proc.poll.return_value = None
        with tempfile.TemporaryDirectory() as tmp, patch("connect.httpx.Client") as client:
            path = Path(tmp) / "health"
            path.write_text("http://127.0.0.1:40000")
            payload = client.return_value.__enter__.return_value.get.return_value.json
            details = dict(last_success=1, http_status=200, consecutive_failures=0)
            payload.return_value = dict(ready=True, components={"control-plane":dict(details=details)})
            self.assertTrue(wait_for_poll(proc, path))
            for code in (401,403,429):
                details["http_status"] = code
                with self.assertRaises(PermissionError if code != 429 else RuntimeError):
                    wait_for_poll(proc, path)

    def test_non_chatgpt_login(self):
        with patch.object(workers.os, "environ", {k:"dummy" for k in (
                "OPENAI_API_KEY","CODEX_API_KEY","CONTROL_PLANE_API_KEY","OPENAI_BASE_URL")}):
            self.assertNotIn("dummy", workers.codex_environment().values())
        with patch("workers.subprocess.run", return_value=subprocess.CompletedProcess([],0,b"API key")):
            with self.assertRaises(RuntimeError):
                workers.check_chatgpt("codex",{})

    def watch(self, results):
        stop = MagicMock()
        stop.is_set.return_value = False
        stop.wait.return_value = False
        post = MagicMock()
        with patch("session.other_client",return_value=False), patch("session.prepare_profile",return_value=[]), \
             patch("session.subprocess.Popen") as proc, patch("session.lifetime_job"), \
             patch("session.win32job.AssignProcessToJobObject"), patch("session.Vault") as vault, \
             patch("session.wait_for_poll",side_effect=results):
            proc.return_value.poll.return_value = None
            session.watch(ROOT, "fake", fake_key(), True, stop, post)
            return [r.args[0] for r in post.call_args_list], vault.return_value.save.call_count, proc.call_count

    def test_recovery(self):
        events, saved, launched = self.watch([True, RuntimeError("offline"), True, False])
        self.assertEqual(events, ["connecting","saved","online","retry","connecting","online","ended"])
        self.assertEqual((saved,launched),(1,2))

    def test_auth_rejected(self):
        events, saved, launched = self.watch([PermissionError("403")])
        self.assertEqual((events,saved,launched),(["connecting","auth","ended"],0,1))


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = d.QApplication.instance() or d.QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.enterContext(patch.object(models, "PREFERENCES", self.temp/"dispatch.json"))
        self.enterContext(patch.object(models, "catalog", return_value={
            models.DEFAULT_MODEL:list(models.EFFORTS), "gpt-6.2-sol":list(models.EFFORTS)}))
        self.hub = Hub(projects.create(self.temp, "demo"),self.temp/"queue")
        self.w = d.Window(self.hub, "test-"+secrets.token_hex(10))
        self.w.timer.stop()
        self.w.set_state("offline")
        self.w.show()
        self.plan = Proposal(request_id="mock-id", goal="test", files=["README.md"],
                             tasks=[dict(role="inspect",instruction="read")])
        self.hub.submit(self.plan)
        self.w.refresh()
        self.assertIsNone(self.w.dialog)

    def tearDown(self):
        self.w.tray.hide()
        self.w.hide()
        self.w.deleteLater()
        self.app.processEvents()

    def test_offline_and_dedup(self):
        retry = self.hub.submit(self.plan)
        self.assertEqual((retry["job"],retry["status"]),(1,"queued"))
        self.assertIsNone(self.w.running)
        with self.assertRaises(ValueError):
            self.hub.submit(self.plan.model_copy(update={"review":True}))
        for n in (".env", "x/key.pem", "auth.json", "../README.md"):
            with self.assertRaises(ValueError):
                self.hub.submit(self.plan.model_copy(update={"files":[n]}))

    def test_policy(self):
        self.assertEqual(self.hub.board()["model_policy"]["allowed_efforts"],["xhigh","max"])
        self.assertEqual(self.hub.result(1)["worker_settings"][0]["model"],"gpt-6.3-astra")
        for low in (dict(reasoning_effort="high"),dict(model="gpt-6.2-sol")):
            with self.assertRaises(ValueError):
                self.hub.submit(self.plan.model_copy(update=dict(request_id="rejected", **low)))
        self.w.effort.setCurrentIndex(self.w.effort.findData("max"))
        self.w.model.setCurrentIndex(self.w.model.findData("gpt-6.2-sol"))
        self.w.raise_ok.setChecked(False)
        self.assertEqual(self.hub.board()["model_policy"]["allowed_efforts"],["max"])
        newer = self.hub.submit(self.plan.model_copy(update={"request_id":"next-id"}))
        self.assertEqual(newer["worker_settings"][0],dict(role="inspect",model="gpt-6.2-sol",reasoning_effort="max"))
        self.assertEqual(self.hub.submit(self.plan)["worker_settings"][0]["reasoning_effort"],"xhigh")
        self.assertEqual(self.hub.submit(self.plan)["worker_settings"][0]["model"],"gpt-6.3-astra")
        self.w.effort.setCurrentIndex(self.w.effort.findData("high"))
        self.assertEqual(models.policy()["allowed_efforts"],["high"])
        with self.assertRaises(ValueError):
            self.hub.submit(self.plan.model_copy(update=dict(request_id="override",reasoning_effort="max")))

    def test_dispatch_profile_per_task(self):
        next_plan = Proposal(request_id="two-workers",goal="mix",files=[],tasks=[
            dict(role="inspect",instruction="first"),dict(role="inspect",instruction="second", reasoning_effort="max")])
        job=self.hub.submit(next_plan)["job"]
        with patch("hub.codex_task",return_value=workers.Answer(report="done",changes=[],blocked=False)) as fake:
            self.hub.run(job)
            self.assertEqual(sorted(x.args[0]["reasoning_effort"] for x in fake.call_args_list),["max","xhigh"])
            for call in fake.call_args_list:
                args=call.args[0]
                cmd=workers.worker_command("codex","schema",args["model"],args["reasoning_effort"])
                self.assertEqual(cmd[cmd.index("--model")+1],"gpt-6.3-astra")
                self.assertIn('model_reasoning_effort="'+args["reasoning_effort"]+'"',cmd)

    def test_automatic_queue(self):
        with patch("hub.codex_task",return_value=workers.Answer(report="done",changes=[],blocked=False)) as fake:
            self.w.set_state("online",True)
            self.w.refresh()
            self.w.refresh()
            self.assertIsNone(self.w.dialog)
            self.w.handle(*self.w.events.get(timeout=8))
            self.assertEqual(self.hub.row(1)["status"], "review")
            with self.assertRaises(ValueError):
                self.hub.run(1)
            fake.assert_called_once()

    def test_loop(self):
        import delivery
        self.hub.transition(1,"queued","pending")
        self.assertIsNone(self.hub.queued())
        for i,content in enumerate(["if :", "print(123)"]):
            plan = Proposal(request_id=f"revision-{i}", goal="code", files=[],
                            tasks=[dict(role="core",instruction="write",outputs=["example.py"])],
                            parent=2 if i else None)
            job=self.hub.submit(plan)["job"]
            with patch("hub.codex_task",return_value=workers.Answer(report="done",
                       changes=[dict(path="example.py",text=content)],blocked=False)) as fake:
                self.hub.run(job)
                if i:
                    self.assertEqual(fake.call_args.args[1]["files"]["example.py"],"if :")
                self.assertEqual(self.hub.row(job)["status"],"review" if i else "blocked")
        cmd = self.hub.result(3)["delivery_plan"]
        with self.assertRaises(ValueError):
            self.hub.submit(Proposal(**cmd))
        cmd["tasks"][0]["instruction"]="complete"
        for _ in range(2):
            self.assertEqual(self.hub.submit(Proposal(**cmd))["status"],"delivered")
        self.w.refresh()
        self.assertEqual(self.w.delivered,3)
        dest = delivery.folder(self.hub,3)
        self.assertEqual((dest/"example.py").read_text(),"print(123)")
        self.assertEqual((dest/"README.md").read_bytes(),workers.git(self.hub.repo,"show","HEAD:README.md"))
        self.assertFalse((self.hub.repo/"example.py").exists())
        self.assertTrue((dest.parent/"交付说明.md").exists())
        self.assertIsNone(self.w.dialog)

    def test_switch_and_forget(self):
        other = self.temp/"second"
        subprocess.run(["git", "clone", "--quiet", str(self.hub.repo), str(other)],check=True)
        with patch.object(d, "CONFIG",self.temp/"project.txt"):
            self.w.next_hub=Hub(other,self.temp/"otherstate")
            self.w.apply_switch(False)
            self.assertEqual(self.w.hub.repo,other)
            self.assertEqual(d.CONFIG.read_text(encoding="utf8"),str(other))
            self.assertEqual(self.w.hub.board()["recent"],[])
            self.assertEqual(self.hub.row(1)["status"],"queued")
        with patch.object(d,"other_client",return_value=False),patch.object(d,"watch") as watch, \
             patch.object(d.QMessageBox,"question",return_value=d.QMessageBox.Yes):
            try:
                self.w.vault.save(fake_key())
                self.w.bootstrap()
                self.assertIsNotNone(self.w.stop)
                self.w.forget()
                self.w.handle("ended","")
                self.assertIsNone(self.w.vault.load())
            finally:
                self.w.vault.forget()


if __name__ == "__main__":
    unittest.main()
