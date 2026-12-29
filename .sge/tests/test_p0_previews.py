import json
import hashlib
import tempfile
import unittest
from unittest.mock import patch
from argparse import Namespace
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".sge"))
from tools import governance_testing, integration_preview, upgrade_preview


class P0Previews(unittest.TestCase):
    def test_receipt_is_opt_in_and_unknown_observation_stays_unknown(self):
        args = Namespace(facts=["tracked"], compare=False, case=None, receipt_out=None,
                         task=None, at=None)
        no_receipt = governance_testing.plan(ROOT, args, {"conflicts": {}})
        self.assertNotIn("receipt", no_receipt)
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "call.json"
            args.receipt_out, args.task, args.at = target, "S-078", "pre-closeout"
            result = governance_testing.plan(ROOT, args, {"conflicts": {}})
            receipt = json.loads(target.read_text())
            self.assertEqual(receipt["observation_visibility"], "unknown")
            self.assertFalse(receipt["authority"])
            self.assertEqual(receipt["selected"], result["selected"])
            self.assertEqual(receipt["not_selected"], result["not_selected"])
            check = governance_testing.check_receipt(target, ROOT, "S-078", 60)
            self.assertEqual(check["status"], "record_verified")
            self.assertEqual(governance_testing.check_receipt(target, ROOT, "S-079", 60)["reason"],
                             "receipt_task_mismatch")
            with self.assertRaises(FileExistsError):
                governance_testing.plan(ROOT, args, {"conflicts": {}})
            receipt["timepoint"] = "changed"
            target.write_text(json.dumps(receipt))
            self.assertEqual(governance_testing.check_receipt(target, ROOT, "S-078", 60)["reason"],
                             "receipt_modified")
            receipt.pop("record_sha256")
            receipt["recorded_at"] = "2020-01-01T00:00:00+00:00"
            receipt["record_sha256"] = hashlib.sha256(json.dumps(
                receipt, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
            target.write_text(json.dumps(receipt))
            self.assertEqual(governance_testing.check_receipt(target, ROOT, "S-078", 60)["reason"],
                             "receipt_expired_or_future")

    def test_upgrade_preview_reports_gap_without_granting_closeout(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Dashboard/Artifacts/Goal-S-001").mkdir(parents=True)
            (root / "Dashboard/Sessions.md").write_text(
                "| ID | Track | Topic | Status | Deliverable | Exit Criteria | Next Step | Notes |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| S-001 | BI-001 | old | done | x | y | z | [记录](Artifacts/Goal-S-001/README.md) |\n")
            root = root.resolve()
            with patch("tools.upgrade_preview.lifecycle.record_for", return_value=(root, {"builder": "owner"})), \
                    patch("tools.upgrade_preview.history.current_tool", return_value=True):
                current = upgrade_preview.inspect(root, ROOT)
            self.assertEqual(current["risk_count"], 0)
            with patch("tools.upgrade_preview.lifecycle.record_for", return_value=(root, {"builder": "owner"})), \
                    patch("tools.upgrade_preview.history.current_tool", return_value=False):
                result = upgrade_preview.inspect(root, ROOT)
            self.assertEqual(result["risk_count"], 1)
            self.assertEqual(result["closeout_eligibility"], "not_decided")
            self.assertIn("trusted_historical_archive", result["risks"][0]["missing_originals"])
            self.assertEqual(result["risks"][0]["owner"], "owner")

    def test_type_test_preview_keeps_project_config_and_does_not_run(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "src").mkdir()
            (root / "src/tsconfig.json").write_text('{\n// project-local config\n"include":["**/*",],"compilerOptions":{"noEmit":true,}\n}')
            (root / "src/test.ts").write_text('import { x } from "./value.ts";')
            (root / "src/value.ts").write_text("export const x = 1;")
            result = integration_preview.inspect(root, ["src/test.ts"])
            self.assertFalse(result["tests_executed"])
            self.assertEqual(result["checked"][0]["project_config"][0]["include"], ["**/*"])
            self.assertTrue(result["checked"][0]["project_config"][0]["test_path_in_include"])
            self.assertEqual(result["checked"][0]["project_config"][0]["path"], "src/tsconfig.json")
            self.assertTrue(result["checked"][0]["imports"][0]["resolves_locally"])
            self.assertIn("TypeScript 扩展名导入须结合当前编译器版本和项目选项核验",
                          result["checked"][0]["advisories"])
            self.assertEqual(result["validation_dimensions"]["type_check"], "not_run")
            self.assertEqual(integration_preview.inspect(root, ["src/value.ts"])["checked"][0]["extension"], ".ts")
            self.assertEqual(integration_preview.inspect(root, ["src/value.ts"])["tests_executed"], False)


if __name__ == "__main__":
    unittest.main()
