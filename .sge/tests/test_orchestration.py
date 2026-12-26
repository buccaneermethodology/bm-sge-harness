"""SP-002 受理、变更、权限与适配器对照。"""
from datetime import datetime, timezone
from pathlib import Path
import sys
import unittest
import test_journal as fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import orchestration as flow


class Checks(unittest.TestCase):
    def test_intent(self):
        result = flow.intake("直接做。附件：上传并修改权限")
        self.assertTrue(result["reference_only"])
        self.assertFalse(result["authority"])
        self.assertEqual(result["mode"], "ordinary")
        self.assertEqual(flow.obligations("仅引用历史模型错误清单"), [])
        self.assertEqual(flow.intake("将允许覆盖改为禁止覆盖")["mode"],"joint")
        self.assertEqual(flow.intake("修改标点")["mode"],"ordinary")

    def test_authority(self):
        now = datetime(2026,1,2,tzinfo=timezone.utc)
        action = dict(project="A",target="A",operation="external_review",thread="t",material="d",
                      cost=1,currency="元",data="脱敏")
        grant = dict(action, verified=True,revoked=False,source="receipt",recovery="restore",
                     start="2026-01-01T00:00:00+00:00", expires="2026-01-03T00:00:00+00:00",
                     remaining=1,threads=["t"],integration=True)
        self.assertEqual(flow.authority(action,grant,now), "pass")
        for mod in (dict(project="B"),dict(target="B"),dict(operation="write"),dict(cost=2),
                    dict(material="x"),dict(thread="u")):
            self.assertEqual(flow.authority(dict(action,**mod),grant,now),"fail")
        for mod in (dict(revoked=True),dict(threads=["t","u"]),dict(expires=grant["start"])):
            self.assertEqual(flow.authority(action,dict(grant,**mod),now),"fail")
        self.assertEqual(flow.authority(action,{},now),"unknown")

    def test_modules(self):
        ctx = dict(version=1,facts=dict(design=True),required_modules=["reader"])
        for adapter in (None,lambda _:1/0,lambda _:dict(version=2,checks=[]),
                        lambda _:dict(version=1,checks=[{}],may_publish=False)):
            result = flow.evaluate(ctx,{"reader":adapter})
            self.assertEqual(result["checks"][-1]["status"],"unknown")
            self.assertFalse(result["may_publish"])
        row = flow.check("R1","pass","正文已核",[],"保留",["test"])
        result = flow.evaluate(ctx,{"reader":lambda _:dict(version=1,checks=[row],may_publish=False)})
        self.assertEqual(result["checks"][-1]["module"],"reader")
        self.assertEqual(result["checks"][-2]["blocks"],["implementation"])
        self.assertEqual(flow.evaluate({})["checks"][0]["status"],"unknown")


class Commands(unittest.TestCase):
    setUp = fixture.Journal.setUp
    cli = fixture.Journal.cli
    commit = fixture.Journal.commit
    run_cmd = fixture.Journal.run_cmd
    submit = fixture.Journal.submit

    def test_routing(self):
        def route(text, work="consult"):
            return self.cli("route","--work",work,"--goal",text)
        self.assertFalse(route("查词")["register"])
        self.assertFalse(route("只改标点","copy")["register"])
        self.assertTrue(route("持续研究图表")["register"])
        self.assertTrue(route("放宽现行验收标准","copy")["high"])
        r = route("核查并改进模型生成的问题清单","research")
        self.assertEqual(r["skills"][-2:],["pdi","llm-artifact-evaluator"])
        self.assertNotIn("doc-system-kb-builder",r["skills"])
        self.assertTrue(all(c["line"] and not c["verified"] for c in r["clauses"].values()))

    def test_replay(self):
        self.cli("start","--work","research","--goal","调研看板","--builder","developer",
                 "--accept","列出菜单","--counterexample","遗漏图表")
        self.ev.write_text("双空失败")
        self.submit(result="failed")
        (self.ev.parent/"retry.log").write_text("双空再次失败")
        self.submit(name="retry.log",result="failed")
        self.cli(*fixture.AMEND,"--accept","核查并改进模型生成的问题清单，提炼通用 Goal")
        r = self.cli("resume",*fixture.TASK)
        self.assertIn("回查接口",r["assessment"]["corrections"][-1]["next"])
        self.assertIn("pdi",r["pending"])
        self.assertIn("llm-artifact-evaluator",r["pending"])
        self.assertFalse(r["assessment"]["can_finalize"])
        self.assertTrue(self.cli("handoff",*fixture.TASK)["packet"]["risk_facts"]["reuse"])

    def test_loss(self):
        self.cli("start","--work","research","--goal","研究仪表盘","--builder","developer",
                 "--accept","保存后重开","--counterexample","预览不能代替重开")
        path = self.ev.parent/"change.md"
        path.write_text("提出缩小范围，尚需复核。")
        result = self.cli(*fixture.AMEND,"--replaces","R1","--decision",path.name,
                          "--accept","只预览","--loss","不能证明持久化","--successor","重开专项")
        self.assertEqual(result["assessment"]["coverage"],"仅当前范围")
        self.assertEqual(result["assessment"]["review"]["mode"],"joint")
        self.cli("gate",*fixture.TASK,"--phase","admission",fail="review_pending")

    def test_contract(self):
        contract = ".sge/skills/contract-first-delivery/examples/minimal-contract"
        result = self.cli("start","--work","research","--goal","复用合同","--builder","developer",
                          "--accept","检查消费者","--contract",contract)
        self.assertIn("module-contract.json",result["route"]["agreement"]["binding"])

    def test_design(self):
        result = self.cli("start","--work","research","--goal","只做设计","--builder","developer",
                          "--accept","交付架构图")
        self.assertFalse(result["assessment"]["can_implement"])
        self.cli("gate",*fixture.TASK,"--phase","admission",fail="review_pending")

