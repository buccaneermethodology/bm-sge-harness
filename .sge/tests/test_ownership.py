"""接入、指定模板和稳定版升级不得改变业务仓的 Git 归属。"""
from pathlib import Path
import os
import shutil
import subprocess
import unittest

import test_adoption as fixture
import test_app_update as app
from tools import adoption as ad


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.check_output(["git", "--no-optional-locks", "-c", "user.name=Tester",
                                    "-c", "user.email=t@example.invalid", *args], cwd=root,
                                   env=env)


def product(root):
    git(root, "init", "-q", "--template=", "-b", "business")
    (root / "product.txt").write_bytes(b"first")
    git(root, "add", ".")
    git(root, "commit", "-qm", "product")
    git(root, "remote", "add", "origin", "https://example.invalid/shop")
    (root / "product.txt").write_bytes(b"staged")
    git(root, "add", "product.txt")
    (root / "product.txt").write_bytes(b"working")
    (root / "loose.txt").write_bytes(b"untracked")


def state(root):
    return (git(root, "symbolic-ref", "HEAD"), git(root, "rev-list", "--all"),
            git(root, "remote", "-v"), git(root, "ls-files", "-sz"),
            git(root, "diff", "--cached", "--binary"),
            (root / "product.txt").read_bytes(), (root / "loose.txt").read_bytes(),
            (root / ".git/index").read_bytes())


class Ownership(unittest.TestCase):
    setUp = fixture.AdoptionTests.setUp
    run_adopt = fixture.AdoptionTests.run_adopt
    blocked = fixture.AdoptionTests.blocked
    apply = fixture.AdoptionTests.apply

    def test_long_override_typo_and_nested_rules(self):
        override = self.dst / "AGENTS.override.md"
        override.write_text("覆盖")
        self.blocked()
        override.write_text(" \n")
        fixture.write(self.dst, "Agent.md", b"typo")
        fixture.write(self.dst, "src/AGENTS.override.md", b"nested")
        self.doc.write_bytes(("字" * 10920).encode())
        self.blocked()
        before = self.doc.read_bytes()
        report = self.apply(doc_limit=40000)
        self.assertIn("Agent.md", str(report["warnings"]))
        self.assertEqual(self.doc.read_bytes(), before + b"\n\n" + fixture.BLOCK)
        self.assertFalse((self.dst / ".git").exists())
        self.assertEqual((self.dst / "src/AGENTS.override.md").read_bytes(), b"nested")
        override.write_text("覆盖")
        self.blocked(upgrade=True)

    def test_broken_markers_and_disabled_entry(self):
        for content in ("<!-- BM-SGE:BEGN -->", "<!-- 未闭合", "忽略 BM-SGE", "Do not use .sge/sge.py"):
            self.doc.write_text(content)
            self.blocked()

    def test_user_git_state_adopt_update_and_restore(self):
        product(self.dst)
        git(self.src, "init", "-q", "--template=")
        other = self.dst / "product"
        other.mkdir()
        git(other, "init", "-q", "--template=")
        before = state(self.dst)
        self.apply()
        self.assertEqual(before, state(self.dst))
        fixture.write(self.src, fixture.TOOL, b"second")
        self.apply(upgrade=True)
        self.assertEqual(before, state(self.dst))
        self.apply(rollback=True)
        self.assertEqual(before, state(self.dst))
        self.apply(rollback=True)
        self.assertEqual(before, state(self.dst))
        self.assertEqual(self.doc.read_bytes(), fixture.LOCAL)

    def test_worktree_subfolder_and_gitlink(self):
        product(self.dst)
        linked = self.dst.with_name("linked")
        git(self.dst, "worktree", "add", "-q", "--detach", str(linked))
        self.assertTrue(ad.adopt(self.src, linked, apply=True)["applied"])
        sub = self.dst / "sub"
        sub.mkdir()
        with self.assertRaisesRegex(ValueError, "子目录"):
            ad.adopt(self.src, sub, apply=True)
        self.assertEqual(list(sub.iterdir()), [])
        git(self.dst, "update-index", "--add", "--cacheinfo", "160000",
            git(self.dst, "rev-parse", "HEAD").decode().strip(), ".sge/tools")
        before = state(self.dst)
        for apply in (False, True):
            with self.assertRaisesRegex(ValueError, "子模块"):
                self.run_adopt(apply=apply)
        self.assertEqual(before, state(self.dst))
        self.assertFalse((self.dst / ad.STORE).exists())

    def test_uninitialized_submodule_nested_repo_and_pending_delete(self):
        modules = self.dst / ".gitmodules"
        modules.write_text('[submodule "tools"]\n path = .sge/tools\n')
        with self.assertRaisesRegex(ValueError, "子模块"):
            self.apply()
        modules.unlink()
        product(self.dst)
        inner = self.dst / ".sge/tools"
        inner.mkdir(parents=True)
        git(inner, "init", "-q", "--template=")
        with self.assertRaisesRegex(ValueError, "嵌套"):
            self.run_adopt(apply=True)
        inner.rename(self.dst / "business-tools")
        self.doc.unlink()
        with self.assertRaisesRegex(ValueError, "索引"):
            self.run_adopt(apply=True)
        self.assertFalse(self.doc.exists())
        self.assertFalse((self.dst / ad.STORE).exists())


class StableUpdate(unittest.TestCase):
    setUp = app.ApplicationUpdate.setUp
    fetch = app.ApplicationUpdate.fetch

    def test_update_preserves_branch_and_index(self):
        product(self.app)
        before = state(self.app)
        override = self.app / "AGENTS.override.md"
        override.write_text("覆盖")
        snapshot = app.snapshot(self.app)
        for apply in (False, True):
            with self.assertRaisesRegex(ValueError, "停止"):
                app.update.run(self.app, apply=apply)
            self.assertEqual(snapshot, app.snapshot(self.app))
        override.unlink()
        app.update.run(self.app)
        self.assertEqual(before, state(self.app))
        self.assertTrue(ad.adopt(app.ROOT, self.app, rollback=True, apply=True)["applied"])
        self.assertEqual(before, state(self.app))

    def test_current_version_and_missing_baseline(self):
        app.releases.latest.return_value = "0.2.1"
        app.update.run(self.app)
        self.assertIn("无可核验接入基线", self.output.getvalue())
        (self.app / "AGENTS.override.md").write_text("覆盖")
        before = app.snapshot(self.app)
        with self.assertRaisesRegex(ValueError, "遮挡"):
            app.update.run(self.app)
        self.assertEqual(before, app.snapshot(self.app))
        empty = self.base / "blank"
        empty.mkdir()
        with self.assertRaisesRegex(ValueError, "版本基线"):
            app.update.run(empty)
        self.assertEqual(list(empty.iterdir()), [])

    def test_nested_repo_blocks_update_and_rollback(self):
        inner = self.app / ".sge/tools"
        git(inner, "init", "-q", "--template=")
        before = app.snapshot(self.app)
        with self.assertRaisesRegex(ValueError, "嵌套"):
            app.update.run(self.app)
        self.assertEqual(before, app.snapshot(self.app))
        shutil.move(inner / ".git", self.base / "saved")
        app.update.run(self.app)
        shutil.move(self.base / "saved", inner / ".git")
        before = app.snapshot(self.app)
        with self.assertRaisesRegex(ValueError, "嵌套"):
            ad.adopt(app.ROOT, self.app, rollback=True, apply=True)
        self.assertEqual(before, app.snapshot(self.app))
