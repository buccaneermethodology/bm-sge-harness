"""Future releases are simulated locally. No API, cache or live user account required."""

from pathlib import Path
import hashlib
import json
import shutil
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".sge"))
from tools import latest, skills  # noqa: E402


class Releases(unittest.TestCase):
    def setUp(self):
        self.pin = skills._read_lock(ROOT)[skills.CORE[0]]
        self.release = {"tag_name": "v91.2.3", "draft": False, "prerelease": False}
        self.ref = {"ref": "refs/tags/v91.2.3", "object": {"type": "tag", "sha": "a" * 40}}
        self.tag = {
            "tag": "v91.2.3",
            "sha": "a" * 40,
            "object": {"type": "commit", "sha": "b" * 40},
        }

    def test_follow_annotated_tag(self):
        with patch.object(latest, "_api", side_effect=[self.release, self.ref, self.tag]):
            self.assertEqual(latest._release(self.pin)["commit"], "b" * 40)

    def test_reject_downgrades_and_same_version_alias(self):
        for old in ("v100.0.0", "91.2.3"):
            with (
                patch.object(latest, "_api", side_effect=[self.release, self.ref, self.tag]),
                self.assertRaisesRegex(ValueError, "回退"),
            ):
                latest._release(dict(self.pin, tag=old))

    def test_reject_incomplete_release_and_retag(self):
        for key, value in (("draft", True), ("prerelease", True), ("tag_name", "v99.0.1-rc1")):
            with (
                patch.object(latest, "_api", return_value={**self.release, key: value}),
                self.assertRaises(ValueError),
            ):
                latest._release(self.pin)
        with (
            patch.object(latest, "_api", side_effect=[self.release, self.ref, self.tag]),
            self.assertRaisesRegex(ValueError, "moved"),
        ):
            latest._release(dict(self.pin, tag="v91.2.3"))

    def test_new_compatible_release_rebinds_only_staged_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp).resolve() / "new"
            shutil.copytree(ROOT, stage, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            old = (ROOT / ".sge/skills.lock.json").read_bytes()

            def incoming(name, pin, parent, notice):
                folder = parent / name
                shutil.copytree(ROOT / ".sge/skills" / name, folder)
                if name != skills.CORE[0]:
                    return pin
                (folder / "new.txt").write_text("an additional fixture")
                return dict(
                    pin, tree_sha256=skills.tree_hash(folder), commit="b" * 40, tag="v91.2.3"
                )

            with patch.object(latest, "_materialize", side_effect=incoming):
                versions = latest.refresh(stage)
            self.assertEqual(versions[skills.CORE[0]], "v91.2.3")
            self.assertEqual(old, (ROOT / ".sge/skills.lock.json").read_bytes())
            self.assertIn(
                "v91.2.3", (stage / ".sge/THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
            )
            hashes = json.loads((stage / ".sge/template-sha256.json").read_bytes())
            for name in [
                ".sge/skills.lock.json",
                ".sge/tools/skills.py",
                ".sge/skills/" + skills.CORE[0] + "/new.txt",
            ]:
                self.assertEqual(
                    hashes[name], hashlib.sha256((stage / name).read_bytes()).hexdigest()
                )
            call = [sys.executable, "-I", "-B", ".sge/sge.py", "doctor", "--offline"]
            self.assertTrue(json.loads(subprocess.check_output(call, cwd=stage))["ready"])
            (stage / ".sge/skills.lock.json").write_bytes(old)
            self.assertNotEqual(subprocess.run(call, cwd=stage, capture_output=True).returncode, 0)