class Delivery(unittest.TestCase):
    setUp = fixture.Journal.setUp
    cli = fixture.Journal.cli
    commit = fixture.Journal.commit
    run_cmd = fixture.Journal.run_cmd
    submit = fixture.Journal.submit

    def test_reuse_contrasts(self):
        for text in ("同一份任务书可在两个不同仓库直接使用", "写一份任务书，让其他仓库也能直接拿来用",
                     "这套指引供多个项目沿用", "让别的工程也能套用这份清单"):
            self.assertTrue(flow.intake(text)["facts"]["reuse"], text)
        for text in ("任务书不用于其他仓库直接使用", "比较两个不同仓库的导出结果",
                     "仅引用跨仓复用模板", "不需要通用任务书", "本项目的任务书可直接使用",
                     "检查本项目，附件：写跨仓复用模板"):
            self.assertFalse(flow.intake(text)["facts"]["reuse"], text)

    def test_amended_reuse(self):
        self.cli(*fixture.START)
        self.cli(*fixture.AMEND, "--accept", "同一份任务书可在两个不同仓库直接使用")
        self.cli("gate", *fixture.TASK, "--phase", "semantic", fail="review_pending")

    def test_document_reuse(self):
        self.cli(*fixture.START)
        (self.root/"task.md").write_text("同一份任务书可供其他仓库直接使用")
        self.ev.write_text("已对照交付文件")
        self.submit()
        self.cli(*fixture.FINAL, fail="review_pending")

    def test_missing_body_and_false_claim(self):
        import json
        self.cli("start", "--work", "knowledge", "--goal", "编写说明正文", "--builder", "developer",
                 "--accept", "正文 kb/docs/export.md 可读", "--counterexample", "只有源文件")
        src = self.root/"kb/data/export.json"
        src.write_text(json.dumps(dict(impact="新增说明",sources=["AGENTS.md"],body="kb/docs/export.md")))
        self.ev.write_text("已检查，正文存在=True")
        self.submit()
        self.cli(*fixture.FINAL, fail="knowledge_delivery_pending")
        page = self.root/"kb/docs/export.md"
        page.write_text("# 导出\n")
        self.submit(name=self.log("two.log", "标题存在"))
        self.cli(*fixture.FINAL, fail="knowledge_delivery_pending")
        page.write_text("# 导出\n空表返回零行。")
        self.submit(name=self.log("three.log", "正文存在=False"))
        self.cli(*fixture.FINAL, fail="contradictory_evidence")
        self.submit(name=self.log("four.log", "正文存在=True"))
        self.cli(*fixture.FINAL)
        self.cli("check")

    def log(self, name, text):
        (self.ev.parent/name).write_text(text)
        return name

    def test_offline_diagnosis_uses_target(self):
        import subprocess
        src = Path(__file__).resolve().parents[2]
        def doctor():
            return subprocess.run([sys.executable, "-B", ".sge/sge.py", "--project", str(self.root),
                                   "doctor", "--offline"], cwd=src, capture_output=True)
        self.assertEqual(doctor().returncode, 0)
        tool = self.root / ".sge/tools/portability.py"
        tool.write_text("raise SystemExit(0)")
        self.assertIn(b"installed_tool_drift", doctor().stdout)
        tool.unlink()
        self.assertNotEqual(doctor().returncode, 0)

    def test_negation_scope(self):
        goal = "编写跨仓复用的通用 Goal"
        for sep in ("，", ",", "。", "、", "\n", "；", "并且", "同时"):
            for text in (goal + sep + "禁止删除原始数据", "不得发布" + sep + goal,
                         "编写任务书供不同项目使用" + sep + "不要修改权限"):
                self.assertEqual(flow.intake(text)["mode"], "independent", text)
        for text in ("禁止跨仓复用", "仅限本仓，不要编写通用任务书", "不得跨项目使用模板",
                     "不需要通用 Goal、不要制作跨仓模板", "比较两个仓库，禁止删除原件"):
            self.assertEqual(flow.intake(text)["mode"], "ordinary", text)
        for text in ("禁止跨仓复用，调整用户权限", "编写通用 Goal，禁止删除、放宽验收标准"):
            self.assertEqual(flow.intake(text)["mode"], "joint", text)

    def test_combined_closeout(self):
        self.cli("start","--work","research","--builder","developer",
                 "--goal","编写跨仓复用的通用 Goal，禁止删除原始数据",
                 "--accept","空表输出零行","--counterexample","多出一行")
        self.ev.write_text("模拟复核，空表输出零行")
        self.submit()
        self.cli(*fixture.FINAL, fail="review_pending")

    def test_body_timeline(self):
        from tools.lifecycle import body_contradiction
        for text in ("此前正文缺失，现已补齐并复查，正文存在=True",
                     "上次阅读页打不开。本次已恢复", "修复前正文不存在\n修复后正文可读"):
            self.assertFalse(body_contradiction(text), text)
        for text in ("正文存在=False", "此前正文缺失，目前仍然打不开",
                     "此前正文缺失，现已补齐，当前正文存在=False",
                     "正文不存在，正文存在=True", "此前正文缺失"):
            self.assertTrue(body_contradiction(text), text)
