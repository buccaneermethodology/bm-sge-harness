"""测试下载后的真实升级入口和独立的离线自检，不访问用户项目或 GitHub。"""

from contextlib import ExitStack, redirect_stdout
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".sge"))
import update
from tools import adoption, releases, skills
from tools.common import encoded


def snapshot(folder):
    return {p.relative_to(folder).as_posix(): (p.stat().st_mode, p.read_bytes() if p.is_file() else None)
            for p in folder.rglob("*")}


class ApplicationUpdate(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.app = self.base / "用户 APP"
        self.old = self.base / "previous"
        self.new = json.loads((ROOT / update.CONFIG).read_bytes())["version"]
        from tools import integrity
        import hashlib
        # 构造完整的旧版模板，先固定两个旧文件的内容与摘要。
        prior = {
            update.CONFIG: encoded(dict(json.loads((ROOT/update.CONFIG).read_bytes()), version="0.2.1")),
            ".sge/tools/board.py": b"# earlier version\n",
        }
        expected = json.loads((ROOT/integrity.HASH).read_bytes())
        expected.update({k:hashlib.sha256(v).hexdigest() for k,v in prior.items()})
        # 旧版还没有一键更新入口。
        names = json.loads((ROOT/integrity.LIST).read_bytes())
        names.remove("Update.command")
        del expected["Update.command"]
        prior[integrity.LIST] = encoded(names)
        expected[integrity.LIST] = hashlib.sha256(prior[integrity.LIST]).hexdigest()
        for name in names:
            dst = self.old/name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT/name, dst)
        for name, data in prior.items():
            (self.old/name).write_bytes(data)
        (self.old/integrity.HASH).write_bytes(encoded(expected))
        shutil.copytree(self.old, self.app)
        self.mine = self.app / "应用数据.txt"
        self.mine.write_bytes(b"mine")
        self.output = io.StringIO()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(releases, "latest", return_value=self.new))
        stack.enter_context(patch.object(releases, "fetch", side_effect=self.fetch))
        stack.enter_context(redirect_stdout(self.output))

    def fetch(self, number, folder):
        if number == self.new:
            return ROOT
        self.assertEqual(number, "0.2.1")
        return shutil.copytree(self.old, folder)

    def test_unpacked_app_preview_apply_recheck_and_rollback(self):
        config = self.app / update.CONFIG
        content = dict(json.loads(config.read_bytes()), product_paths=["**/*.xyz"], custom="保留")
        config.write_bytes(encoded(content))
        doc = self.app / "AGENTS.md"
        doc.write_bytes(b"# Local rules\r\n" + doc.read_bytes())
        (self.app / "kb/private.md").write_text("知识")
        (self.app / "Dashboard/notes.md").write_text("工作记录")
        before = snapshot(self.app)
        update.run(self.app, apply=False)
        self.assertEqual(before, snapshot(self.app))
        update.run(self.app)
        self.assertIn("升级成功", self.output.getvalue())
        self.assertTrue((self.app / "Update.command").stat().st_mode & 0o100)
        self.assertEqual(json.loads(config.read_bytes()), dict(content, version=self.new))
        after = snapshot(self.app)
        for name, state in before.items():
            if not name.startswith(".sge/"):
                self.assertEqual(after[name], state, name)
        self.assertFalse((self.app / ".git").exists())
        releases.fetch.reset_mock()
        update.run(self.app)
        releases.fetch.assert_not_called()
        self.assertEqual(after, snapshot(self.app))
        result = adoption.adopt(ROOT, self.app, rollback=True, apply=True)
        self.assertTrue(result["applied"], result)
        self.assertEqual(config.read_bytes(), before[update.CONFIG][1])
        self.assertFalse((self.app / "Update.command").exists())

    def test_adopted_git_app_keeps_prior_history(self):
        shutil.rmtree(self.app)
        self.app.mkdir()
        self.mine.write_bytes(b"mine")
        subprocess.run(["git", "init", "-q", "--template="], cwd=self.app, check=True)
        record = adoption.adopt(self.old, self.app, apply=True)
        self.assertTrue(record["applied"])
        history = self.app / record["backup"]
        git = snapshot(self.app / ".git")
        previous = snapshot(history)
        update.run(self.app)
        self.assertEqual(snapshot(history), previous)
        self.assertEqual(snapshot(self.app / ".git"), git)
        self.assertEqual(self.mine.read_bytes(), b"mine")
        self.assertTrue((self.app / "Update.command").is_file())
        self.assertTrue(adoption.adopt(ROOT, self.app, rollback=True, apply=True)["applied"])
        self.assertEqual((self.app / adoption.STORE / "HEAD").read_text(), history.name)

    def test_creator_with_newer_pins_rebuilds_trusted_old_package(self):
        # 用相同的官方文件配合不同的旧标签和提交，核对旧工具的原始生成格式。
        lock = self.old / adoption.LOCK
        baseline = json.loads(lock.read_bytes())
        current = json.loads(lock.read_bytes())
        name = "sge-governed-checkpoints"
        pin = current["skills"][name]
        earlier = dict(pin, tag="v1.3.0", commit="0" * 40)
        baseline["skills"][name] = earlier
        lock.write_bytes(encoded(baseline))
        (self.app / adoption.LOCK).write_bytes(encoded(current))
        tool = self.old / ".sge/tools/skills.py"
        tool.write_text(tool.read_text().replace(skills._digest(current), skills._digest(baseline)))
        notice = self.old / adoption.NOTICE
        notice.write_text(notice.read_text().replace("## " + name + " " + pin["tag"],
                                                     "## " + name + " " + earlier["tag"])
                          .replace(pin["commit"], earlier["commit"]))
        update.run(self.app)
        self.assertIn("升级成功", self.output.getvalue())

    def test_invalid_lock_and_transfer_failure_do_not_write(self):
        lock = self.app / adoption.LOCK
        data = json.loads(lock.read_bytes())
        data["skills"]["pdi"]["repo"] = "other/pdi"
        lock.write_bytes(encoded(data))
        before = snapshot(self.app)
        with self.assertRaises(ValueError):
            update.run(self.app)
        self.assertEqual(before, snapshot(self.app))
        releases.fetch.side_effect = ValueError("bad zip")
        with self.assertRaisesRegex(ValueError, "bad zip"):
            update.run(self.app)
        self.assertEqual(before, snapshot(self.app))

    def test_failed_final_check_restores_managed_files(self):
        before = snapshot(self.app)
        with patch.object(update, "_installed", side_effect=ValueError("failed doctor")):
            with self.assertRaises(ValueError):
                update.run(self.app)
        self.assertNotIn("升级成功", self.output.getvalue())
        after = snapshot(self.app)
        for name, state in before.items():
            self.assertEqual(after[name], state, name)
        self.assertFalse((self.app / "Update.command").exists())
        update.run(self.app)
        self.assertIn("升级成功", self.output.getvalue())

    def test_incomplete_update_is_not_current(self):
        (self.app / adoption.STORE / "lock").mkdir(parents=True)
        releases.latest.return_value = "0.2.1"
        before = snapshot(self.app)
        with self.assertRaisesRegex(ValueError, "中断"):
            update.run(self.app)
        self.assertNotIn("已是最新", self.output.getvalue())
        self.assertEqual(snapshot(self.app), before)

    def test_dashboard_contract_is_the_apps_own(self):
        path = self.app / "Dashboard/dashboard_governance_contract.json"
        for content in (None, b"{invalid", b'{"required_columns":{"../secret.md":[]}}'):
            path.unlink(missing_ok=True)
            if content:
                path.write_bytes(content)
            before = snapshot(self.app)
            with self.assertRaises((ValueError, OSError)):
                update.run(self.app)
            self.assertEqual(snapshot(self.app), before)

    def test_explicit_strategy_update_and_original_rollback(self):
        name = "kb/data/strategy/strategy_human_ai_development.json"
        for root in (self.old, self.app):
            (root / name).write_text("old")
        (self.app / name).write_text("custom")
        with self.assertRaisesRegex(ValueError, "停止"):
            update.run(self.app, with_strategies=True)
        self.assertEqual((self.app / name).read_text(), "custom")
        (self.app / name).write_text("old")
        update.run(self.app, with_strategies=True)
        self.assertEqual((self.app / name).read_bytes(), (ROOT / name).read_bytes())
        self.assertTrue(adoption.adopt(ROOT, self.app, rollback=True, apply=True)["applied"])
        self.assertEqual((self.app / name).read_text(), "old")
