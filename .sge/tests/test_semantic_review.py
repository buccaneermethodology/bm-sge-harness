"""专项反例与模拟宿主原件。全部为隔离样本，没有真实独立审查者。"""
import hashlib
import json
from pathlib import Path
import sys
import unittest
import test_journal as fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import semantic_review as review
from tools.orchestration import intake

CANDIDATE = dict(tree="branch-a", revision="v1", base="original", scope="criteria")
OPINION = dict(kind="review", phase="semantic", actor="reader", verified=True,
               source="review.json", candidate=CANDIDATE, understanding="跨仓保留可见结果",
               clause="R1", counterexample="命令行没有菜单", opinion="使用命令输出也能验证",
               verdict="pass")


def judge(*entries, goal="通用 Goal", candidate=CANDIDATE):
    return review.evaluate(dict(version=1, facts=intake(goal)["facts"], author="developer",
                                participants=["coauthor"], history=list(entries), candidate=candidate))


class Semantic(unittest.TestCase):
    def test_01_draft(self):
        self.assertEqual(judge()["checks"][0]["blocks"], ["semantic"])

    def test_02_joint(self):
        result = judge(OPINION, goal="仅文档，放宽现行验收标准")
        self.assertEqual(result["mode"], "joint")
        self.assertEqual([r["status"] for r in result["checks"]], ["pass","unknown","unknown"])

    def test_03_independence(self):
        for change in (dict(actor="Developer "), dict(actor="coauthor"), dict(verified=False),
                       dict(opinion="通过"),dict(counterexample="")):
            self.assertFalse(judge(dict(OPINION, **change))["independent_review"])

    def test_04_stale(self):
        self.assertFalse(judge(OPINION,candidate=dict(CANDIDATE,scope="v2"))["independent_review"])

    def test_05_tree(self):
        self.assertFalse(judge(OPINION,candidate=dict(CANDIDATE,tree="main"))["independent_review"])

    def test_06_report(self):
        self.assertTrue(judge(OPINION)["independent_review"])
        self.assertEqual(judge(OPINION)["checks"][2]["status"], "not_applicable")

    def test_07_typo(self):
        self.assertEqual(judge(goal="更正错字和标点")["mode"], "ordinary")

    def test_recheck(self):
        block = dict(OPINION, verdict="block", issue="I1")
        response = dict(OPINION, kind="reply", actor="developer", issue="I1", change="补命令", basis="fixed")
        close = dict(OPINION, kind="recheck", issue="I1", response="fixed")
        for last in (OPINION, dict(close, actor="other"), dict(close, actor="developer")):
            self.assertEqual(judge(block,response,last)["status"], "pending")
        self.assertTrue(judge(block,response,close)["independent_review"])

    def test_waiver(self):
        waiver = dict(OPINION, kind="waiver", coordinator=True)
        self.assertEqual(judge(waiver, goal="存在多种解释")["status"], "clear")
        self.assertEqual(judge(waiver, goal="实质分歧")["status"], "pending")


