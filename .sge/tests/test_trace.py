"""同项失败与复验必须一一对应，命令行事实可回查。"""
import unittest
import test_lifecycle as fixture


class Trace(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    cli = fixture.Lifecycle.cli
    commit = fixture.Lifecycle.commit
    run_cmd = fixture.Lifecycle.run_cmd

    def test_same_case(self):
        self.cli("start",*self.scope,"--depends","样本库","--boundary","仅导出",
                 "--first","开发者先复现双空")
        batch = self.ev.parent
        args = ["record","--id","S-001","--item","R1","--entry","export",
                "--observed","输出见原件","--before","末行丢失"]
        for case in ("双空","两行"):
            (batch/(case+".log")).write_text(case+" 丢失末行")
            self.cli(*args,"--outcome","failed","--input",case,"--evidence",case+".log")
        self.src.write_text("def export(rows): return rows")
        self.ev.write_text("复验双空输出相同")
        passed = [*args,"--outcome","passed","--evidence","test.log"]
        self.cli(*passed,"--input","非空",fail="unmatched_retest")
        self.cli(*args,"--outcome","passed","--input","双空","--evidence","双空.log",fail="reuse")
        self.cli(*passed,"--input","双空")
        self.cli("finish","--id","S-001",fail="unresolved")
        (batch/"two.log").write_text("两行复验输出完整")
        self.cli(*args,"--outcome","passed","--input","两行","--evidence","two.log")
        self.cli("finish","--id","S-001")
        self.cli("check")
        self.assertIn("样本库",(self.root/"Dashboard/Sessions.md").read_text())
        self.assertIn("events/000001.json",(batch/"Execution.md").read_text())
        self.assertIn("复验对应",(batch/"Execution.md").read_text())
        self.assertIn("首次登记",(batch/"Progress.md").read_text())

    def test_reader_and_handover(self):
        args = ("register","--track","BI-001","--goal","查空表","--accept","输出零行",
                "--deliverable","导出核验报告","--source","业务请求","--boundary","仅本地",
                "--depends","数据准备","--first","张三取得样例后核对零行")
        self.cli(*args,"--boundary","待填",fail="incomplete_registration")
        self.cli(*args,"--accept","长"*151,fail="登记摘要过长")
        self.cli(*args)
        self.cli("start","--id","S-001","--goal","查空表","--work","research",
                 "--accept","输出零行","--builder","developer","--counterexample","增加一行")
        row = (self.root/"Dashboard/Sessions.md").read_text().splitlines()[-1]
        for value in ["导出核验报告","仅本地","数据准备","张三取得样例后核对零行"]:
            self.assertIn(value,row)
        self.cli("note","--id","S-001","--owner","李四","--next","缺样例，补齐后复验")
        current = self.cli("resume","--id","S-001")
        self.assertIn("李四",current["next"])
        self.assertEqual(current["state"],"doing")
        self.assertFalse(current["may_publish"])
