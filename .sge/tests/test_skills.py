"""离线安装契约。显式设置 BM_SGE_TEST_NETWORK=1 可另跑匿名公网测试。"""

import hashlib
import io
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".sge" / "tools"))
import skills  # noqa: E402

CORE = (
    "sge-governed-checkpoints",
    "dashboard-governance",
    "contract-first-delivery",
    "doc-system-kb-builder",
)
EXTRAS = ("pdi", "llm-artifact-evaluator")
REVIEW = "review-heuristics"
BUNDLED = CORE + EXTRAS + (REVIEW,)
LOCK = ROOT / ".sge" / "skills.lock.json"


def digest(value):
    return hashlib.sha256(
        json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    ).hexdigest()


def files(pin):
    return {
        "SKILL.md": b"test",
        "scripts/run.py": pin["commit"].encode(),
        "scripts/stop_gate.py": b"",
        "scripts/workflow_delivery.py": b"",
    }


def fake_lock(commit):
    data = json.loads(LOCK.read_bytes())
    for name, pin in data["skills"].items():
        if name == CORE[0]:
            pin.update(commit=commit, tag="v0.0." + commit[0])
        manifest = [["scripts", "d"]]
        for rel, raw in files(pin).items():
            manifest.append([rel, "f", hashlib.sha256(raw).hexdigest()])
        pin["tree_sha256"] = digest(sorted(manifest))
    return data


def archive(pin, *, comment=None, extra=None, kind=tarfile.REGTYPE, changed=False):
    buf = io.BytesIO()
    prefix = pin["repo"].split("/")[-1] + "-" + pin["commit"] + "/" + pin["path"] + "/"
    with tarfile.open(
        fileobj=buf, mode="w:gz", pax_headers={"comment": comment or pin["commit"]}
    ) as tar:
        for rel, raw in files(pin).items():
            if changed and rel == "scripts/run.py":
                raw = b"other"
            info = tarfile.TarInfo(prefix + rel)
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
        if extra:
            info = tarfile.TarInfo(prefix + extra if not extra.startswith("/") else extra)
            info.type = kind
            info.linkname = "../elsewhere"
            tar.addfile(info)
    return buf.getvalue()


