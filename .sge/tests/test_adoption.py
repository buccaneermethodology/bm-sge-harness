"""在隔离的模板和产品目录验证接入，不接触真实项目。"""

import json
import os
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
            ".github/workflows/other.yml",
            "kb/private.md",
            ".sge/tools/__pycache__/x.pyc",
        ]:
            self.assertFalse((self.dst / name).exists())
        installed = snapshot(self.dst)
        self.apply()
        self.apply(upgrade=True)
        self.assertEqual(installed, snapshot(self.dst))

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


if __name__ == "__main__":
    unittest.main()
