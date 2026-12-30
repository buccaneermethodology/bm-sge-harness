"""旧原件、当前判断、实际授权分别核验。"""
import copy
import sys
import unittest
from unittest.mock import patch

import test_lifecycle as fixture
sys.path.insert(0, str(fixture.ROOT / ".sge"))
from tools import history, lifecycle, orchestration
from tools.common import encoded, load


class LegacyFormat(unittest.TestCase):
    def test_finish_version_controls_replay(self):
        rec = dict(verifier="old")
        final = dict(assessment_binding=1, closing_verifier="new",
                     assessment=dict(checks=["original"], independent_review=False))
        current = dict(assessment=dict(checks=["changed"], independent_review=False))
        with patch.object(history, "verifier", return_value="new"):
            self.assertIs(history.original_projection(rec, final, current, {}), current)
        with patch.object(history, "verifier", return_value="later"):
            self.assertEqual(history.original_projection(rec, final, current, {})["assessment"], final["assessment"])

    def test_old_authority_row_is_exact_not_a_blanket_exception(self):
        rec = dict(rules=history.PATCH_RULES, verifier=history.PATCH_VERIFIER)
        report = dict(facts={"external": True}, independent_review=False, checks=[
            orchestration.check("authority", "not_applicable", "现行规则", [], "执行者核实")])
        current = dict(assessment=report, independent_review=False, may_publish=False)
        original = copy.deepcopy(current)
        original["assessment"]["checks"][0] = dict(id="authority", status="unknown",
            blocks=["external"], reason="按对象、期限、预算、撤回及线程核对",
            next="临近动作复核真实原件", evidence=[])
        state = {}
        self.assertEqual(history.original_projection(rec, original, current, state), original)
        self.assertEqual(state["semantic_changes"]["fields"], ["checks"])
        self.assertEqual(report["checks"][0]["status"], "not_applicable")
        # 即使把历史报告换成与当前完全相同的报告，也不能当成旧版原件。
        self.assertEqual(history.original_projection(rec, current, current, {}), original)
        for field, value in (("status", "pass"), ("reason", "已授权"), ("blocks", [])):
            fake = copy.deepcopy(original)
            fake["assessment"]["checks"][0][field] = value
            self.assertNotEqual(history.original_projection(rec, fake, current, {}), fake)
        self.assertNotEqual(history.original_projection(dict(rec, verifier="other"), original, current, {}), original)


class CurrentReplay(unittest.TestCase):
    cli = fixture.Lifecycle.cli
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit
    capture = fixture.Lifecycle.capture

    def setUp(self):
        fixture.Lifecycle.setUp(self)
        self.cli("start", *self.scope)
        self.src.write_text("old")
        self.ev.write_text("保留两行")
        self.capture()
        self.cli("finish", "--id", "S-001")
        self.folder = self.ev.parent
        self.receipt = self.folder / "completion.json"
        self.rec = load(self.folder / "start.json")
        self.row = [s.strip() for s in (self.root/"Dashboard/Sessions.md").read_text().splitlines()[-1].strip("|").split("|")]

    def replay(self):
        return lifecycle.verify_pages(self.folder, self.rec, self.row)

    def test_reassessment_cannot_override_integrity_or_security(self):
        before = self.receipt.read_bytes()
        snapshot = orchestration.snapshot

        def revised(*args, **kwargs):
            report = snapshot(*args, **kwargs)
            report["checks"][0]["reason"] = "新版规则解释"
            return report

        with patch.object(orchestration, "snapshot", revised):
            with self.assertRaisesRegex(ValueError, "completion_or_evidence_drift"):
                self.replay()
            with patch.object(history, "verifier", return_value="new-runtime"):
                state, _ = self.replay()
                self.assertEqual(state["semantic_changes"]["fields"], ["checks", "review"])
                self.assertEqual(self.receipt.read_bytes(), before)
                fake = load(self.receipt)
                fake["assessment"]["checks"][0]["reason"] = "伪造历史"
                self.receipt.write_bytes(encoded(fake))
                with self.assertRaisesRegex(ValueError, "task_page_drift"):
                    self.replay()
                self.receipt.write_bytes(before)
                self.ev.write_text("篡改")
                with self.assertRaisesRegex(ValueError, "evidence_drift"):
                    self.replay()
                self.ev.write_text("保留两行")

        def blocked(*args, **kwargs):
            report = snapshot(*args, **kwargs)
            report["checks"].append(orchestration.check("authority", "fail", "权限撤销", ["external"], "暂停"))
            return report

        with patch.object(history, "verifier", return_value="new-runtime"), patch.object(orchestration, "snapshot", blocked):
            with self.assertRaisesRegex(ValueError, "external_authority_pending"):
                self.replay()

        def restricted(*args, **kwargs):
            report = snapshot(*args, **kwargs)
            report["checks"].append(orchestration.check("restriction", "fail", "当前受限", [scope], "暂停"))
            report["can_finalize"] = scope != "conclusion"
            return report

        with patch.object(history, "verifier", return_value="new-runtime"), patch.object(orchestration, "snapshot", restricted):
            for scope in ("conclusion", "security", "acceptance"):
                with self.subTest(scope=scope), self.assertRaisesRegex(ValueError, "current_conclusion_blocked"):
                    self.replay()
            scope = "implementation"
            state, _ = self.replay()
            self.assertIn("checks", state["semantic_changes"]["fields"])
