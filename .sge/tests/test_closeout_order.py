"""事实字段的插入顺序不应改变首次生成的收尾页。"""
import json
import sys
import unittest
import test_lifecycle as fixture

sys.path.insert(0,str(fixture.ROOT/".sge"))
from tools import journal


class StableCloseout(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    run_cmd = fixture.Lifecycle.run_cmd
    cli = fixture.Lifecycle.cli
    commit = fixture.Lifecycle.commit
    capture = fixture.Lifecycle.capture

    def test_order_and_drift(self):
        self.cli("start",*self.scope,"--high")
        self.src.write_text("rows = [1, 2]")
        self.ev.write_text("保留两行")
        self.capture()
        self.cli("finish","--id","S-001")
        d = self.ev.parent
        rec = json.loads((d/"start.json").read_text())
        final = json.loads((d/"completion.json").read_text())
        state = journal.read(d,rec,final=True)
        expected = journal.pages(rec,state,final)["Closeout.md"]
        facts = final["assessment"]["facts"]
        facts["external"] = facts.pop("external")
        self.assertEqual(expected,journal.pages(rec,state,final)["Closeout.md"])
        self.assertNotEqual(expected,journal.pages(rec,dict(state,legacy_fact_order=True),final)["Closeout.md"])
        path = d/"Closeout.md"
        path.write_bytes(path.read_bytes()+b"!")
        self.cli("resume","--id","S-001",fail="task_page_drift")

    def test_new_completion_in_range(self):
        self.cli("start",*self.scope)
        self.src.write_text("result = 2")
        self.ev.write_text("两行已核")
        self.capture()
        self.cli("finish","--id","S-001")
        self.commit()
        # 仅改变隔离仓的工具副本以模拟核验器升级，原记录及产品未改。
        tool = self.root/".sge/tools/board.py"
        tool.write_text(tool.read_text()+"\n# 复验工具变化\n")
        self.commit()
        result = self.cli("check","--base","HEAD^^",fail="untracked_work")
        self.assertEqual(result["ownership"]["app.py"],"S-001")
        self.assertIn(".sge/tools/board.py", result["blockers"])
        table = self.root/"Dashboard/Sessions.md"
        done = table.read_bytes()
        table.write_bytes(done.replace(b"| done |",b"| doing |"))
        self.commit()
        table.write_bytes(done)
        self.cli("check","--base","HEAD^^^",fail="uncommitted_task_row")
        self.commit()
        self.src.write_text("result = 3")
        changed = self.cli("check","--base","HEAD^^^^",fail="untracked_work")
        self.assertIn("app.py",changed["blockers"])
        self.assertNotIn("app.py",changed["ownership"])
        self.assertNotIn("app.py",self.cli("check","--base","HEAD^",fail="untracked_work")["ownership"])
