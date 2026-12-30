"""使用原始命令验证状态决定与验收证据分开。"""
import unittest
import test_lifecycle as fixture
import test_dashboard as dashboard


class UserDecision(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    cli = fixture.Lifecycle.cli
    commit = fixture.Lifecycle.commit
    run_cmd = fixture.Lifecycle.run_cmd
    capture = fixture.Lifecycle.capture
    options = ("--id","S-001","--source","用户口头决定","--reason","保留历史 | 调整计划")

    def change(self, state, **kwargs):
        return self.cli("status", *self.options, "--state", state, **kwargs)

    def test_started(self):
        self.cli("start", *self.scope)
        self.ev.write_text("失败")
        self.cli("record","--id","S-001","--item","R1","--outcome","failed",
                 "--entry","test","--input","empty","--observed","failed",
                 "--before","首败","--evidence","test.log")
        old = {p:p.read_bytes() for p in self.ev.parent.rglob("*") if p.is_file()}
        self.assertEqual(self.cli("cancel", *self.options)["status"],"cancelled")
        for state in ("cancelled","paused","closed"):
            if state != "cancelled":
                self.change(state)
            task = self.cli("resume","--id","S-001")
            self.assertEqual(task["state"],state)
            self.assertFalse(task["technical_pass"])
            self.assertEqual(task["pending"]["R1"]["status"],"failed")
            overview = self.cli("overview")["tracks"]["BI-001"]["未分阶段"][0]
            self.assertEqual(overview["status"],state)
            self.cli("finish","--id","S-001",fail="inactive_task")
        self.change("doing")
        self.assertEqual(self.cli("resume","--id","S-001")["pending"]["R1"]["status"],"failed")
        self.assertTrue(all(p.read_bytes()==b for p,b in old.items()))
        self.assertEqual(self.change("done")["state"],"closed")
        self.assertFalse((self.ev.parent/"completion.json").exists())

    def test_completed(self):
        self.cli("start", *self.scope)
        self.src.write_text("def rows(xs): return list(xs)")
        self.ev.write_text("实测结果")
        self.capture()
        self.cli("finish","--id","S-001")
        final = self.ev.parent/"completion.json"
        old = final.read_bytes()
        self.change("paused")
        self.change("doing")
        self.cli("finish","--id","S-001",fail="inactive_task")
        self.change("done")
        self.assertEqual(final.read_bytes(),old)
        self.assertEqual(self.cli("resume","--id","S-001")["state"],"done")

    def test_todo(self):
        self.cli(*dashboard.Dashboard.registration(self,"甲"))
        self.cli("cancel", *self.options)
        self.change("todo")
        self.change("paused")
        self.change("todo")
        dashboard.Dashboard.start(self,"S-001","甲")
        self.change("paused")
        self.cli("check")
        self.change("todo")
        self.assertEqual(self.cli("resume","--id","S-001")["state"],"todo")
        self.change("doing")
        self.cli("check",fail="pending_tasks")
        self.change("closed")
        first = self.ev.parent/"status-decisions/000001.json"
        first.write_bytes(first.read_bytes()+b" ")
        self.cli("resume","--id","S-001",fail="status_history_changed")

    def test_previous_contract_and_committed_decision(self):
        import json
        path = self.root/"Dashboard/dashboard_governance_contract.json"
        contract = json.loads(path.read_bytes())
        contract["lifecycle_status"] = dict(allowed=["todo","doing","done","cancelled"],
                                           active="doing",terminal=["done","cancelled"])
        contract["project_extension"] = "业务原件"
        path.write_text(json.dumps(contract))
        keep = path.read_bytes()
        self.commit()
        self.cli("start", *self.scope)
        self.change("paused")
        self.change("cancelled")
        self.commit()
        self.change("doing")
        self.assertEqual(self.cli("resume","--id","S-001")["state"],"doing")
        self.change("closed")
        self.cli("check")
        self.assertEqual(path.read_bytes(),keep)
        fn = self.ev.parent/"status-decisions/000001.json"
        fn.write_bytes(fn.read_bytes()+b" ")
        self.cli("check",fail="status_history_changed")
