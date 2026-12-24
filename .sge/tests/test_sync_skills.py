"""用真实模板、Git 和离线生成的上游归档验证维护者入口。"""

from contextlib import redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import sync_skills as sync
from sync_skills import create, latest, skills

PDI = "pdi"
EVAL = "llm-artifact-evaluator"
KB = "doc-system-kb-builder"
REVIEW = "review-heuristics"


class SyncSkills(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "模板"
        for name in json.loads((ROOT / create.MANIFEST).read_bytes()):
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, self.root / name)
        create.git(self.root, "init", "-q", "--template=")
        create.git(self.root, "add", "-f", ".")
        create.git(self.root, "-c", "user.name=Tester", "-c", "user.email=t@example.invalid",
                   "commit", "-qm", "template")
        self.pins = skills._read_lock(self.root)
        self.before = self.snapshot()
        self.bad = {}
        self.current = set()
        self.errors = set()
        for context in (patch.object(sync, "ROOT", self.root),
                        patch.object(latest, "_api", side_effect=self.api),
                        patch.object(skills, "_download", side_effect=self.archive)):
            context.start()
            self.addCleanup(context.stop)

    def snapshot(self):
        return sync._snapshot(self.root, create.files(self.root, source=True))

    def api(self, repo, suffix):
        name, pin = next((n, p) for n, p in self.pins.items() if p["repo"] == repo)
        if name in self.errors:
            raise TimeoutError("超时")
        tag = pin["tag"] if name in self.current else "v98.1.2"
        if suffix == "releases/latest":
            return dict(draft=False, prerelease=False, tag_name=tag)
        self.assertEqual(suffix, "git/ref/tags/" + tag)
        commit = pin["commit"] if name in self.current else hashlib.sha1(name.encode()).hexdigest()
        return dict(ref="refs/tags/" + tag, object=dict(type="commit", sha=commit))

    def archive(self, pin):
        name = pin["path"].split("/")[-1]
        path = ROOT / ".sge/skills" / name
        prefix = pin["repo"].split("/")[-1] + "-" + pin["commit"] + "/"
        license_text = (ROOT / sync.METADATA[1]).read_text(encoding="utf-8").split(
            "## " + name + " ")[1].split("\n## ")[0].split("[LICENSE]")[1].split("\n", 1)[1]
        data = {"LICENSE": license_text.strip().encode()}
        for item in path.rglob("*"):
            if item.is_file():
                data[pin["path"] + "/" + item.relative_to(path).as_posix()] = item.read_bytes()
        if name not in self.current:
            data[pin["path"] + "/新版.md"] = b"new"
            if name == PDI:
                del data[pin["path"] + "/agents/openai.yaml"]
            if name == REVIEW:
                entry = pin["path"] + "/identity.json"
                identity = json.loads(data[entry])
                identity["version"] = pin["tag"].removeprefix("v")
                data[entry] = json.dumps(identity).encode()
        for rel, replacement in self.bad.get(name, {}).items():
            data[rel if rel == "LICENSE" else pin["path"] + "/" + rel] = replacement
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w:gz", pax_headers={"comment": pin["commit"]}) as tar:
            for rel, content in data.items():
                entry = tarfile.TarInfo(prefix + rel)
                entry.size = len(content)
                tar.addfile(entry, io.BytesIO(content))
        return raw.getvalue()

    def cli(self, *args, ok=True):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = sync.main([*args, "--json"])
        result = json.loads(buf.getvalue())
        self.assertEqual(code, 0 if ok else 1, result)
        return result

    def test_default_check_and_partial_results_never_download_or_write(self):
        self.current.add(PDI)
        report = self.cli()
        self.assertEqual(len(report["skills"]), 7)
        self.assertIn(REVIEW, {row["name"] for row in report["skills"]})
        self.assertEqual({r["status"] for r in report["skills"]}, {"有新版", "一致"})
        self.errors.add(EVAL)
        report = self.cli(ok=False)
        self.assertEqual(len(report["skills"]), 7)
        self.assertEqual([r["name"] for r in report["skills"] if "error" in r], [EVAL])
        self.cli("--all", "--apply", ok=False)
        self.cli("--apply", ok=False)
        self.cli("--skill", PDI, "--skill", PDI, ok=False)
        skills._download.assert_not_called()
        self.assertEqual(self.before, self.snapshot())

    def test_preview_and_selected_batch_update_including_retired_file(self):
        args = ("--skill", PDI, "--skill", EVAL)
        with patch.object(create, "check_stage") as execute:
            preview = self.cli(*args)
            execute.assert_not_called()
        self.assertFalse(preview["applied"])
        self.assertEqual(self.before, self.snapshot())
        self.assertIn(".sge/skills/pdi/agents/openai.yaml", preview["files"])
        self.assertIn(".sge/skills/llm-artifact-evaluator/新版.md", preview["files"])
        actual = self.cli(*args, "--apply")
        self.assertTrue(actual["applied"])
        self.assertEqual(actual["files"], preview["files"])
        updated = json.loads((self.root / sync.METADATA[0]).read_bytes())
        self.assertIn(skills._digest(updated), (self.root / sync.METADATA[2]).read_text())
        notices = (self.root / sync.METADATA[1]).read_text()
        for name, pin in updated["skills"].items():
            if name in {PDI, EVAL}:
                self.assertEqual(pin["tag"], "v98.1.2")
                self.assertIn(f"## {name} v98.1.2", notices)
                self.assertIn(f"/{pin['repo']}/blob/{pin['commit']}/LICENSE", notices)
            else:
                self.assertEqual(self.pins[name], pin)
            self.assertEqual(skills.tree_hash(self.root / ".sge/skills" / name), pin["tree_sha256"])
        create.verify_hashes(self.root, create.files(self.root, source=True))
        self.assertFalse((self.root / sync.BACKUP).exists())

    def test_already_current_no_op(self):
        self.current.update(self.pins)
        report = self.cli("--all", "--apply")
        self.assertFalse(report["applied"])
        skills._download.assert_not_called()
        self.assertEqual(self.before, self.snapshot())

    def test_review_update_preserves_other_six_and_refreshes_identity(self):
        args = ("--skill", REVIEW)
        preview = self.cli(*args)
        self.assertFalse(preview["applied"])
        self.assertEqual(self.before, self.snapshot())
        self.assertIn(f".sge/skills/{REVIEW}/identity.json", preview["files"])
        updated = self.cli(*args, "--apply")
        self.assertTrue(updated["applied"])
        self.assertEqual(updated["files"], preview["files"])
        pins = json.loads((self.root / sync.METADATA[0]).read_bytes())["skills"]
        for name in self.pins.keys() - {REVIEW}:
            self.assertEqual(pins[name], self.pins[name])
        folder = self.root / ".sge/skills" / REVIEW
        self.assertEqual(pins[REVIEW]["tag"], "v98.1.2")
        self.assertEqual(pins[REVIEW]["tree_sha256"], skills.tree_hash(folder))
        self.assertEqual(json.loads((folder / "identity.json").read_bytes())["version"], "98.1.2")

    def test_incompatible_review_identity_stops_preview_and_batch_apply(self):
        path = self.root / ".sge/skills" / REVIEW / "identity.json"
        identity = dict(json.loads(path.read_bytes()), version="98.1.2")
        for key, value in (
            ("version", "1.0.0"), ("contract_version", "v2"), ("entry", "outside.md"),
            ("name", "another"), ("tree_digest", {"algorithm": "unsupported"}),
        ):
            with self.subTest(key=key):
                invalid = json.dumps({**identity, key: value}).encode()
                self.bad = {REVIEW: {"identity.json": invalid}}
                with patch.object(create, "check_stage") as execute:
                    report = self.cli("--skill", REVIEW, "--skill", PDI, ok=False)
                    self.assertIn("审查启发式", report["error"])
                    self.cli("--skill", REVIEW, "--skill", PDI, "--apply", ok=False)
                    execute.assert_not_called()
                self.assertEqual(self.before, self.snapshot())

    def test_any_failed_member_blocks_whole_batch(self):
        for name, rel, reason in (
            (EVAL, "SKILL.md", "identity"),
            (PDI, "LICENSE", "license"),
            (KB, "scripts/check_kb_delta.py", "已审核"),
            *((KB, f"references/contracts/kb-delta-{role}-v1.schema.json", "已审核")
              for role in ("review", "intake", "record", "result")),
            (EVAL, "scripts/evaluate_artifacts.py", "doctor"),
        ):
            with self.subTest(name=name, file=rel):
                self.bad = {name: {rel: b"# incompatible"}}
                result = self.cli("--skill", name, "--skill", "dashboard-governance",
                                  "--apply", ok=False)
                self.assertIn(reason, result["error"])
                self.assertEqual(self.before, self.snapshot())

    def test_write_failure_restores_files_and_modes(self):
        replace = os.replace
        def fail_once(src, dest):
            if Path(dest) == self.root / sync.METADATA[1] and sync.BACKUP not in str(src):
                raise OSError("模拟写入中断")
            return replace(src, dest)
        with patch.object(os, "replace", side_effect=fail_once):
            result = self.cli("--skill", PDI, "--apply", ok=False)
        self.assertIn("模拟写入中断", result["error"])
        self.assertEqual(self.before, self.snapshot())
        self.assertFalse((self.root / sync.BACKUP).exists())

    def test_interrupt_after_either_rename_restores_original(self):
        replace = os.replace
        rel = ".sge/skills/pdi"
        for destination in (self.root / sync.BACKUP / rel, self.root / rel):
            with self.subTest(destination=destination):
                def interrupt(src, dest):
                    replace(src, dest)
                    if Path(dest) == destination and sync.BACKUP not in str(src):
                        raise KeyboardInterrupt

                with patch.object(os, "replace", side_effect=interrupt), self.assertRaises(
                    KeyboardInterrupt
                ):
                    self.cli("--skill", PDI, "--apply")
                self.assertEqual(self.before, self.snapshot())
                self.assertFalse((self.root / sync.BACKUP).exists())

    def test_concurrent_edit_is_preserved_during_recovery(self):
        replace = os.replace
        folder = self.root / ".sge/skills/pdi"
        def edit(src, dest):
            replace(src, dest)
            if Path(dest) == folder:
                (folder / "SKILL.md").write_bytes(b"edited during sync")
                raise OSError("interrupted")

        with patch.object(os, "replace", side_effect=edit):
            result = self.cli("--skill", PDI, "--apply", ok=False)
        self.assertIn(sync.BACKUP, result["error"])
        self.assertEqual((folder / "SKILL.md").read_bytes(), b"edited during sync")
        old = self.root / sync.BACKUP / ".sge/skills/pdi"
        self.assertEqual(skills.tree_hash(old), self.pins[PDI]["tree_sha256"])
        self.cli("--skill", PDI, "--apply", ok=False)

    def test_dirty_and_changed_during_validation_are_not_overwritten(self):
        target = self.root / ".sge/skills/pdi/SKILL.md"
        with patch.object(create, "check_stage", side_effect=lambda stage: target.write_bytes(b"mine")):
            self.cli("--skill", PDI, "--apply", ok=False)
        self.assertEqual(target.read_bytes(), b"mine")
        self.cli("--skill", PDI, "--apply", ok=False)
        self.assertEqual(target.read_bytes(), b"mine")
        target.write_bytes((ROOT / ".sge/skills/pdi/SKILL.md").read_bytes())
        self.assertEqual(self.before, self.snapshot())
        (self.root / sync.BACKUP).mkdir()
        self.cli("--skill", PDI, "--apply", ok=False)
        self.assertTrue((self.root / sync.BACKUP).is_dir())

    def test_seven_new_releases_for_creator(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp).resolve() / "stage"
            shutil.copytree(self.root, stage, ignore=shutil.ignore_patterns(".git"))
            self.assertEqual(latest.refresh(stage), dict.fromkeys(self.pins, "v98.1.2"))
            create.check_stage(stage)
            self.assertEqual(skills._download.call_count, 7)
        self.assertEqual(self.before, self.snapshot())
