"""临时 Git 项目验证真实主表与工具，包含并发及故障注入。"""
import json
import subprocess
import sys
import unittest
import test_lifecycle as fixture


class Dashboard(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    cli = fixture.Lifecycle.cli
    commit = fixture.Lifecycle.commit
    run_cmd = fixture.Lifecycle.run_cmd

    def registration(self, topic):
        return ("register", "--track", "BI-001", "--goal", topic, "--accept", "保留空表",
                "--source", "负责人要求", "--first", "负责人获准后核空表",
                "--deliverable", "数据报告", "--boundary", "只看导出", "--depends", "无前置")

    def start(self, sid, topic, *extra, fail=None):
        return self.cli("start", "--id", sid, "--work", "research", "--builder", "builder",
                        "--goal", topic, "--accept", "保留空表", *extra, fail=fail)

    def test_dynamic_members(self):
        for topic in ["甲","乙","丙"]:
            self.cli(*self.registration(topic))
        self.cli("check")
        self.assertFalse(list(self.ev.parents[1].glob("*/start.json")))
        self.cli("stage", "--id","SP-003","--member","S-001","--member","S-002",
                 "--goal","研究两个出口","--accept","两个出口均保留空表")
        self.start("S-003","丙","--stage","SP-003",fail="not_stage_member")
        page = self.ev.parent / "README.md"
        old = page.read_bytes()
        self.start("S-001","甲","--stage","SP-003")
        self.ev.write_text("实测导出后仍为空表")
        fixture.Lifecycle.capture(self)
        self.cli("finish","--id","S-001")
        self.assertEqual(page.read_bytes(),old)
        self.assertEqual(self.cli(*self.registration("丁"))["id"],"S-004")
        result = self.cli("overview")
        stage = result["stages"]["SP-003"]
        self.assertEqual(stage["states"],{"S-001":"done","S-002":"todo"})
        self.assertFalse(stage["all_done"])
        self.assertEqual(result["directions"]["BI-001"][3],"doing")
        self.assertEqual(len(list(self.ev.parents[1].glob("*/start.json"))),1)
        self.cli("check")

    def test_race_and_cancel(self):
        jobs = [subprocess.Popen([sys.executable,".sge/sge.py",*self.registration(t)],
                                 cwd=self.root,env=self.env,stdout=subprocess.PIPE)
                for t in ("甲","乙","乙","丙")]
        data = [json.loads(p.communicate()[0]) for p in jobs]
        self.assertEqual(sorted(d["id"] for d in data if "id" in d),["S-001","S-002","S-003"])
        self.assertEqual(sum("already_registered" in d.get("error","") for d in data),1)
        self.cli("cancel","--id","S-002","--reason","需求取消","--source","负责人决定")
        self.start("S-002","乙",fail="inactive_task")
        self.assertEqual(self.cli("start",*self.scope)["id"],"S-004")
        self.assertEqual(self.cli("resume","--id","S-002")["state"],"cancelled")

    def test_hidden_or_untracked(self):
        table = self.root/"Dashboard/Sessions.md"
        table.write_text(table.read_text()+"\n建议 TODO-X-123，暂不实施\n")
        self.cli(*self.registration("甲"))
        self.cli(*self.registration("乙"))
        self.assertTrue(self.cli("overview")["warnings"])
        self.src.write_text("print(1)")
        self.cli("check",fail="untracked_work")
        self.start("S-001","甲")
        good = table.read_text()
        table.write_text(good.replace("| doing |","| todo |"))
        self.cli("check",fail="execution_in_plan")
        self.assertIn("S-001",self.cli("overview",fail="errors")["errors"])
        self.assertEqual(self.cli("resume","--id","S-002")["state"],"todo")
        table.write_text(good)
        (self.ev.parent/"start.json").unlink()
        self.cli("check",fail="start.json")
        table.write_text(good.replace("BI-001","BI-404"))
        self.cli("check",fail="invalid_registry")

    def test_preflight_and_failed_readback(self):
        self.cli("start", *self.scope, "--contract","absent",fail="CFD-PACKAGE-NOT-FOUND")
        self.assertFalse(self.ev.parent.exists())
        code = """import sys,runpy
sys.path.insert(0,'.sge')
from tools import board
read=board.read
def injected(*a, **kw):
    result=read(*a,**kw)
    if result[1]: raise ValueError('injected')
    return result
board.read=injected
runpy.run_path('.sge/sge.py',run_name='__main__')"""
        result = subprocess.run([sys.executable,"-B","-c",code,"start",*self.scope],
                                env=self.env,cwd=self.root,capture_output=True)
        self.assertIn("回读失败",result.stdout.decode())
        self.assertFalse((self.ev.parent/"start.json").exists())
        self.assertEqual(self.cli("resume","--id","S-001")["state"],"todo")
        self.cli("start","--id","S-001",*self.scope)
