"""只在隔离的临时项目中测试 APP 更新，包含预览与实际生效之间的变化。"""

import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import adoption as ad, skills, update_transaction as tx


def write(root, name, data):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def snapshot(root, *, backups=False):
    return {p.relative_to(root).as_posix(): (p.stat().st_mode, p.read_bytes() if p.is_file() else None)
            for p in root.rglob("*") if backups or ad.STORE not in p.parts}


ENTRY = ".sge/sge.py"
SUB = ".sge/skills/pdi"
AGENT = "AGENTS.md"
BLOCK = ad.BEGIN + b"\nold\n" + ad.END
CONFIG = {"version": "0.2.1", "protocol": "proportional", "product_paths": ["*.py"]}


class UpdateTransaction(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.old, self.new, self.app = [Path(temp.name).resolve() / n for n in ("old", "new", "app")]
        for root, version in [(self.old, "0.2.1"), (self.new, "0.3.0")]:
            raw = version.encode()
            write(root, ENTRY, raw)
            write(root, tx.CONFIG, json.dumps(dict(CONFIG, version=version)).encode())
            write(root, ad.LOCK, b'{"skills":{}}')
            for doc in ad.DOCS:
                write(root, doc, BLOCK if root == self.old else BLOCK.replace(b"old", raw))
            for name in ("app.py", ".sge/template-files.json", ".sge/tools/latest.py",
                         "Dashboard/Sessions.md", "kb/docs/README.md", ".github/workflows/sge-check.yml"):
                write(root, name, raw)
        write(self.new, ad.LAUNCHER, b"launch").chmod(0o755)
        write(self.new, ".sge/tools/fresh/module.py", b"new module")
        write(self.new, SUB + "/SKILL.md", b"new skill")
        write(self.old, ".sge/tools/retired.py", b"retired")
        shutil.copytree(self.old, self.app)
        write(self.app, AGENT, b"prefix\r\n" + BLOCK + b"\nsuffix")
        write(self.app, ".sge/skills/local/SKILL.md", b"other skill")
        self.check = Mock(return_value=True)
        self.preview = Mock()

    def update(self, apply=True):
        return tx.upgrade(self.old, self.new, self.app, apply=apply,
                          preview=self.preview, check=self.check)

    def conflict(self, name):
        before = snapshot(self.app, backups=True)
        report = self.update()
        self.assertIn(name, report["conflicts"], report)
        self.assertFalse(report["applied"])
        self.check.assert_not_called()
        self.assertEqual(snapshot(self.app, backups=True), before)

    def test_no_history_local_edits_preserved_and_rollback(self):
        write(self.app, tx.CONFIG, json.dumps(dict(CONFIG, product_paths=["*.my"], custom=True)).encode())
        (self.app / ENTRY).chmod(0o640)
        before = snapshot(self.app)
        preview = self.update(False)
        self.assertFalse(preview["applied"])
        self.assertEqual(snapshot(self.app, backups=True), before)
        report = self.update()
        self.assertTrue(report["applied"], report)
        self.assertEqual(preview["changes"], report["changes"])
        self.assertEqual(self.preview.call_count, 2)
        self.check.assert_called_once()
        self.assertEqual((self.app / report["backup"] / "before" / ENTRY).read_bytes(), b"0.2.1")
        self.assertEqual((self.app / AGENT).read_bytes(), b"prefix\r\n" + BLOCK.replace(b"old", b"0.3.0") + b"\nsuffix")
        self.assertFalse((self.app / ".sge/tools/retired.py").exists())
        self.assertEqual(json.loads((self.app / tx.CONFIG).read_bytes()),
                         dict(CONFIG, version="0.3.0", product_paths=["*.my"], custom=True))
        now = snapshot(self.app)
        for name, item in before.items():
            if name not in report["changes"]:
                self.assertEqual(now[name], item)
        self.assertTrue(ad.adopt(self.new, self.app, rollback=True, apply=True)["applied"])
        self.assertEqual(snapshot(self.app), before)

    def test_forged_or_custom_files_fail_before_backup(self):
        for name, value in [
            (ENTRY, b"custom"),
            (AGENT, b"full SGE\n" + BLOCK),
            (AGENT, BLOCK + BLOCK),
            (AGENT, BLOCK.replace(b"old", b"custom")),
            (tx.CONFIG, json.dumps(dict(CONFIG, protocol="strict")).encode()),
            (tx.CONFIG, json.dumps(dict(CONFIG, optional_skills=["unknown"])).encode()),
            (tx.CONFIG, b'{"protocol":"strict","protocol":"proportional","version":"0.2.1"}'),
            (ad.LAUNCHER, b"local"),
            (".sge/tools/fresh/module.py", b"new module"),
        ]:
            with self.subTest(name=name):
                path = self.app / name
                prior = path.read_bytes() if path.exists() else None
                write(self.app, name, value)
                self.conflict(name)
                if prior is None:
                    path.unlink()
                else:
                    path.write_bytes(prior)
        (self.app / ENTRY).unlink()
        self.conflict(ENTRY)
        (self.app / ENTRY).symlink_to(self.old / ENTRY)
        self.conflict(ENTRY)
        (self.app / ENTRY).unlink()
        (self.app / ENTRY).hardlink_to(self.app / "app.py")
        self.conflict(ENTRY)

    def test_config_changed_both_ways(self):
        write(self.new, tx.CONFIG, json.dumps(dict(CONFIG, version="0.3.0", product_paths=["*.c"])).encode())
        write(self.app, tx.CONFIG, json.dumps(dict(CONFIG, product_paths=["*.app"])).encode())
        self.conflict(tx.CONFIG)

    def test_review_mode_survives_app_update_and_rollback(self):
        for mode in ("service", "manual", "evidence"):
            with self.subTest(mode=mode):
                write(self.app, tx.CONFIG, json.dumps(dict(CONFIG, review_mode=mode)).encode())
                write(self.app, ".agents/skills/local-acceptance/SKILL.md", b"local review")
                before = snapshot(self.app)
                report = self.update()
                self.assertTrue(report["applied"], report)
                self.assertIn(tx.CONFIG, report["preserved"])
                self.assertEqual(json.loads((self.app / tx.CONFIG).read_bytes())["review_mode"], mode)
                self.assertEqual((self.app / ".agents/skills/local-acceptance/SKILL.md").read_bytes(),
                                 b"local review")
                self.assertTrue(ad.adopt(self.new, self.app, rollback=True, apply=True)["applied"])
                self.assertEqual(snapshot(self.app), before)

    def test_invalid_review_mode_aborts_before_backup(self):
        for mode in ("unknown", False, None):
            write(self.app, tx.CONFIG, json.dumps(dict(CONFIG, review_mode=mode)).encode())
            self.conflict(tx.CONFIG)

    def test_previously_unbundled_skill_must_match_trusted_old_pin(self):
        path = write(self.app, SUB + "/SKILL.md", b"old skill")
        lock = json.dumps({"skills": {"pdi": {"tree_sha256": skills.tree_hash(path.parent),
                                               "optional": True}}}).encode()
        write(self.app, ad.LOCK, lock)
        write(self.old, ad.LOCK, lock)
        unwanted = write(self.app, SUB + "/local", b"local")
        self.conflict(SUB)
        unwanted.unlink()
        self.assertTrue(self.update()["applied"])
        self.assertEqual(path.read_bytes(), b"new skill")
        ad.adopt(self.new, self.app, rollback=True, apply=True)
        self.assertEqual(path.read_bytes(), b"old skill")

    def test_new_skill_cannot_take_over_unknown_directory(self):
        write(self.app, SUB + "/SKILL.md", b"new skill")
        self.conflict(SUB)

    def test_extra_skill_file_and_missing_entry(self):
        for root in self.old, self.app:
            write(root, SUB + "/SKILL.md", b"old")
        extra = write(self.app, SUB + "/extra", b"private")
        self.conflict(SUB)
        extra.unlink()
        (self.app / SUB / "SKILL.md").unlink()
        self.conflict(SUB)

    def test_unrelated_history_cannot_claim_app_paths(self):
        store = self.app / ad.STORE
        store.mkdir(mode=0o700)
        write(store, ".gitignore", b"*\n")
        name = ".sge/skills/local/SKILL.md"
        backup = ad._backup(self.app, "", {name: ad._hash(b"other skill")}, {}, set())
        write(store, "HEAD", backup.encode())
        self.conflict(name)

    def test_preview_and_backup_are_distinct_checks(self):
        self.preview.side_effect = lambda _: write(self.app, ENTRY, b"concurrent edit")
        with self.assertRaisesRegex(ValueError, "文件变化"):
            self.update()
        self.assertEqual((self.app / ENTRY).read_bytes(), b"concurrent edit")
        self.assertFalse((self.app / ad.STORE).exists())

    def test_bad_backup_never_writes_app_files(self):
        before = snapshot(self.app)
        backup = ad._backup

        def corrupt(*args):
            revision = backup(*args)
            write(self.app / ad.STORE / revision / "before", ENTRY, b"bad")
            return revision

        with patch.object(ad, "_backup", side_effect=corrupt), self.assertRaisesRegex(ValueError, "备份核验"):
            self.update()
        self.assertEqual(snapshot(self.app), before)
        self.check.assert_not_called()

    def test_change_while_backing_up_stops_before_install(self):
        backup = ad._backup

        def concurrent(*args):
            revision = backup(*args)
            write(self.app, ENTRY, b"new local content")
            return revision

        before = snapshot(self.app)
        with patch.object(ad, "_backup", side_effect=concurrent), self.assertRaisesRegex(ValueError, "文件变化"):
            self.update()
        before[ENTRY] = (before[ENTRY][0], b"new local content")
        self.assertEqual(snapshot(self.app), before)
        self.check.assert_not_called()

    def test_failed_backup_pointer_does_not_report_success(self):
        before = snapshot(self.app)
        original = ad._write

        def ignore_final_pointer(path, file):
            if path == self.app / ad.STORE / "HEAD" and file.data:
                return
            original(path, file)

        with patch.object(ad, "_write", side_effect=ignore_final_pointer), self.assertRaisesRegex(ValueError, "已回滚"):
            self.update()
        self.check.assert_called_once()
        self.assertEqual(snapshot(self.app), before)

    def test_error_after_replace_rolls_back_including_last_file(self):
        before = snapshot(self.app)
        original = ad._write

        def interrupted(path, file):
            original(path, file)
            if path == self.app / ad.LAUNCHER and file:
                raise OSError("injected")

        with patch.object(ad, "_write", side_effect=interrupted), self.assertRaisesRegex(ValueError, "已回滚"):
            self.update()
        self.assertEqual(snapshot(self.app), before)
        self.assertEqual((self.app / ad.STORE / "HEAD").read_bytes(), b"")
        self.check.assert_not_called()

    def test_self_check_failure_restores_files_and_modes(self):
        before = snapshot(self.app)
        self.check.return_value = False
        with self.assertRaisesRegex(ValueError, "已回滚"):
            self.update()
        self.assertEqual(snapshot(self.app), before)
        self.check.return_value = True
        self.assertTrue(self.update()["applied"])

    def test_concurrent_edit_during_verification_survives_rollback(self):
        before = snapshot(self.app)
        self.check.side_effect = lambda: write(self.app, ENTRY, b"local edit")
        with self.assertRaisesRegex(ValueError, "回滚未完整恢复"):
            self.update()
        before[ENTRY] = (before[ENTRY][0], b"local edit")
        self.assertEqual(snapshot(self.app), before)

    def test_edit_to_earlier_restored_file_is_reported(self):
        self.check.return_value = False
        original = ad._write

        def late_edit(path, file):
            original(path, file)
            if path == self.app / tx.CONFIG and file.data == (self.old / tx.CONFIG).read_bytes():
                write(self.app, AGENT, b"late edit")

        with patch.object(ad, "_write", side_effect=late_edit), self.assertRaisesRegex(
                ValueError, "回滚未完整恢复.*AGENTS.md"):
            self.update()
        self.assertEqual((self.app / AGENT).read_bytes(), b"late edit")

    def test_plain_adopt_copies_executable_launcher(self):
        with patch.object(ad, "bundle", return_value={}):
            target = self.app.with_name("adopt")
            target.mkdir()
            self.assertTrue(ad.adopt(self.new, target, apply=True)["applied"])
            self.assertTrue((target / ad.LAUNCHER).stat().st_mode & 0o100)


if __name__ == "__main__":
    unittest.main()
