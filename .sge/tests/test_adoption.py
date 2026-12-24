"""在隔离的模板和产品目录验证接入，不接触真实项目。"""

import json
import os
import shutil
from pathlib import Path
from stat import S_IMODE
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import adoption, changes

TOOL = ".sge/tools/example.py"
BOARD = "Dashboard/Sessions.md"
WORKFLOW = ".github/workflows/sge-check.yml"
DOC = "AGENTS.md"
BLOCK = b"<!-- BM-SGE:BEGIN -->\ncheck\n<!-- BM-SGE:END -->"
LOCAL = "\ufeff# 产品\r\n原有约定  ".encode()


def write(root, name, data):
    path = root / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(data)
    return path


def snapshot(root):
    return {
        p.relative_to(root).as_posix(): (
            S_IMODE(p.stat().st_mode),
            p.read_bytes() if p.is_file() else None,
        )
        for p in root.rglob("*")
    }


class AdoptionTests(unittest.TestCase):
    def setUp(self):
        # 通用合并和故障测试只使用小夹具。完整技能包另走真实入口。
        bundle = patch.object(adoption, "bundle", return_value={})
        self.addCleanup(bundle.stop)
        self.bundle = bundle.start()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name).resolve() / "template"
        self.dst = self.src.with_name("project")
        self.dst.mkdir()
        for name, data in [
            (TOOL, b"one"),
            (DOC, BLOCK + b"\n"),
            ("CLAUDE.md", BLOCK),
            (BOARD, b"empty"),
            (WORKFLOW, b"workflow"),
        ]:
            write(self.src, name, data)
        (self.src / TOOL).chmod(0o755)
        self.doc = write(self.dst, DOC, LOCAL)
        self.doc.chmod(0o640)

    def run_adopt(self, **options):
        report = adoption.adopt(self.src, self.dst, **options)
        json.dumps(report)
        self.assertIsInstance(report["conflicts"], list)
        return report

    def apply(self, **options):
        report = self.run_adopt(apply=True, **options)
        self.assertFalse(report["conflicts"], report)
        return report

    def blocked(self, **options):
        before = snapshot(self.dst)
        for apply in (False, True):
            self.assertTrue(self.run_adopt(apply=apply, **options)["conflicts"])
            self.assertEqual(before, snapshot(self.dst))

    def test_preview_scope_modes_backup_and_repeat(self):
        for name in [
            "README.md",
            "LICENSE",
            "create.py",
            "sync_skills.py",
            ".sge/template-files.json",
            ".sge/template-sha256.json",
            ".sge/tests/test_create.py",
            ".sge/tests/test_sync_skills.py",
            ".github/workflows/other.yml",
            "kb/private.md",
            ".sge/tools/__pycache__/x.pyc",
        ]:
            write(self.src, name, b"template")
        write(self.dst, "README.md", b"product")
        before = snapshot(self.dst)
        self.assertFalse(self.run_adopt()["conflicts"])
        self.assertEqual(before, snapshot(self.dst))
        report = self.apply()
        self.assertEqual((self.dst / report["backup"] / "before" / DOC).read_bytes(), LOCAL)
        self.assertTrue(self.doc.read_bytes().startswith(LOCAL))
        self.assertEqual(self.doc.read_bytes().count(BLOCK), 1)
        self.assertEqual((self.dst / "CLAUDE.md").read_bytes(), BLOCK)
        self.assertEqual(S_IMODE(self.doc.stat().st_mode), 0o640)
        self.assertEqual(S_IMODE((self.dst / TOOL).stat().st_mode), 0o755)
        self.assertEqual((self.dst / "README.md").read_bytes(), b"product")
        self.assertEqual((self.dst / WORKFLOW).read_bytes(), b"workflow")
        for name in [
            "LICENSE",
            "create.py",
            "sync_skills.py",
            ".sge/template-files.json",
            ".sge/template-sha256.json",
            ".sge/tests/test_create.py",
            ".sge/tests/test_sync_skills.py",
            ".github/workflows/other.yml",
            "kb/private.md",
            ".sge/tools/__pycache__/x.pyc",
        ]:
            self.assertFalse((self.dst / name).exists())
        installed = snapshot(self.dst)
        self.apply()
        self.apply(upgrade=True)
        self.assertEqual(installed, snapshot(self.dst))

    def test_existing_creator_files_belong_to_product(self):
        paths = (
            "create.py", "sync_skills.py", ".sge/template-files.json", ".sge/template-sha256.json"
        )
        for name in paths:
            write(self.src, name, b"template")
            write(self.dst, name, b"product")
        for options in ({}, {"upgrade": True}, {"rollback": True}):
            report = self.apply(**options)
            for name in paths:
                self.assertNotIn(name, report["changes"])
                self.assertEqual((self.dst / name).read_bytes(), b"product")

    def test_legacy_history_upgrade_and_clean_removal(self):
        lock = ".sge/skills.lock.json"
        self.bundle.return_value = {lock: adoption.File(b"old", 0o644)}
        self.apply()
        write(self.dst, BOARD, b"product history")
        self.doc.write_bytes(self.doc.read_bytes() + b"\nproduct rule")
        skill = ".sge/skills/dashboard-governance/scripts/run.py"
        extra = write(self.dst, ".sge/skills/my-tool/run.py", b"private")
        self.bundle.return_value = {
            lock: adoption.File(b"new", 0o644),
            skill: adoption.File(b"entry", 0o644),
        }
        self.blocked()
        self.apply(upgrade=True)
        self.assertEqual((self.dst / skill).read_bytes(), b"entry")
        self.assertFalse((self.dst / skill).stat().st_mode & 0o111)
        self.apply(rollback=True)
        self.assertEqual((self.dst / lock).read_bytes(), b"old")
        self.assertFalse((self.dst / skill).parents[1].exists())
        self.assertEqual(extra.read_bytes(), b"private")
        self.assertEqual((self.dst / BOARD).read_bytes(), b"product history")
        self.assertTrue(self.doc.read_bytes().endswith(b"product rule"))

    def test_skill_drift_and_unexpected_files_block_the_batch(self):
        entry = ".sge/skills/dashboard-governance/SKILL.md"
        lock = ".sge/skills.lock.json"
        notice = ".sge/THIRD_PARTY_NOTICES.md"
        self.bundle.return_value = dict.fromkeys((entry, lock, notice), adoption.File(b"ok", 0o644))
        self.apply()
        write(self.src, TOOL, b"next")
        for name in (entry, lock, notice):
            write(self.dst, name, b"dirty")
            self.blocked(upgrade=True)
            self.blocked(rollback=True)
            write(self.dst, name, b"ok")
        (self.dst / entry).chmod(0o755)
        self.blocked(upgrade=True)
        self.blocked(rollback=True)
        (self.dst / entry).chmod(0o644)
        nested = write(self.dst, ".sge/skills/dashboard-governance/unknown.py", b"product")
        self.blocked(upgrade=True)
        self.blocked(rollback=True)
        nested.unlink()
        self.apply(upgrade=True)
        write(self.dst, entry, b"changed after upgrade")
        self.blocked(rollback=True)

    def test_unmanaged_skill_must_be_absent_or_complete(self):
        self.bundle.return_value = {adoption.LOCK: adoption.File(b"old", 0o644)}
        self.apply()
        prefix = ".sge/skills/pdi/"
        entry, agent = prefix + "SKILL.md", prefix + "agents/openai.yaml"
        self.bundle.return_value = {
            adoption.LOCK: adoption.File(b"new", 0o644),
            entry: adoption.File(b"skill", 0o644),
            agent: adoption.File(b"agent", 0o644),
        }
        (self.dst / prefix).mkdir(parents=True)
        self.blocked(upgrade=True)
        path = write(self.dst, entry, b"skill")
        self.blocked(upgrade=True)
        write(self.dst, agent, b"local")
        self.blocked(upgrade=True)
        write(self.dst, agent, b"agent")
        path.chmod(0o755)
        self.blocked(upgrade=True)
        path.chmod(0o644)
        extra = write(self.dst, prefix + "retired.txt", b"keep")
        self.blocked(upgrade=True)
        extra.unlink()
        extra.mkdir()
        self.blocked(upgrade=True)
        extra.rmdir()
        extra.symlink_to(path)
        self.blocked(upgrade=True)
        extra.unlink()
        self.assertTrue(self.apply(upgrade=True)["applied"])
        path.write_bytes(b"later edit")
        self.blocked(rollback=True)

    def test_retired_skill_file_round_trip(self):
        root = ".sge/skills/dashboard-governance/"
        old, new = root + "old/a.py", root + "new/b.py"
        self.bundle.return_value = {old: adoption.File(b"old", 0o644)}
        self.apply()
        self.bundle.return_value = {new: adoption.File(b"new", 0o644)}
        self.apply(upgrade=True)
        self.assertFalse((self.dst / old).parent.exists())
        self.assertEqual((self.dst / new).read_bytes(), b"new")
        self.apply(rollback=True)
        self.assertFalse((self.dst / new).parent.exists())
        self.assertEqual((self.dst / old).read_bytes(), b"old")

    def test_version_string_is_not_a_baseline(self):
        write(self.dst, ".sge/project.json", b'{"version":"0.1.0"}')
        before = snapshot(self.dst)
        with self.assertRaises(ValueError):
            self.run_adopt(upgrade=True, apply=True)
        self.assertEqual(snapshot(self.dst), before)

    def test_upgrade_and_rollback_stack(self):
        self.apply()
        installed = self.doc.read_bytes()
        (self.dst / TOOL).chmod(0o700)
        write(self.src, TOOL, b"two")
        write(self.src, DOC, BLOCK.replace(b"check", b"updated"))
        self.doc.write_bytes(installed + b"\nuser-tail")
        self.blocked()
        self.apply(upgrade=True)
        self.assertEqual(
            self.doc.read_bytes(), installed.replace(b"check", b"updated") + b"\nuser-tail"
        )
        self.assertEqual((self.dst / TOOL).read_bytes(), b"two")
        self.assertEqual(S_IMODE((self.dst / TOOL).stat().st_mode), 0o700)
        before = snapshot(self.dst)
        self.run_adopt(rollback=True)
        self.assertEqual(before, snapshot(self.dst))
        self.apply(rollback=True)
        self.assertEqual(self.doc.read_bytes(), installed + b"\nuser-tail")
        self.assertEqual((self.dst / TOOL).read_bytes(), b"one")
        self.apply(rollback=True)
        self.assertEqual(self.doc.read_bytes(), LOCAL + b"\nuser-tail")
        self.assertFalse((self.dst / TOOL).exists())
        self.assertFalse((self.dst / "CLAUDE.md").exists())

    def test_existing_strict_protocol_cannot_be_downgraded(self):
        config = ".sge/project.json"
        write(self.src, config, b'{"protocol":"proportional"}')
        self.apply()
        write(self.dst, config, b'{"protocol":"strict"}')
        write(self.src, TOOL, b"two")
        self.blocked(upgrade=True)

    def test_existing_file_conflict_blocks_entire_batch(self):
        write(self.dst, WORKFLOW, b"existing")
        self.blocked()

    def test_foreign_instructions_are_not_imported(self):
        write(self.src, DOC, b"template intro\n" + BLOCK + b"\nother")
        write(self.dst, "CLAUDE.md", b"local rules")
        self.apply()
        self.assertEqual(self.doc.read_bytes(), LOCAL + b"\n\n" + BLOCK)
        self.assertEqual((self.dst / "CLAUDE.md").read_bytes(), b"local rules\n\n" + BLOCK)
        self.doc.chmod(0o600)
        self.apply(rollback=True)
        self.assertEqual((self.dst / "CLAUDE.md").read_bytes(), b"local rules")
        self.assertEqual(self.doc.read_bytes(), LOCAL)
        self.assertEqual(S_IMODE(self.doc.stat().st_mode), 0o600)

    def test_three_way_divergence_deletion_and_convergence(self):
        self.apply()
        write(self.dst, TOOL, b"local")
        write(self.src, TOOL, b"new")
        write(self.src, ".sge/tests/new.py", b"new test")
        self.blocked(upgrade=True)
        (self.dst / TOOL).unlink()
        self.blocked(upgrade=True)
        write(self.dst, TOOL, b"new")
        self.apply(upgrade=True)
        write(self.src, TOOL, b"next")
        self.apply(upgrade=True)
        self.assertEqual((self.dst / TOOL).read_bytes(), b"next")

    def test_local_only_and_retired_files(self):
        self.apply()
        write(self.dst, TOOL, b"adapted")
        write(self.src, WORKFLOW, b"new workflow")
        report = self.apply(upgrade=True)
        self.assertIn(TOOL, report["preserved"])
        self.assertEqual((self.dst / TOOL).read_bytes(), b"adapted")
        self.assertEqual((self.dst / WORKFLOW).read_bytes(), b"new workflow")
        (self.src / TOOL).unlink()
        self.assertIn(TOOL, self.apply(upgrade=True)["preserved"])
        self.assertEqual((self.dst / TOOL).read_bytes(), b"adapted")
        write(self.src, TOOL, b"returned")
        self.blocked(upgrade=True)

    def test_document_conflicts_and_existing_governance(self):
        for text in [
            b"Use sge-governed-checkpoints",
            b"<!-- BM-SGE:BEGIN -->",
            BLOCK + BLOCK,
            BLOCK.replace(b"check", b"mine"),
        ]:
            self.doc.write_bytes(text)
            self.blocked()
        self.doc.write_bytes(LOCAL)
        self.apply()
        self.doc.write_bytes(self.doc.read_bytes().replace(b"check", b"mine"))
        write(self.src, DOC, BLOCK.replace(b"check", b"new"))
        self.blocked(upgrade=True)
        self.blocked(rollback=True)

    def test_dashboard_is_seed_only(self):
        write(self.dst, BOARD, b"existing")
        other = "Dashboard/Rules.md"
        write(self.src, other, b"initial")
        self.apply()
        self.assertEqual((self.dst / BOARD).read_bytes(), b"existing")
        write(self.dst, other, b"real work")
        write(self.src, other, b"new seed")
        write(self.src, TOOL, b"two")
        self.apply(upgrade=True)
        self.assertEqual((self.dst / other).read_bytes(), b"real work")
        self.assertEqual((self.dst / TOOL).read_bytes(), b"two")
        self.apply(rollback=True)
        self.blocked(rollback=True)

    def test_seed_inventory_and_product_knowledge(self):
        seeds = [
            "Dashboard/Big_Ideas.md",
            "Dashboard/Decisions.md",
            "Dashboard/新页面.md",
            "Dashboard/dashboard_governance_contract.json",
            "Dashboard/README.md",
            "kb/README.md",
            "kb/docs/README.md",
        ]
        for n in seeds:
            write(self.src, n, b"blank")
        write(self.src, "Dashboard/Artifacts/work.md", b"out of scope")
        write(self.dst, "kb/README.md", b"user")
        strategy = "kb/data/strategy/strategy_capability_delivery.json"
        write(self.src, strategy, b"one")
        self.apply()
        self.assertFalse((self.dst / "Dashboard/Artifacts").exists())
        for n in seeds:
            self.assertEqual(
                (self.dst / n).read_bytes(), b"user" if n == "kb/README.md" else b"blank"
            )
            write(self.dst, n, b"records")
            write(self.src, n, b"different template")
        (self.dst / BOARD).unlink()
        write(self.src, strategy, b"two")
        self.apply(upgrade=True)
        self.assertEqual((self.dst / strategy).read_bytes(), b"two")
        for n in seeds:
            self.assertEqual((self.dst / n).read_bytes(), b"records")
        self.assertFalse((self.dst / BOARD).exists())

    def test_git_excludes_backups_from_changes_and_staging(self):
        def git(*args):
            return subprocess.check_output(
                ["git", *args],
                cwd=self.dst,
                env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            )

        git("init", "-q")
        report = self.apply()
        backup = report["backup"] + "/before/" + DOC
        self.assertTrue((self.dst / backup).is_file())
        visible = git("ls-files", "--others", "--exclude-standard", "-z")
        self.assertIn(DOC.encode(), visible)
        self.assertNotIn(b".sge-adoption", visible)
        product = changes.tracked(self.dst, None)
        self.assertIn(DOC, product)
        self.assertFalse(any(n.startswith(".sge-adoption/") for n in product))
        git("add", "-A")
        staged = git("ls-files", "--cached", "-z")
        self.assertIn(DOC.encode(), staged)
        self.assertNotIn(b".sge-adoption", staged)
        initial = git("status", "--porcelain")
        write(self.src, TOOL, b"two")
        self.apply(upgrade=True)
        self.assertNotIn(b".sge-adoption", git("status", "--porcelain"))
        self.apply(rollback=True)
        self.assertEqual(git("status", "--porcelain"), initial)
        self.assertEqual(changes.tracked(self.dst, None), product)
        git("add", "-f", "--", backup)
        with self.assertRaises(ValueError):
            self.run_adopt(apply=True, upgrade=True)
        self.assertEqual((self.dst / TOOL).read_bytes(), b"one")

    def test_rollback_rejects_drift_and_corrupt_backup(self):
        report = self.apply()
        write(self.dst, TOOL, b"user edit")
        self.blocked(rollback=True)
        write(self.dst, TOOL, b"one")
        write(self.dst / report["backup"], "before/" + DOC, b"tampered")
        with self.assertRaises(ValueError):
            self.run_adopt(rollback=True, apply=True)
        self.assertIn(BLOCK, self.doc.read_bytes())

    def test_symlinks_and_invalid_roots(self):
        outside = self.src.with_name("outside")
        outside.mkdir()
        for path, dest in [
            (self.dst / ".sge", outside),
            (self.dst / ".github", outside),
            (self.src / ".sge/bad", outside),
            (self.dst / "CLAUDE.md", outside / "missing"),
        ]:
            path.symlink_to(dest)
            with self.assertRaises(ValueError):
                self.run_adopt(apply=True)
            path.unlink()
            self.assertEqual(list(outside.iterdir()), [])
            self.assertEqual(self.doc.read_bytes(), LOCAL)
        with self.assertRaises(ValueError):
            adoption.adopt(self.src, self.src / ".sge", apply=True)
        with self.assertRaises(ValueError):
            self.run_adopt(upgrade=True, rollback=True)

    def test_symlink_ancestors_and_backup_guard(self):
        alias = self.src.with_name("alias")
        alias.symlink_to(self.dst)
        nested = self.dst / "nested"
        nested.mkdir()
        with self.assertRaises(ValueError):
            adoption.adopt(self.src, alias / "nested", apply=True)
        self.assertEqual(list(nested.iterdir()), [])
        self.apply()
        store = self.dst / ".sge-adoption"
        ignore = store / ".gitignore"
        ignore.write_bytes(b"")
        with self.assertRaises(ValueError):
            self.run_adopt(rollback=True, apply=True)
        ignore.write_bytes(b"*\n")
        (store / "HEAD").unlink()
        (store / "HEAD").symlink_to(self.doc)
        with self.assertRaises(ValueError):
            self.run_adopt(rollback=True, apply=True)
        self.assertIn(BLOCK, self.doc.read_bytes())

    def test_io_failure_restores_prior_files(self):
        replace = os.replace

        def fail_one(src, dst):
            if Path(dst) == self.dst / "CLAUDE.md":
                raise OSError("injected failure")
            return replace(src, dst)

        with patch.object(os, "replace", fail_one), self.assertRaises(ValueError):
            self.apply()
        self.assertEqual(self.doc.read_bytes(), LOCAL)
        self.assertFalse((self.dst / TOOL).exists())
        self.apply()
        self.apply(rollback=True)
        self.assertEqual(self.doc.read_bytes(), LOCAL)


