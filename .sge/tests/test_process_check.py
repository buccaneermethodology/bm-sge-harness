import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import process_check


class ProcessCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        (self.root / "Dashboard/Artifacts/Goal-S-079").mkdir(parents=True)
        batch = self.root / "Dashboard/Artifacts/Goal-S-079"
        (batch / "registration.json").write_text('{"accept":["同例"]}\n')
        (self.root / "src.py").write_text("def save(): pass\ndef caller(): save()\n")
        subprocess.run(["git", "-C", str(self.root), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=Test", "-c",
                        "user.email=test@example.invalid", "commit", "-qm", "fixture"], check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_positive_observes_tracked_search_but_not_execution(self):
        out = process_check.inspect(self.root, "S-079", "save", "caller")
        self.assertFalse(out["authority"])
        symbol = next(x for x in out["facts"] if x["kind"] == "symbol_search")
        caller = next(x for x in out["facts"] if x["kind"] == "caller_search")
        self.assertIn("src.py:1", symbol["matches"])
        self.assertIn("src.py:2", caller["matches"])
        self.assertEqual(out["evidence"]["status"], "unknown")
        self.assertTrue(any("自述真实性" in value for value in out["unknown"]))

    def test_positive_declared_path_comparison_and_event_trigger(self):
        batch = self.root / "Dashboard/Artifacts/Goal-S-079"
        (batch / "start.json").write_text(json.dumps({"goal": "导出清单并保存日志，不得外发",
            "accept": ["导出清单"]}, ensure_ascii=False))
        (batch / "events").mkdir()
        (batch / "events/000001.json").write_text('{"kind":"record_failed"}')
        (batch / "events/000002.json").write_text('{"kind":"amend"}')
        (batch / "events/000003.json").write_text('{"kind":"dependency_added"}')
        source = self.root / "src.py"
        evidence = batch / "evidence.json"
        evidence.write_text(json.dumps({"version": 1, "declared_paths": ["src.py"], "items": [
            {"path": "src.py", "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}]}))
        out = process_check.inspect(self.root, "S-079", "save", evidence=evidence)
        compare = next(x for x in out["facts"] if x["kind"] == "declared_vs_observed_paths")
        self.assertEqual(compare["missing"], [])
        self.assertEqual(compare["undeclared"], [])
        obligations = next(x for x in out["facts"] if x["kind"] == "original_obligation_candidates")
        literal = next(x for x in obligations["items"] if "uncovered_verbatim" in x)
        self.assertIn("保存日志", literal["uncovered_verbatim"])
        self.assertIn("不得外发", literal["restrictions_verbatim"])
        events = next(x for x in out["facts"] if x["kind"] == "task_event_inventory")["events"]
        self.assertEqual(events[0]["triggers"], ["失败记录"])
        self.assertIn("技能", events[1]["action"])
        self.assertIn("依赖", events[2]["action"])

    def test_positive_digest_binds_bytes_only(self):
        source = self.root / "src.py"
        evidence = self.root / "Dashboard/Artifacts/Goal-S-079/evidence.json"
        evidence.write_text(json.dumps({"version": 1, "items": [{"path": "src.py",
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "claim": "测试已通过",
            "source": "observed"}]}))
        out = process_check.inspect(self.root, "S-079", evidence=evidence)
        item = out["evidence"]["items"][0]
        self.assertEqual(item["binding"], "matched")
        self.assertEqual(item["observation"], "file_bytes_observed")
        self.assertEqual(item["claimed_source"], "observed")
        self.assertIn("自述", out["evidence"]["limit"])

    def test_counterexample_changed_digest_and_missing_task(self):
        evidence = self.root / "evidence.json"
        evidence.write_text('{"version":1,"items":[{"path":"src.py","sha256":"' + "0" * 64 + '"}]}')
        out = process_check.inspect(self.root, evidence=evidence)
        self.assertEqual(out["evidence"]["items"][0]["binding"], "mismatch_or_missing")
        with self.assertRaisesRegex(ValueError, "missing_task_directory"):
            process_check.inspect(self.root, "S-080")

    def test_counterexample_outside_evidence_rejected(self):
        outside = Path(self.tmp.name).parent / "outside.json"
        try:
            outside.write_text('{"version":1,"items":[]}')
            with self.assertRaisesRegex(ValueError, "evidence_outside_project_or_unsafe"):
                process_check.inspect(self.root, evidence=outside)
        finally:
            outside.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
