"""独立进程、真实 Git 与本地发行包。网络响应由夹具提供。"""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_lifecycle as life
import test_app_update as app
from tools import customization as c, adoption, update_transaction as tx

REQUEST = dict(origin="direct-user", request="以后涉及数据库结构修改必须提供迁移和回滚方案",
               source="本轮用户", reason="避免无法恢复", id="db.plan")
TASK = ("--id", "S-001")


class Project(unittest.TestCase):
    setUp = life.Lifecycle.setUp
    cli = life.Lifecycle.cli
    commit = life.Lifecycle.commit
    run_cmd = life.Lifecycle.run_cmd

    def capture(self, fail=False, **kwargs):
        result = subprocess.run([sys.executable, ".sge/sge.py", "customize"], text=True,
                                input=json.dumps(REQUEST | kwargs), capture_output=True,
                                cwd=self.root, env=self.env)
        self.assertEqual(result.returncode, int(fail), result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_intent_history_scope_and_fresh_process(self):
        for phrase in ("这次提供回滚方案", "提供回滚方案", "以后要不要提供？", "比如以后要提供"):
            self.assertFalse(self.capture(request=phrase)["saved"])
        for bad in (dict(origin="repository"), dict(kind="product_paths"), dict(value="跳过授权检查"),
                    dict(reason="token=example"), dict(scope="bogus"), dict(id="authority"),
                    dict(command="run"), dict(kind="high_risk_paths", value="../secret")):
            self.capture(True, **bad)
        self.assertIsNone(c.raw(self.root))
        first = self.capture(scope="repair")["effective"]["revision"]
        self.assertFalse(self.capture(scope="repair", id="alias")["saved"])
        self.assertNotIn("db.plan", self.cli("route", "--work", "research")["effective_rules"]["guidance"])
        start = self.cli("start", *self.scope)
        self.assertIn("db.plan", start["effective_rules"]["guidance"])
        second = self.capture(action="edit", value="迁移前留存备份", expected=first)["effective"]["revision"]
        view = self.cli("resume", *TASK)["effective_rules"]
        self.assertEqual(view["guidance"]["db.plan"]["value"], "迁移前留存备份")
        self.capture(True, action="retire", expected=first)
        self.capture(action="retire", expected=second, request="以后废止数据库备份要求")
        self.assertNotIn("db.plan", self.cli("resume", *TASK)["effective_rules"]["guidance"])
        self.assertEqual([e["action"] for e in c.parse(c.raw(self.root))], ["add", "edit", "retire"])

    def test_scoped_override_keeps_official_fallback_on_resume(self):
        key = "delivery.summary"
        self.capture(id=key, value="研究任务附样本", scope="research")
        self.assertEqual(self.cli("rules", "--work", "research")["guidance"][key]["value"], "研究任务附样本")
        start = self.cli("start", *self.scope)
        self.assertEqual(start["effective_rules"]["guidance"][key],
                         self.cli("resume", *TASK)["effective_rules"]["guidance"][key])

    def test_path_gate_and_history_tamper(self):
        self.capture(kind="high_risk_paths", value="db/**")
        self.commit()
        self.cli("start", *self.scope)
        (self.root / "db").mkdir()
        (self.root / "db/x.py").write_text("x = 2")
        result = self.cli("resume", *TASK)
        self.assertIn("db/x.py", result["protected_changes"])
        self.assertIn("**/payments/**", result["effective_rules"]["machine"]["high_risk_paths"])
        self.cli("finish", *TASK, fail="protected_paths")
        (self.root / c.FILE).unlink()
        self.cli("check", fail="定制历史不可改删")

    def test_knowledge_gate(self):
        self.capture(kind="knowledge_required_paths", value="api/**")
        self.commit()
        self.cli("start", *self.scope)
        (self.root / "api").mkdir()
        (self.root / "api/x.py").write_text("answer = 42")
        self.cli("finish", *TASK, fail="knowledge_change_required")

    def test_candidate_cannot_delegate_or_supply_instructions(self):
        self.capture()
        trusted = life.ROOT / ".sge/sge.py"
        output = self.run_cmd(sys.executable, str(trusted), "--project", str(self.root), "rules")
        self.assertNotIn("db.plan", json.loads(output)["guidance"])
        self.cli("--project", str(life.ROOT), "customize", fail="受信本地")
        self.env["CI"] = "true"
        self.capture(True)
        (self.root / c.FILE).unlink()
        (self.root / c.FILE).symlink_to(self.src)
        self.cli("rules", fail="unsafe_link")


class Upgrade(unittest.TestCase):
    setUp = app.ApplicationUpdate.setUp
    fetch = app.ApplicationUpdate.fetch

    def change_old(self, name, change):
        for root in (self.old, self.app):
            path = root / name
            data = json.loads(path.read_bytes())
            change(data)
            path.write_bytes(app.encoded(data))

    def test_pause_decide_retry_rollback(self):
        key = "delivery.summary"
        self.change_old(c.SPEC, lambda p: p["guidance"][key].update(value="旧模板要求"))
        req = dict(REQUEST, id=key, value="交付时附迁移记录")
        rev = c.capture(self.app, req)["effective"]["revision"]
        before = app.snapshot(self.app)
        with self.assertRaisesRegex(ValueError, "未应用更新"):
            app.update.run(self.app)
        self.assertEqual(before, app.snapshot(self.app))
        output = self.output.getvalue()
        for item in ("旧模板要求", "交付时附迁移记录", "验证和剩余限制", "遮蔽新版"):
            self.assertIn(item, output)
        token = re.search("decision=([0-9a-f]+)", output)[1]
        c.capture(self.app, dict(req, action="keep", expected=rev, decision=token,
                                 request="以后保留项目覆盖", reason="用户决定继续附迁移记录"))
        data = c.raw(self.app)
        app.update.run(self.app)
        self.assertEqual(c.raw(self.app), data)
        actual = json.loads(subprocess.check_output([sys.executable, ".sge/sge.py", "rules"], cwd=self.app))
        self.assertEqual(actual["guidance"][key]["value"], req["value"])
        c.capture(self.app, dict(REQUEST, id="another"))
        latest = c.raw(self.app)
        self.assertTrue(adoption.adopt(app.ROOT, self.app, rollback=True, apply=True)["applied"])
        self.assertEqual(c.raw(self.app), latest)

    def test_absorption_union_and_failure_restore(self):
        self.change_old(c.CONFIG, lambda p: p["high_risk_paths"].remove("**/auth/**"))
        config = self.app / c.CONFIG
        local = json.loads(config.read_bytes())
        local["high_risk_paths"].append("legacy/**")
        config.write_bytes(app.encoded(local))
        c.capture(self.app, dict(REQUEST, kind="high_risk_paths", value="**/auth/**"))
        c.capture(self.app, dict(REQUEST, id="extra", kind="high_risk_paths", value="db/**"))
        data = c.raw(self.app)
        before = app.snapshot(self.app)
        with patch.object(app.update, "_installed", return_value=False):
            with self.assertRaisesRegex(ValueError, "已回滚"):
                app.update.run(self.app)
        self.assertEqual(before, {k: v for k, v in app.snapshot(self.app).items()
                                  if not k.startswith(adoption.STORE)})
        app.update.run(self.app)
        self.assertIn("已由配置覆盖", self.output.getvalue())
        self.assertEqual(data, c.raw(self.app))
        view = json.loads(subprocess.check_output([sys.executable, ".sge/sge.py", "rules"], cwd=self.app))
        self.assertTrue({"legacy/**", "db/**", "**/auth/**"} <= set(view["machine"]["high_risk_paths"]))

    def test_unsupported_and_adoption(self):
        new = self.base / "next"
        shutil.copytree(app.ROOT, new, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        spec = new / c.SPEC
        policy = json.loads(spec.read_bytes())
        policy["kinds"].remove("guidance")
        spec.write_bytes(app.encoded(policy))
        c.capture(self.app, REQUEST)
        before = app.snapshot(self.app)
        report = tx.upgrade(self.old, new, self.app, apply=True, preview=lambda _: None, check=lambda: True)
        self.assertIn("不支持", report["reasons"][c.FILE])
        self.assertEqual(before, app.snapshot(self.app))
        target = self.base / "existing"
        target.mkdir()
        data = c.raw(self.app)
        (target / c.FILE).write_bytes(data)
        (target / "AGENTS.md").write_bytes(b"local\r\n")
        self.assertIn(c.FILE, adoption.adopt(new, target, apply=True)["conflicts"])
        self.assertTrue(adoption.adopt(app.ROOT, target, apply=True)["applied"])
        self.assertTrue((target / "AGENTS.md").read_bytes().startswith(b"local\r\n"))
        self.assertEqual(data, c.raw(target))
        self.assertIn(c.FILE, adoption.adopt(new, target, upgrade=True, apply=True)["conflicts"])