class Installer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.home = self.base / "home"
        self.root = self.base / "project"
        self.lock = self.root / ".sge" / LOCK.name
        self.lock.parent.mkdir(parents=True)
        self.old = fake_lock("1" * 40)
        self.new = fake_lock("2" * 40)
        self.use(self.old)
        for context in (
            patch.dict(os.environ, SGE_HOME=str(self.home)),
            patch.object(
                skills,
                "_TRUSTED_LOCKS",
                skills._TRUSTED_LOCKS | {digest(self.old), digest(self.new)},
            ),
        ):
            context.start()
            self.addCleanup(context.stop)
        download = patch.object(skills, "_download", side_effect=archive)
        self.download = download.start()
        self.addCleanup(download.stop)

    def use(self, data):
        self.lock.write_text(json.dumps(data), encoding="utf-8")

    def test_shipped_lock_and_tampering(self):
        real = skills._read_lock(ROOT)
        self.assertEqual(set(real), set(BUNDLED))
        for pin in real.values():
            self.assertRegex(pin["tag"], r"^v?\d+\.\d+\.\d+$")
            self.assertIs(pin["optional"], False)
        for name in BUNDLED:
            data = json.loads(LOCK.read_bytes())
            del data["skills"][name]
            self.use(data)
            with self.assertRaises(ValueError):
                skills.resolve(self.root, install=True)
        for field, bad in (
            ("optional", True),
            ("path", "../outside"),
            ("tag", "v9.0.0"),
            ("repo", "someone/other"),
            ("commit", "f" * 40),
            ("tree_sha256", "f" * 64),
        ):
            data = json.loads(LOCK.read_bytes())
            data["skills"][CORE[0]][field] = bad
            self.use(data)
            with self.assertRaises(ValueError):
                skills.resolve(self.root, install=True)
        self.lock.write_text('{"version":1,' + LOCK.read_text()[1:], encoding="utf-8")
        with self.assertRaises(ValueError):
            skills.resolve(self.root, install=True)
        self.download.assert_not_called()

    def test_default_offline_and_extras(self):
        for kwargs in (
            {},
            {"install": True, "offline": True},
            {"install": True, "extras": ["other"]},
            {"install": True, "extras": [REVIEW]},
        ):
            with self.assertRaises(ValueError):
                skills.resolve(self.root, **kwargs)
        self.download.assert_not_called()
        self.assertFalse(self.home.exists())
        paths = skills.resolve(self.root, install=True)
        self.assertEqual(tuple(paths), BUNDLED)
        for extras in ((), EXTRAS, "pdi", ["pdi", "pdi"]):
            self.assertEqual(skills.resolve(self.root, offline=True, extras=extras), paths)
        self.assertEqual(self.download.call_count, len(BUNDLED))

    def test_missing_or_modified_specialist_blocks_offline_use(self):
        paths = skills.resolve(self.root, install=True)
        self.download.reset_mock()
        for name in EXTRAS + (REVIEW,):
            with self.subTest(name=name):
                entry = paths[name] / "SKILL.md"
                original = entry.read_bytes()
                entry.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, name):
                    skills.resolve(self.root, install=True)
                entry.write_bytes(original)
                backup = self.base / name
                paths[name].rename(backup)
                with self.assertRaisesRegex(ValueError, name):
                    skills.resolve(self.root, offline=True)
                backup.rename(paths[name])
        self.download.assert_not_called()

    def test_only_an_absent_review_directory_can_be_optional(self):
        paths = skills.resolve(self.root, install=True)
        self.download.reset_mock()
        path = paths[REVIEW]
        backup = self.base / "review"
        path.rename(backup)
        optional = dict(offline=True, allow_missing_review=True)
        self.assertEqual(tuple(skills.resolve(self.root, **optional)), CORE + EXTRAS)
        with self.assertRaisesRegex(ValueError, REVIEW):
            skills.resolve(self.root, offline=True)
        with self.assertRaisesRegex(ValueError, "布尔"):
            skills.resolve(self.root, allow_missing_review=1)
        path.symlink_to(backup, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "链接"):
            skills.resolve(self.root, **optional)
        path.unlink()
        path.mkdir()
        with self.assertRaisesRegex(ValueError, REVIEW):
            skills.resolve(self.root, **optional)
        path.rmdir()
        paths[EXTRAS[0]].rename(self.base / "pdi")
        with self.assertRaisesRegex(ValueError, "pdi"):
            skills.resolve(self.root, **optional)
        self.download.assert_not_called()

    def test_independent_upgrade_and_rollback(self):
        old = skills.resolve(self.root, install=True)
        other = self.base / "other"
        shutil.copytree(self.root, other)
        self.use(self.new)
        with self.assertRaises(ValueError):
            skills.resolve(self.root, install=True)
        backup = self.base / "backup"
        old[CORE[0]].rename(backup)
        new = skills.resolve(self.root, install=True)
        self.assertEqual(self.download.call_count, len(BUNDLED) + 1)
        self.assertEqual((new[CORE[0]] / "scripts/run.py").read_bytes(), b"2" * 40)
        self.assertEqual(
            (skills.resolve(other)[CORE[0]] / "scripts/run.py").read_bytes(), b"1" * 40
        )
        new[CORE[0]].rename(self.base / "updated")
        backup.rename(old[CORE[0]])
        self.use(self.old)
        self.download.reset_mock()
        self.assertEqual(skills.resolve(self.root, offline=True), old)
        self.download.assert_not_called()
        self.assertFalse(self.home.exists())

    def test_pollution_is_not_repaired_in_place(self):
        first = skills.resolve(self.root, install=True)[CORE[0]]
        self.download.reset_mock()
        script = first / "scripts" / "run.py"
        original = script.read_bytes()
        for action in ("edit", "remove", "execute", "link", "hard", "extra", "empty"):
            with self.subTest(action=action):
                extra = first / "extra"
                if action == "edit":
                    script.write_bytes(b"changed")
                elif action == "remove":
                    script.unlink()
                elif action == "execute":
                    script.chmod(0o700)
                elif action == "link":
                    script.unlink()
                    script.symlink_to(first / "SKILL.md")
                elif action == "hard":
                    extra.hardlink_to(script)
                elif action == "extra":
                    extra.write_bytes(b"")
                else:
                    extra.mkdir()
                with self.assertRaises(ValueError):
                    skills.resolve(self.root, install=True)
                if action == "edit":
                    self.assertEqual(script.read_bytes(), b"changed")
                if extra.exists():
                    extra.rmdir() if extra.is_dir() else extra.unlink()
                script.unlink(missing_ok=True)
                script.write_bytes(original)
        self.download.assert_not_called()

    def test_links_and_unsafe_home(self):
        outside = self.base / "outside"
        outside.mkdir()
        for path in (self.root / ".sge/skills", self.root / ".sge/skills" / CORE[0]):
            path.parent.mkdir(exist_ok=True)
            path.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(ValueError):
                skills.resolve(self.root, install=True)
            path.unlink()
        self.lock.unlink()
        self.lock.symlink_to(LOCK)
        with self.assertRaises(ValueError):
            skills.resolve(self.root, install=True)
        self.download.assert_not_called()
        self.assertEqual(list(outside.iterdir()), [])

    def test_bad_download_never_published(self):
        for opts in (
            {"extra": "../escape"},
            {"extra": "/absolute"},
            {"extra": "a\\b"},
            {"extra": "SKILL.md"},
            {"extra": "link", "kind": tarfile.SYMTYPE},
            {"extra": "link", "kind": tarfile.LNKTYPE},
            {"extra": "pipe", "kind": tarfile.FIFOTYPE},
            {"changed": True},
            {"comment": "0" * 40},
        ):
            with self.subTest(opts=opts):
                self.download.side_effect = lambda pin: archive(pin, **opts)
                with self.assertRaises(ValueError):
                    skills.resolve(self.root, install=True)
                self.assertFalse(list(self.home.rglob("SKILL.md")))
                self.assertFalse(list(self.base.rglob("escape")))
        self.download.side_effect = OSError("network")
        with self.assertRaises(ValueError):
            skills.resolve(self.root, install=True)
        self.download.side_effect = archive
        self.assertEqual(tuple(skills.resolve(self.root, install=True)), BUNDLED)

    def test_dependencies_only_for_called_scripts(self):
        with patch.object(skills.importlib.metadata, "version", return_value="0") as version:
            paths = skills.resolve(self.root, install=True)
            self.assertTrue(skills.script_path(paths, CORE[0], "run.py").is_file())
            self.assertTrue(skills.script_path(paths, CORE[1], "stop_gate.py").is_file())
            version.assert_not_called()
            for filename in ("stop_gate.py", "workflow_delivery.py"):
                with self.assertRaisesRegex(ValueError, "jsonschema==4.26.0"):
                    skills.script_path(paths, CORE[0], filename)
            with self.assertRaises(ValueError):
                skills.script_path(paths, CORE[0], "../run.py")


