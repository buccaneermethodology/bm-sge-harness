"""只在合成项目中验证两个临时 OpenSSH 代理。无个人身份、远端或发布权限。"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
TASK = ("--id", "S-001")
START = ("start", "--work", "repair", "--builder", "developer", "--goal", "导出两行",
         "--accept", "两行完整且顺序正确，空输入输出为空")


@unittest.skipUnless(os.name == "posix", "受控代理使用 Unix 套接字")
class Services(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path("/tmp").resolve())
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.tool, self.app = self.base / "tool", self.base / "app"
        for name in (".sge", "Dashboard", "kb"):
            shutil.copytree(ROOT / name, self.tool / name)
        self.config = self.tool / ".sge/project.json"
        self.config.write_text(json.dumps(dict(json.loads(self.config.read_bytes()),
                                               review_mode="service")))
        shutil.copytree(self.tool, self.app)
        self.batch = self.app / "Dashboard/Artifacts/Goal-S-001"
        self.ev, self.src = self.batch / "run.log", self.app / "export.py"
        self.env = dict(PATH=os.environ["PATH"], HOME=str(self.base), LC_ALL="C",
                        SGE_BUILDERS=str(self.base / "builders"),
                        SGE_REVIEWERS=str(self.base / "reviewers"))
        self.git("init", "-q", "--template=")
        self.commit()
        for role, who in (("builder", "developer"), ("reviewer", "independent")):
            self.agent(role, who)

    def agent(self, role, who):
        key = self.base / role
        socket = self.base / (role + ".sock")
        env = dict(self.env, SSH_AUTH_SOCK=str(socket))
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", key],
                       env=env, check=True)
        (self.base / (role + "s")).write_text(
            who + ' namespaces="bm-sge" ' + key.with_suffix(".pub").read_text())
        agent = subprocess.Popen(["ssh-agent", "-D", "-a", socket], env=env,
                                 stdout=subprocess.DEVNULL)
        self.addCleanup(agent.wait, 5)
        self.addCleanup(agent.terminate)
        for _ in range(100):
            if socket.is_socket() or agent.poll() is not None:
                break
            time.sleep(.02)
        subprocess.run(["ssh-add", "-q", key], env=env, check=True)
        key.unlink()
        config = key.with_suffix(".json")
        config.write_text(json.dumps(dict(role=role, principal=who, project=str(self.app),
                                          agent_socket=str(socket))))
        config.chmod(0o600)

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.app, env=self.env)

    def commit(self):
        self.git("add", ".")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "fixture")

    def cli(self, *args, role="builder", fail=None, ci=False, tool=None, project=None):
        env = self.env.copy()
        if role:
            env["SGE_SIGNING_CONFIG"] = str(self.base / (role + ".json"))
        if ci:
            env["CI"] = "true"
        result = subprocess.run(
            [sys.executable, "-I", "-B", (tool or self.tool) / ".sge/sge.py",
             "--project", project or self.app, *args], env=env, cwd=self.base,
            text=True, capture_output=True, timeout=40,
        )
        self.assertEqual(result.returncode, int(bool(fail)), (args, result.stdout, result.stderr))
        if fail:
            self.assertIn(fail, result.stdout)
        return json.loads(result.stdout)

    def prepare(self, phase="final", who="independent", **kwargs):
        facts = ("--entry", "run export", "--input", "1,2", "--expected", "1,2",
                 "--observed", "1,2", "--evidence", "run.log", "--kb", "unchanged")
        return self.cli("prepare", *TASK, "--phase", phase, "--reviewer", who,
                        *(facts if phase == "final" else ()), **kwargs).get("sha256")

    def feedback(self, sha, phase="final", decision="accept", reason="两行顺序及空输入均已核对",
                 role="reviewer", **kwargs):
        return self.cli("feedback", *TASK, "--phase", phase, "--decision", decision,
                        "--reason", reason, "--expected-sha256", sha, role=role, **kwargs)

    def implement(self):
        self.src.write_text("def export(rows): return list(rows)\n")
        self.ev.write_text("1,2 -> 1,2")

    def test_ordinary_review_changes_recheck_and_ci(self):
        self.assertEqual(self.cli("doctor", "--offline")["signing"]["role"], "builder")
        self.assertEqual(self.cli(*START)["review_mode"], "service")
        self.assertTrue((self.batch / "start.json.sig").is_file())
        self.implement()
        first = self.prepare()
        self.cli("finish", *TASK, fail="pending_final_review")
        self.feedback(first, decision="changes_requested", reason="请补空输入测试")
        self.assertFalse((self.batch / "final.json.sig").exists())
        self.feedback(first, fail="feedback_already_recorded")
        self.cli("finish", *TASK, fail="pending_final_review")
        self.ev.write_text("1,2 -> 1,2\n[] -> []")
        second = self.prepare()
        self.feedback(first, fail="review_request_changed")
        self.assertFalse(self.feedback(second)["may_publish"])
        self.assertEqual(self.cli("resume", *TASK, role=None)["state"], "doing")
        self.feedback(second, fail="signed_record_exists")
        self.cli("finish", *TASK, role="reviewer", fail="service_role_mismatch")
        self.cli("finish", *TASK, role=None, fail="signing_service_required")
        self.assertEqual(self.cli("finish", *TASK)["status"], "done")
        self.assertEqual(self.cli("check", role=None)["status"], "verified")
        for file in self.batch.rglob("*.json"):
            self.assertNotIn(str(self.base), file.read_text())
        self.commit()
        self.cli("check", "--ci", "--base", "HEAD~1", ci=True, role=None)
        self.src.write_text("changed")
        self.cli("check", "--ci", "--base", "HEAD~1", ci=True, role=None, fail="candidate_drift")
        self.implement()
        self.ev.write_text("no longer identical")
        self.cli("check", "--ci", "--base", "HEAD~1", ci=True, role=None, fail="evidence_drift")

    def test_pre_review_authority_and_final(self):
        self.cli(*START, "--external")
        grant = self.batch / "authorization.json"
        grant.write_text(json.dumps(dict(owner="owner", action="test", target="sample",
                                         scope="fixture", validity="once", source="test")))
        first = self.prepare("pre")
        self.feedback(first, "pre", "insufficient", reason="请具体说明目标")
        self.cli("admit", *TASK, fail="pending_pre_review")
        grant.write_text(grant.read_text().replace("sample", "sample-v1"))
        second = self.prepare("pre")
        self.feedback(first, "pre", fail="review_request_changed")
        before = grant.read_bytes()
        grant.write_bytes(before + b"\n")
        self.feedback(second, "pre", fail="review_binding_mismatch")
        grant.write_bytes(before)
        self.feedback(second, "pre", reason="已按原出处核对本次范围和反例")
        self.assertFalse((self.batch / "admitted.json").exists())
        self.assertFalse(self.cli("admit", *TASK)["may_publish"])
        self.implement()
        self.feedback(self.prepare())
        grant.write_bytes(before + b"\n")
        self.cli("finish", *TASK, fail="review_binding_mismatch")
        grant.write_bytes(before)
        self.assertFalse(self.cli("finish", *TASK)["may_publish"])
        self.cli("check", role=None)

    def test_two_clean_checkouts_exchange_only_data(self):
        peer = self.base / "peer"
        self.git("clone", "-q", "--no-hardlinks", "--template=", self.app, peer)
        config = self.base / "reviewer.json"
        config.write_text(json.dumps(dict(json.loads(config.read_bytes()), project=str(peer))))
        self.cli(*START)
        self.implement()
        request = self.prepare()
        self.feedback(request, fail="service_project_mismatch")
        peer_batch = peer / self.batch.relative_to(self.app)
        shutil.copytree(self.batch, peer_batch)
        shutil.copyfile(self.app / "Dashboard/Sessions.md", peer / "Dashboard/Sessions.md")
        self.feedback(request, project=peer, fail="candidate_drift")
        shutil.copyfile(self.src, peer / self.src.name)
        self.feedback(request, project=peer)
        self.cli("finish", *TASK, fail="pending_final_review")
        for name in ("final.json", "final.json.sig"):
            shutil.copyfile(peer_batch / name, self.batch / name)
        self.cli("finish", *TASK)
        self.cli("check", role=None)
        self.assertEqual(self.cli("resume", *TASK, project=peer, role=None)["state"], "doing")

    def test_service_record_cannot_be_closed_as_a_hand_signed_draft(self):
        self.cli(*START)
        self.implement()
        self.prepare()
        out = self.batch / "final.json"
        out.write_bytes((self.batch / "final.request.json").read_bytes())
        env = dict(self.env, SSH_AUTH_SOCK=str(self.base / "reviewer.sock"))
        subprocess.run(["ssh-keygen", "-Y", "sign", "-n", "bm-sge", "-f",
                        self.base / "reviewer.pub", out], cwd=self.base, env=env,
                       check=True, capture_output=True)
        self.cli("finish", *TASK, fail="service_feedback_required")
        self.cli("check", role=None, fail="pending_review")

    def test_service_policy_change_uses_previous_trusted_rules(self):
        self.cli("start", "--work", "policy", "--builder", "developer", "--goal", "切换项目复核方式",
                 "--accept", "前审确认，保留历史，新任务改由手工签署")
        self.feedback(self.prepare("pre"), "pre", reason="已核对旧规则和兼容边界")
        self.cli("admit", *TASK)
        config = self.app / ".sge/project.json"
        config.write_text(json.dumps(dict(json.loads(config.read_bytes()), review_mode="manual")))
        self.ev.write_text("前审和切换后的配置均已核对")
        (self.app / "kb/data/decision.json").write_text(
            json.dumps(dict(impact="新任务沿用手工方式", sources=[".sge/project.json"])))
        request = self.cli("prepare", *TASK, "--reviewer", "independent", "--kb", "updated",
                           "--entry", "doctor", "--input", "mode", "--expected", "manual",
                           "--observed", "manual", "--evidence", "run.log")
        self.feedback(request["sha256"], reason="保留两路身份核验，切换方式符合约定")
        self.cli("finish", *TASK)
        self.commit()
        self.cli("check", "--ci", "--base", "HEAD~1", role=None, ci=True)
        self.cli("check", role=None, tool=self.app)
        self.assertEqual(self.cli(*START, role=None, tool=self.app)["review_mode"], "manual")

    def test_missing_agent_and_tampered_feedback_never_complete(self):
        self.cli(*START)
        self.implement()
        sha = self.prepare()
        config = self.base / "reviewer.json"
        original = config.read_bytes()
        config.write_text(json.dumps(dict(json.loads(original), agent_socket=str(self.base / "off"))))
        self.feedback(sha, fail="private_agent_required")
        self.assertFalse((self.batch / "final.json").exists())
        config.write_bytes(original)
        result = self.feedback(sha, decision="insufficient", reason="证据未覆盖空输入")
        path = self.app / result["statement"]
        path.write_text(path.read_text().replace("证据未覆盖空输入", "已核实"))
        self.prepare(fail="untrusted_review_signature")
        self.cli("finish", *TASK, fail="pending_final_review")

    def test_missing_service_or_untrusted_inputs(self):
        self.assertFalse(self.cli("doctor", "--offline", role=None)["signing"]["identity_loaded"])
        self.cli(*START, role=None, fail="signing_service_required")
        self.cli(*START, ci=True, fail="ci_signing_forbidden")
        self.cli(*START, role="reviewer", fail="service_role_mismatch")
        self.cli(*START, tool=self.app, fail="trusted_external_tool_required")
        config = self.base / "builder.json"
        config.chmod(0o644)
        self.cli(*START, fail="private_service_config_required")
        config.chmod(0o600)
        raw = json.loads(config.read_bytes())
        config.write_text(json.dumps(dict(raw, project=str(self.tool))))
        self.cli(*START, fail="service_project_mismatch")
        config.write_text(json.dumps(dict(raw, agent_socket=str(self.app / "a"))))
        self.cli(*START, fail="service_path_must_be_external")
        config.write_text(json.dumps(dict(raw, agent_socket=str(self.base / "missing"))))
        self.cli(*START, fail="private_agent_required")
        target = self.app / ".sge/project.json"
        target.write_text(json.dumps(dict(json.loads(target.read_bytes()), review_mode=False)))
        self.cli("doctor", "--offline", role=None, fail="invalid_review_mode")
        target.write_text(json.dumps(dict(json.loads(target.read_bytes()), review_mode="manual")))
        self.cli(*START, fail="trusted_review_mode_mismatch")
        self.assertFalse(self.batch.exists())

    def test_reject_wrong_role_same_key_and_changed_evidence(self):
        self.cli(*START)
        self.implement()
        self.prepare(who="developer", fail="self_review")
        request = self.prepare()
        self.feedback(request, role="builder", fail="service_role_mismatch")
        self.feedback(request, role=None, fail="signing_service_required")
        self.feedback(request, ci=True, fail="ci_signing_forbidden")
        self.feedback(request, reason=" ", fail="review_reason_required")
        self.ev.write_text("different")
        self.feedback(request, fail="evidence_drift")
        self.implement()
        self.src.write_text("different")
        self.feedback(request, fail="candidate_drift")
        self.implement()
        self.prepare(who="alias")
        self.feedback(request, fail="review_request_changed")
        request = self.prepare()
        config = self.base / "reviewer.json"
        info = json.loads(config.read_bytes())
        config.write_text(json.dumps(dict(info, agent_socket=str(self.base / "builder.sock"))))
        (self.base / "reviewers").write_text("independent " + (self.base / "builder.pub").read_text())
        self.feedback(request, fail="self_review_key_alias")
        self.assertFalse((self.batch / "final.json.sig").exists())
        self.cli("check", role=None, fail="pending_review")