class BundledAdoptionTests(unittest.TestCase):
    def test_real_package_and_offline_product(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp).resolve()
            write(target, "create.py", b"product")
            report = adoption.adopt(root, target, apply=True)
            self.assertTrue(report["applied"], report["reasons"])
            self.assertFalse((target / ".sge/template-files.json").exists())
            self.assertFalse((target / ".sge/template-sha256.json").exists())
            self.assertFalse((target / "sync_skills.py").exists())
            self.assertFalse((target / ".sge/tests/test_sync_skills.py").exists())
            self.assertEqual((target / "create.py").read_bytes(), b"product")
            self.assertTrue((target / ".sge/THIRD_PARTY_NOTICES.md").stat().st_size)
            for name in ("sge-governed-checkpoints", "contract-first-delivery",
                         "dashboard-governance", "doc-system-kb-builder",
                         "pdi", "llm-artifact-evaluator", "review-heuristics"):
                self.assertTrue((target / ".sge/skills" / name / "SKILL.md").is_file())
            result = subprocess.check_output(
                [sys.executable, "-I", "-B", ".sge/sge.py", "route", "--work", "consult"],
                cwd=target, env={"PATH": os.environ["PATH"], "HOME": tmp},
            )
            self.assertFalse(json.loads(result)["register"])
            self.assertTrue(adoption.adopt(root, target, apply=True, rollback=True)["applied"])
            self.assertFalse((target / ".sge/skills").exists())

    def test_upgrade_four_to_seven_and_restore_original_copies(self):
        root = Path(__file__).resolve().parents[2]
        extra = ("pdi", "llm-artifact-evaluator")
        prefixes = tuple(f"{adoption.SKILLS}/{name}/" for name in (*extra, "review-heuristics"))
        full = adoption.bundle(root)
        old = {n: f for n, f in full.items() if not n.startswith(prefixes)}
        lock = json.loads(old[adoption.LOCK].data)
        del lock["skills"]["review-heuristics"]
        for name in extra:
            lock["skills"][name]["optional"] = True
        old[adoption.LOCK] = adoption.File(json.dumps(lock).encode(), 0o644)
        for installed in ((), extra[:1], extra[1:], extra):
            with self.subTest(installed=installed), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp).resolve()
                with patch.object(adoption, "bundle", return_value=old):
                    self.assertTrue(adoption.adopt(root, target, apply=True)["applied"])
                for name in installed:
                    rel = f"{adoption.SKILLS}/{name}"
                    shutil.copytree(root / rel, target / rel)
                    (target / rel / "SKILL.md").chmod(0o600)
                config = target / ".sge/project.json"
                settings = json.loads(config.read_bytes())
                settings["optional_skills"] = list(installed)
                config.write_text(json.dumps(settings), encoding="utf-8")
                original = config.read_bytes()
                write(target, ".sge/skills/user-tool/run.py", b"private")
                before = snapshot(target)
                preview = adoption.adopt(root, target, upgrade=True)
                self.assertFalse(preview["conflicts"], preview)
                self.assertEqual(before, snapshot(target))
                report = adoption.adopt(root, target, upgrade=True, apply=True)
                self.assertTrue(report["applied"], report)
                self.assertEqual(report["changes"], preview["changes"])
                self.assertEqual(config.read_bytes(), original)
                for name in extra:
                    rel = f"{adoption.SKILLS}/{name}/SKILL.md"
                    self.assertEqual((target / rel).read_bytes(), full[rel].data)
                    self.assertEqual(rel in report["changes"], name not in installed)
                result = subprocess.check_output(
                    [sys.executable, "-I", "-B", ".sge/sge.py", "doctor", "--offline",
                     "--extra", "pdi", "--extra", "llm-artifact-evaluator"],
                    cwd=target, env={"PATH": os.environ["PATH"], "HOME": tmp},
                )
                self.assertEqual(len(json.loads(result)["skills"]), 7)
                self.assertFalse(adoption.adopt(root, target, upgrade=True, apply=True)["applied"])
                self.assertTrue(adoption.adopt(root, target, rollback=True, apply=True)["applied"])
                after = snapshot(target)
                self.assertEqual(
                    {n: v for n, v in before.items() if n.startswith(".sge/")},
                    {n: v for n, v in after.items() if n.startswith(".sge/")},
                )

    def test_corrupt_source_does_not_install(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            source, target = Path(tmp) / "template", Path(tmp) / "target"
            target.mkdir()
            shutil.copytree(root / ".sge/skills", source / ".sge/skills")
            for name in ("skills.lock.json", "THIRD_PARTY_NOTICES.md"):
                shutil.copyfile(root / ".sge" / name, source / ".sge" / name)
            write(source, ".sge/skills/dashboard-governance/SKILL.md", b"changed")
            with self.assertRaises(ValueError):
                adoption.adopt(source, target, apply=True)
            self.assertEqual(list(target.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
