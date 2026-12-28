"""历史只读回归。仅替换 OpenSSH 进程返回值，固定标记没有签名效力。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import test_lifecycle as fixture

TASK = ("--id", "S-001")


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class History(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    cli = fixture.Lifecycle.cli
    commit = fixture.Lifecycle.commit
    capture = fixture.Lifecycle.capture

    def run_cmd(self, *args):
        # 历史夹具只需要本地 Git 初始化与提交，不接受外部签署工具。
        self.assertEqual(args[0], "git")
        return fixture.Lifecycle.run_cmd(self, *args)

    def remember(self, path, principal):
        # 旧任务的 Git 起点每次不同。冻结输入字节，后续不得从待验文件重建预期。
        sig = path.with_suffix(".json.sig")
        marker = b"fixture only: " + path.name.encode()
        sig.write_bytes(marker)
        self.expected[sig] = (path.read_bytes(), marker, principal)

    def replay(self, argv, *, input, capture_output, timeout):
        # 只接受完整的只读调用。名单、角色、原文或标记有一项不符就拒绝。
        sig = Path(argv[-1])
        data, marker, principal = self.expected[sig]
        role = "SGE_BUILDERS" if principal == "developer" else "SGE_REVIEWERS"
        roster = self.folder / role
        self.assertEqual(argv, ["ssh-keygen", "-Y", "verify", "-f", str(roster),
                                "-I", principal, "-n", "bm-sge", "-s", str(sig)])
        ok = (input == data and sig.read_bytes() == marker
              and roster.read_text() == principal)
        fingerprint = b"SHA256:Builder" if self.alias or role == "SGE_BUILDERS" else b"SHA256:Peer"
        self.calls.append(sig.name)
        return subprocess.CompletedProcess(argv, 0 if ok else 1, fingerprint if ok else b"", b"")

    def history(self, *args, fail=None):
        with patch.object(sys, "path", [str(fixture.ROOT / ".sge"), *sys.path]):
            import sge
            from tools import signing
        parsed = sge.parser().parse_args(["--project", str(self.root), "verify-history", *TASK, *args])
        self.calls = []
        with patch.dict(os.environ, self.env, clear=True), \
                patch.object(signing, "subprocess", SimpleNamespace(run=self.replay)):
            if fail:
                with self.assertRaisesRegex(ValueError, fail):
                    sge.main(parsed)
                return
            result = sge.main(parsed)
        self.assertIn("start.json.sig", self.calls)
        self.assertFalse(result["may_publish"])
        return result

    def archive(self, service=False, done=True, alias=False):
        config = self.root / ".sge/project.json"
        config.write_bytes(encoded(dict(json.loads(config.read_bytes()),
                                        review_mode="service" if service else "manual")))
        self.commit()
        self.cli("start", *self.scope)
        batch = self.ev.parent
        start = batch / "start.json"
        rec = json.loads(start.read_bytes())
        del rec["plan"]
        # 旧版单入口没有分离的登记文件和执行页。
        rec.pop("registration")
        rec.pop("deliverable")
        (batch / "registration.json").unlink()
        (batch / "Progress.md").unlink()
        rec["pre"] = False
        rec["rules"] = "0" * 64
        if service:
            rec["signing"] = "ssh-agent-v1"
        start.write_bytes(encoded(rec))
        table = self.root / "Dashboard/Sessions.md"
        rows = table.read_text().splitlines()
        cells = rows[-1].split("|")
        cells[5] = cells[5].replace("Progress.md","README.md")
        cells[4] = " done " if done else " doing "
        cells[-2] = " 原任务 "
        rows[-1] = "|".join(cells)
        table.write_text("\n".join(rows) + "\n")
        (batch / "README.md").write_text("原任务说明")
        self.ev.write_text("output rows: 1,2")
        self.expected = {}
        self.alias = alias
        for who, env in (("developer", "SGE_BUILDERS"), ("peer", "SGE_REVIEWERS")):
            roster = self.folder / env
            roster.write_text(who)
            self.env[env] = str(roster)
        self.remember(start, "developer")
        if done:
            final = dict(version=1, task="S-001", start=sha(start.read_bytes()), phase="final",
                         reviewer="peer", reason="checked actual rows", verdict="accepted", candidate={},
                         evidence={p.name: sha(p.read_bytes()) for p in batch.iterdir() if p != start},
                         primary="test.log", kb="unchanged",
                         execution=dict(entry="run", input="two", expected="two", observed="two"))
            if service:
                raw = encoded(dict(final, verdict="pending", previous={}, request_id="a"*32))
                (batch / "final.request.json").write_bytes(raw)
                final.update(request_id="a"*32, previous={}, request_sha256=sha(raw))
            (batch / "final.json").write_bytes(encoded(final))
            self.remember(batch / "final.json", "peer")
        self.commit()
        return batch

    def test_history_only(self):
        batch = self.archive()
        before = {p.name: p.read_bytes() for p in batch.iterdir()}
        self.assertEqual(self.history()["status"], "historical_signature_verified")
        self.assertIn("final.json.sig", self.calls)
        self.assertEqual(before, {p.name: p.read_bytes() for p in batch.iterdir()})
        self.ev.write_text("new content")
        self.history(fail="evidence_drift")
        self.cli("check", fail="legacy_history_changed")

    def test_service_history_cannot_be_replaced(self):
        batch = self.archive(service=True)
        self.history()
        path = batch / "final.request.json"
        path.write_bytes(path.read_bytes() + b" ")
        self.history(fail="review_request_changed")

    def test_signed_negative_feedback_is_read_only(self):
        batch = self.archive(service=True)
        command = ("--phase", "feedback")
        self.history(*command, fail="missing_historical_feedback")
        folder = batch / "feedback"
        folder.mkdir()
        raw = (batch / "final.request.json").read_bytes()
        path = folder / ("final-" + sha(raw) + ".json")
        path.write_bytes(encoded(dict(request=json.loads(raw), decision="insufficient",
                                      reason="missing empty case")))
        self.remember(path, "peer")
        result = self.history(*command)
        self.assertEqual(result["feedback"]["final"], {sha(raw): sha(path.read_bytes())})
        self.assertIn(path.name + ".sig", self.calls)
        self.assertFalse(result["may_publish"])
        path.write_bytes(path.read_bytes() + b" ")
        self.history(*command, fail="untrusted_review_signature")

    def test_same_key_is_not_an_independent_historical_signature(self):
        self.archive(alias=True)
        self.history(fail="self_review_key_alias")

    def test_missing_rosters_do_not_block_work(self):
        self.archive(service=True)
        self.env.pop("SGE_BUILDERS")
        self.env.pop("SGE_REVIEWERS")
        self.env["SGE_SIGNING_CONFIG"] = "/missing"
        self.cli("verify-history", *TASK, fail="untrusted_reviewers")
        self.cli("check")
        self.assertFalse(self.cli("doctor", "--offline")["signatures_required"])
        self.assertTrue(self.cli("resume", *TASK)["legacy"])
        self.cli("start", *self.scope)
        self.ev = self.ev.parent.parent / "Goal-S-002/test.log"
        self.ev.write_text("new run")
        self.src.write_text("new code")
        self.capture(sid="S-002")
        self.cli("finish", "--id", "S-002")
        self.commit()
        self.cli("check", "--ci", "--base", "HEAD~1")

    def test_existing_open_service_task_continues_without_keys(self):
        batch = self.archive(service=True, done=False)
        before = {p.name: p.read_bytes() for p in batch.iterdir()}
        roster = self.env.pop("SGE_BUILDERS")
        self.env.pop("SGE_REVIEWERS")
        self.cli("resume", *TASK)
        self.cli("continue", *TASK)
        self.src.write_text("real change")
        self.ev = batch / "continuation/test.log"
        self.ev.write_text("new run")
        self.capture()
        self.cli("finish", *TASK)
        self.cli("check")
        self.assertEqual({p.name: p.read_bytes() for p in batch.iterdir() if p.is_file()}, before)
        self.env["SGE_BUILDERS"] = roster
        self.history("--phase", "start")
        self.history(fail="pending_final_review")

    def test_untrusted_roster_and_wrong_input(self):
        batch = self.archive()
        roster = Path(self.env["SGE_REVIEWERS"])
        roster.write_text("unexpected")
        self.history(fail="untrusted_review_signature")
        self.env["SGE_REVIEWERS"] = str(batch / "README.md")
        self.history(fail="untrusted_reviewers")
        self.env["SGE_REVIEWERS"] = str(roster)
        roster.write_text("peer")
        path = batch / "start.json"
        path.write_bytes(path.read_bytes() + b" ")
        self.history("--phase", "start", fail="untrusted_review_signature")

    def test_missing_or_damaged_material(self):
        batch = self.archive()
        sig = batch / "final.json.sig"
        sig.write_bytes(b"damaged")
        self.history(fail="untrusted_review_signature")
        sig.unlink()
        self.history(fail="pending_signature")
        (batch / "start.json.sig").unlink()
        self.cli("verify-history", *TASK, "--phase", "start", fail="pending_signature")

    def test_removed_commands(self):
        for name in ("prepare", "admit", "feedback", "review-card"):
            p = subprocess.run([sys.executable, ".sge/sge.py", name, "--help"],
                               cwd=self.root, capture_output=True)
            self.assertEqual(p.returncode, 2)

    def test_separately_committed_upgrade_does_not_absorb_product_diff(self):
        self.archive(done=False)
        config = self.root / ".sge/project.json"
        config.write_bytes(encoded(dict(json.loads(config.read_bytes()), version="0.5.1")))
        (self.root / "AGENTS.md").write_text("updated tooling")
        self.src.write_text("original product fix")
        self.commit()
        self.cli("continue", *TASK)
        self.assertEqual(self.cli("resume", *TASK)["changed"], ["app.py"])
        self.ev = self.ev.parent / "continuation/test.log"
        self.ev.write_text("original fix still present")
        self.capture()
        result = self.cli("finish", *TASK)
        self.assertEqual(list(result["candidate"]), ["app.py"])
        self.cli("check")