class BundledSkills(unittest.TestCase):
    def cli(self, *args, root=ROOT):
        return json.loads(
            subprocess.check_output(
                [sys.executable, "-I", "-B", ".sge/sge.py", *args],
                cwd=root,
                timeout=30,
            )
        )

    def test_offline_doctor_and_task_routing(self):
        result = self.cli("doctor", "--offline")
        self.assertTrue(result["ready"])
        self.assertEqual(set(result["skills"]), set(BUNDLED))
        for work, expected in (
            (["consult"], CORE[:1]),
            (["repair"], CORE),
            (["repair", "pdi"], CORE + ("pdi",)),
            (["repair", "evaluation"], CORE + ("llm-artifact-evaluator",)),
            (["pdi"], CORE[:2] + ("pdi",)),
            (["evaluation"], CORE[:2] + ("llm-artifact-evaluator",)),
            (["pdi", "evaluation", "evaluation", "pdi"], CORE[:2] + EXTRAS),
            (["repair", "--review-target", "behavior"], CORE + (REVIEW,)),
        ):
            with self.subTest(work=work):
                route = self.cli("route", "--work", *work)
                self.assertEqual(tuple(route["skills"]), expected)
                self.assertEqual(route["optional_unavailable"], [])
                self.assertEqual(set(route["entries"]), set(expected))
                self.assertEqual(set(route["skill_sources"]), set(expected))
                for name in expected:
                    self.assertEqual(route["skill_sources"][name]["source"], "project")
                    self.assertEqual(
                        Path(route["entries"][name]), ROOT / ".sge/skills" / name / "SKILL.md"
                    )

    def test_legacy_project_configuration_and_extra_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for directory in (".sge", "Dashboard", "kb"):
                shutil.copytree(ROOT / directory, root / directory)
            config = root / ".sge/project.json"
            data = json.loads(config.read_bytes())
            data["optional_skills"] = ["pdi"]
            config.write_text(json.dumps(data), encoding="utf-8")
            report = self.cli(
                "doctor", "--offline", "--extra", "pdi", "--extra", EXTRAS[1], root=root
            )
            self.assertEqual(set(report["skills"]), set(BUNDLED))
            route = self.cli("route", "--work", "evaluation", root=root)
            self.assertEqual(tuple(route["skills"]), CORE[:2] + (EXTRAS[1],))


@unittest.skipUnless(os.environ.get("BM_SGE_TEST_NETWORK") == "1", "仅在显式联网测试时下载")
class PublicPackages(unittest.TestCase):
    def test_download_and_reuse(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(os.environ, SGE_HOME=str(Path(tmp).resolve())),
        ):
            project = Path(tmp).resolve() / "fresh"
            (project / ".sge").mkdir(parents=True)
            shutil.copyfile(LOCK, project / ".sge" / LOCK.name)
            paths = skills.resolve(project, install=True)
            self.assertEqual(set(paths), set(BUNDLED))
            for name, script, arg in (
                (CORE[0], "task_classifier.py", "--help"),
                (CORE[1], "validate_dashboard.py", "--help"),
                (
                    CORE[2],
                    "validate_contract_package.py",
                    str(paths[CORE[2]] / "examples/minimal-contract"),
                ),
                (CORE[3], "check_kb_delta.py", "--help"),
                (EXTRAS[1], "evaluate_artifacts.py", "--help"),
            ):
                entry = skills.script_path(paths, name, script)
                subprocess.run(
                    [sys.executable, "-E", "-s", "-B", str(entry), arg],
                    cwd=tmp,
                    capture_output=True,
                    check=True,
                    timeout=30,
                )
            with patch.object(skills, "_download", side_effect=AssertionError):
                self.assertEqual(skills.resolve(project, offline=True, extras=EXTRAS), paths)


if __name__ == "__main__":
    unittest.main()