class Candidate(unittest.TestCase):
    setUp = fixture.Journal.setUp
    cli = fixture.Journal.cli
    commit = fixture.Journal.commit
    run_cmd = fixture.Journal.run_cmd
    submit = fixture.Journal.submit

    def test_document_only_gate(self):
        self.cli("start","--work","research","--goal","不修改代码，逐段分析两份报告并解释证据冲突",
                 "--builder","developer","--accept","列出冲突","--counterexample","忽略反证")
        self.ev.write_text("两份材料结论不同")
        self.submit()
        self.cli(*fixture.FINAL, fail="review_pending")

    def test_cli_independent_receipt(self):
        task = fixture.TASK
        self.cli("start","--work","research","--goal","通用 Goal","--builder","developer",
                 "--accept","可用于命令行工具","--counterexample","限定菜单")
        self.ev.write_text("命令行测试用例保留标准输出")
        self.submit()
        self.cli(*fixture.FINAL, fail="review_pending")
        self.assertIn("R1", self.cli("handoff",*task)["packet"]["pending"])
        current = self.cli("resume",*task)["assessment"]["candidate"]
        data = dict(OPINION, candidate=current, version=1, origin="模拟外部审查记录",
                    time="2026-01-01T00:00:00+00:00")
        path = self.ev.parent / "review.json"
        path.write_text(json.dumps(data))
        self.cli("observe",*task,"--evidence",path.name)
        self.cli(*fixture.FINAL, fail="review_pending")
        ledger = self.folder / "ledger.json"
        self.env["SGE_REVIEW_LEDGER"] = str(ledger)
        ledger.write_text(json.dumps({hashlib.sha256(path.read_bytes()).hexdigest():
                                     dict(actor="reader",origin=data["origin"],independent=True)}))
        self.cli("observe",*task,"--evidence",path.name)
        self.assertTrue(self.cli(*fixture.FINAL)["independent_review"])
        self.cli("check")
        final = path.parent / "completion.json"
        final.write_text(final.read_text().replace('"independent_review": true','"independent_review": false'))
        self.cli("check",fail="completion_or_evidence_drift")

    def test_default_joint(self):
        task = fixture.TASK
        start = self.cli("start","--work","copy","--goal","文档放宽现行验收标准","--builder","developer",
                         "--accept","只预览","--counterexample","丢失保存重开")
        self.assertEqual(start["status"],"draft")
        self.assertEqual(start["assessment"]["review"]["mode"],"joint")
        self.cli("gate",*task,"--phase","admission",fail="review_pending")
        self.ev.write_text("预览结果可见")
        self.submit(fail="joint_review_pending")
        ledger = self.folder / "ledger.json"
        self.env["SGE_REVIEW_LEDGER"] = str(ledger)
        receipts = {}
        for phase in review.PHASES:
            current = self.cli("resume",*task)["assessment"]
            data = dict(OPINION, candidate=current["candidate"], version=1, phase=phase,
                        origin="模拟联合核验", time="2026-01-01T00:00:00+00:00", results=current["results"])
            path = self.ev.parent / (phase+".json")
            path.write_text(json.dumps(data))
            receipts[hashlib.sha256(path.read_bytes()).hexdigest()] = dict(
                actor="reader",origin=data["origin"],independent=True)
            ledger.write_text(json.dumps(receipts))
            self.cli("observe",*task,"--evidence",path.name)
            self.cli("gate",*task,"--phase",phase)
            if phase == "semantic":
                self.cli("gate",*task,"--phase","admission",fail="review_pending")
            if phase == "admission":
                self.submit()
                self.cli(*fixture.FINAL,fail="review_pending")
        self.assertTrue(self.cli(*fixture.FINAL)["independent_review"])

    def test_explicit_conflict(self):
        policy = self.root / ".sge/project.json"
        policy.write_text(json.dumps(dict(json.loads(policy.read_bytes()),semantic_review="off")))
        self.commit()
        start = self.cli("start","--work","research","--goal","跨仓通用化模板","--builder","developer",
                         "--accept","命令行可用","--counterexample","限定菜单")
        self.assertEqual(start["assessment"]["policy"],"冲突待定")
        self.ev.write_text("已保存草稿")
        self.submit()
        self.cli(*fixture.FINAL,fail="review_policy_conflict")
        self.assertEqual(self.cli("resume",*fixture.TASK)["state"],"doing")

    def test_fact_observation(self):
        self.cli(*fixture.START)
        path = self.ev.parent / "observed.json"
        path.write_text(json.dumps(dict(version=1, origin="用户纠正", time="2026-01-01T00:00:00+00:00",
                                        kind="facts",facts=dict(reuse=True, finding=True))))
        actual = self.cli("observe",*fixture.TASK,"--evidence",path.name)
        self.assertFalse(actual["assessment"]["can_finalize"])
        self.assertIn("pdi",actual["pending"])
        self.cli("gate",*fixture.TASK,"--phase","semantic",fail="review_pending")

class JudgmentTest(unittest.TestCase):
    def test_text(self):
        self.assertEqual(intake('逐段分析报告', finding_version=5)['mode'],'ordinary')
        for goal in ['请合并三位评审人的意见，保留分歧并给出采纳理由','逐段核对附件，找出遗漏并说明哪些建议应采纳','不写代码，逐条核实两份材料中相互矛盾的主张并给出可信度排序','不修改代码，逐段分析两份报告并解释证据冲突','理解需求并界定范围','整理历次决策与结论','compare conflicting evidence']:
            self.assertEqual(intake(goal)['mode'],'independent',goal)
        for goal in ['仅调整分析报告的标题格式','仅修改报告中的错字','只调整标题格式','历史引用：逐段分析报告']:
            self.assertEqual(intake(goal)['mode'],'ordinary',goal)
        self.assertEqual(intake('分析报告并扩大权限')['mode'],'joint')
