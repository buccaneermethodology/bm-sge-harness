"""仅用临时副本。真实技能测试通过环境变量启用，无需联网或安装。"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".sge"))
from tools import knowledge  # noqa: E402


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "project"
        self.root.mkdir()
        shutil.copytree(ROOT / "kb/data/strategy", self.root / "kb/data/strategy")
        self.source = self.root / "kb/data/strategy/strategy_human_ai_development.json"
        self.page = self.root / "kb/docs/strategy/Strategy_Human_AI_Development.md"

    def test_rebuild_drift_and_manual_repair(self):
        with self.assertRaisesRegex(ValueError, "KB-RENDER-DRIFT"):
            knowledge.render(self.root, check=True)
        self.assertFalse((self.root / "kb/docs").exists())
        result = knowledge.render(self.root)
        self.assertEqual(len(result["changed"]), 2)
        for rel in result["files"]:
            self.assertEqual((self.root / rel).read_bytes(), (ROOT / rel).read_bytes())
        original = self.page.read_bytes()
        self.assertIn(b"```mermaid\nflowchart", original)
        self.assertFalse(knowledge.render(self.root)["changed"])
        drift = original.replace(b"\n", b"\r\n")
        self.page.write_bytes(drift)
        with self.assertRaisesRegex(ValueError, self.page.name):
            knowledge.render(self.root, check=True)
        self.assertEqual(self.page.read_bytes(), drift)
        self.assertEqual(
            knowledge.render(self.root)["changed"], [self.page.relative_to(self.root).as_posix()]
        )
        self.assertEqual(self.page.read_bytes(), original)
        knowledge.render(self.root, check=True)

    def test_standalone_renderer_uses_target_project(self):
        command = [sys.executable, "-I", "-B", knowledge.__file__, "render", "--check"]
        knowledge.render(self.root)
        result = subprocess.run(command, cwd=self.root, capture_output=True, check=True)
        self.assertEqual(json.loads(result.stdout)["changed"], [])
        self.page.write_bytes(b"manual edit")
        result = subprocess.run(command, cwd=self.root, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"KB-RENDER-DRIFT", result.stderr)
        self.assertEqual(self.page.read_bytes(), b"manual edit")

    def test_edit_diagram_in_source(self):
        doc = json.loads(self.source.read_bytes())
        doc["sections"][0]["mermaid"].append("    M -->|通知| C[贡献者]")
        self.source.write_text(json.dumps(doc), encoding="utf-8")
        knowledge.render(self.root)
        self.assertIn("通知| C[贡献者]", self.page.read_text(encoding="utf-8"))
        knowledge.render(self.root, check=True)

    def test_invalid_source_and_path_are_not_writes(self):
        doc = json.loads(self.source.read_bytes())
        for key, value in [("output_path", "../other.md"), ("metadata", {}), ("sections", [])]:
            self.source.write_text(json.dumps({**doc, key: value}), encoding="utf-8")
            with self.assertRaises(ValueError):
                knowledge.render(self.root)
        self.source.write_bytes(b'{"doc_id":1,"doc_id":2}')
        with self.assertRaisesRegex(ValueError, "重复"):
            knowledge.render(self.root)
        self.assertFalse((self.root / "kb/docs").exists())

    def test_no_symlink_writes(self):
        (self.root / "kb/docs").symlink_to(self.base, target_is_directory=True)
        with self.assertRaises(ValueError):
            knowledge.render(self.root)
        self.assertFalse((self.base / "strategy").exists())

    def inputs(self):
        # 无效原件专供拒绝路径测试，不能形成项目复核。
        self.external = self.base / "evidence"
        self.external.mkdir()
        env = patch.dict(os.environ, SGE_KB_EVIDENCE=str(self.external))
        env.start()
        self.addCleanup(env.stop)
        self.request = self.root / "request.json"
        self.data = dict(
            task_key="test:invalid",
            baseline="a" * 40,
            candidate="b" * 40,
            intake_sha256="0" * 64,
            review_sha256="1" * 64,
        )
        for role in ("intake", "record", "review"):
            self.data[role] = role + ".json"
            (self.external / self.data[role]).write_bytes(b"{}")
        self.request.write_text(json.dumps(self.data), encoding="utf-8")

    def test_untrusted_request_cannot_select_command_or_files(self):
        self.inputs()
        external = self.external / "request.json"
        external.write_bytes(self.request.read_bytes())
        with patch.object(subprocess, "run") as run:
            with self.assertRaises(ValueError):
                knowledge.verify_delta(self.root, self.base, external)
            self.request.unlink()
            self.request.symlink_to(external)
            with self.assertRaises(ValueError):
                knowledge.verify_delta(self.root, self.base, self.request)
            self.request.unlink()
            for key, value in [
                ("render_check", ["other"]),
                ("baseline", "HEAD"),
                ("review", "../project/request.json"),
                ("record", "review.json"),
                ("candidate", "none"),
                ("intake_sha256", ""),
            ]:
                self.request.write_text(json.dumps({**self.data, key: value}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    knowledge.verify_delta(self.root, self.base, self.request)
            run.assert_not_called()

    def test_missing_baseline_cannot_start_checker(self):
        self.inputs()
        del self.data["baseline"]
        with patch.object(subprocess, "run") as run:
            for fields in ({"baseline": ""}, {}, {"baseline": None}, {"baseline": "HEAD"}):
                with self.subTest(fields=fields):
                    self.request.write_text(json.dumps(self.data | fields), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "Git 基线"):
                        knowledge.verify_delta(self.root, self.base, self.request)
                    run.assert_not_called()

    def test_request_directory_and_legacy_override(self):
        self.inputs()
        folder = self.root / "任务"
        folder.mkdir()
        request = folder / "request.json"
        request.write_bytes(self.request.read_bytes())
        for role in knowledge._ROLES:
            (folder / self.data[role]).write_bytes(b"{}")
        self.assertEqual(knowledge._request(self.root, request)[3]["review"].parent, self.external)
        os.environ.pop("SGE_KB_EVIDENCE")
        self.assertEqual(knowledge._request(self.root, request)[3]["review"].parent, folder)
        for name in ("../request.json", str(self.request), "record.json"):
            request.write_text(json.dumps(self.data | {"review": name}), encoding="utf-8")
            with self.assertRaises(ValueError):
                knowledge._request(self.root, request)
        request.write_bytes(self.request.read_bytes())
        (folder / "review.json").unlink()
        (folder / "review.json").symlink_to(self.external / "review.json")
        with self.assertRaises(ValueError):
            knowledge._request(self.root, request)

    def test_untrusted_root_or_checker(self):
        self.inputs()
        with patch.object(subprocess, "run") as run:
            for base in ("", str(self.root), str(self.external)):
                with patch.dict(os.environ, SGE_KB_EVIDENCE=base):
                    with self.assertRaises(ValueError):
                        knowledge.verify_delta(self.root, self.base, self.request)
            run.assert_not_called()

    def test_adapter_checks_result_identity_and_renderer(self):
        # 模拟子进程返回，仅检查调用方协议，不能当作真实技能或业务验收。
        self.inputs()
        (self.external / "intake.json").write_bytes(b'{"kb_roots":["kb"]}')
        pins = {
            k + "_sha256": digest((self.external / self.data[k]).read_bytes())
            for k in ("intake", "record", "review")
        }
        self.data.update({k: pins[k] for k in ("intake_sha256", "review_sha256")})
        self.request.write_text(json.dumps(self.data), encoding="utf-8")
        identity = {k: self.data[k] for k in ("task_key", "baseline", "candidate")}

        def response(argv, **kwargs):
            self.assertEqual(kwargs["cwd"], self.root)
            renderer = argv[argv.index("--render-check") + 1 :]
            self.assertEqual(renderer[-2:], ["render", "--check"])
            sha = digest(json.dumps(renderer, separators=(",", ":")).encode())
            result = dict(
                identity,
                **pins,
                schema_version="1.0",
                findings=[],
                status="no_update",
                render_check=dict(status="pass", exit_code=0, argv_sha256=sha),
            )
            return subprocess.CompletedProcess(argv, 0, json.dumps(result | override).encode(), b"")

        with (
            patch.object(knowledge, "_checker", return_value=self.base / "checker.py"),
            patch.object(subprocess, "run", side_effect=response),
        ):
            for override in [
                {"task_key": "other"},
                {"record_sha256": "0" * 64},
                {"status": "blocked"},
                {"findings": ["error"]},
                {"render_check": {}},
            ]:
                with self.assertRaises(ValueError):
                    knowledge.verify_delta(self.root, self.base, self.request)
            for status in ("complete", "no_update"):
                override = {"status": status}
                actual = knowledge.verify_delta(self.root, self.base, Path("request.json"))
                self.assertEqual(actual["status"], status)

    @unittest.skipUnless(os.environ.get("SGE_KB_TEST_SKILL"), "需要外部已审核技能目录")
    def test_real_checker_rejects_unbound_input(self):
        self.inputs()
        skill = Path(os.environ["SGE_KB_TEST_SKILL"])
        with self.assertRaisesRegex(ValueError, "KB-DELTA-BINDING"):
            knowledge.verify_delta(self.root, skill, self.request)
        for role in knowledge._ROLES:
            (self.root / self.data[role]).write_bytes(b"{}")
        os.environ.pop("SGE_KB_EVIDENCE")
        with self.assertRaisesRegex(ValueError, "KB-DELTA-BINDING"):
            knowledge.verify_delta(self.root, skill, self.request)
        self.data["intake_sha256"] = digest(b"{}")
        self.request.write_text(json.dumps(self.data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "KB-DELTA-SCHEMA"):
            knowledge.verify_delta(self.root, skill, self.request)


if __name__ == "__main__":
    unittest.main()
