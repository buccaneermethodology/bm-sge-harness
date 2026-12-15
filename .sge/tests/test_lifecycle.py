"""Run with a verified SGE_HOME. No network. Generate temporary reviewer identities."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Lifecycle(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.folder = Path(t.name).resolve()
        self.root = self.folder / "shop"
        shutil.copytree(ROOT, self.root, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.env = os.environ.copy()
        self.env.pop("CI", None)
        self.builder = self.folder / "developer"
        self.run_cmd("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.builder)
        builders = self.folder / "builders"
        builders.write_text("developer " + self.builder.with_suffix(".pub").read_text())
        self.env["SGE_BUILDERS"] = str(builders)
        self.key = self.folder / "test-key"
        self.signers = self.folder / "trusted"
        self.env["SGE_REVIEWERS"] = str(self.signers)
        self.run_cmd("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", self.key)
        self.signers.write_text("independent " + self.key.with_suffix(".pub").read_text())
        self.run_cmd("git", "init", "-q")
        self.commit()
        self.src = self.root / "app.py"
        self.ev = self.root / "Dashboard/Artifacts/Goal-S-001/test.log"
        self.scope = [
            "--goal",
            "Preserve every row",
            "--accept",
            "Two in, two out. Empty input returns empty.",
            "--builder",
            "developer",
            "--work",
            "repair",
        ]

    def run_cmd(self, *args):
        return subprocess.check_output(args, cwd=self.root, env=self.env, stderr=subprocess.STDOUT)

    def commit(self):
        self.run_cmd("git", "add", ".")
        self.run_cmd(
            "git",
            "-c",
            "user.name=Tester",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "case",
        )

    def cli(self, *args, fail=None):
        command = [sys.executable, ".sge/sge.py"]
        if getattr(self, "legacy", False):
            command = [
                sys.executable,
                "-B",
                "-c",
                "import sys,runpy; sys.path.insert(0,'.sge'); from tools import lifecycle; "
                "lifecycle.limits=lambda *a,**k: None; runpy.run_path('.sge/sge.py',run_name='__main__')",
            ]
        p = subprocess.run(
            [*command, *args],
            capture_output=True,
            cwd=self.root,
            env=self.env,
            text=True,
        )
        self.assertEqual(p.returncode == 0, fail is None, (args, p.stdout, p.stderr))
        if fail:
            self.assertIn(fail, p.stdout)
        return json.loads(p.stdout)

    def sign(self, phase="final", kb="unchanged", sid="S-001"):
        start = self.root / "Dashboard/Artifacts" / ("Goal-" + sid) / "start.json"
        if not start.with_suffix(".json.sig").exists():
            self.run_cmd("ssh-keygen", "-Y", "sign", "-n", "bm-sge", "-f", self.builder, start)
        args = [
            "prepare",
            "--id",
            sid,
            "--phase",
            phase,
            "--reviewer",
            "independent",
            "--reason",
            "Reviewed cases, full scope and source. No stable knowledge changed.",
        ]
        if phase == "final":
            args.extend(
                [
                    "--kb",
                    kb,
                    "--evidence",
                    "test.log",
                    "--entry",
                    "python3 test.py",
                    "--input",
                    "two rows, empty list",
                    "--expected",
                    "both preserved",
                    "--observed",
                    "both preserved",
                ]
            )
        res = self.cli(*args)
        self.run_cmd("ssh-keygen", "-Y", "sign", "-n", "bm-sge", "-f", self.key, res["statement"])

    def test_project_priority_and_scoped_override(self):
        name = "dashboard-governance"
        base = self.folder / "global"
        self.env["AGENT_SKILLS_ROOT"] = str(base)
        self.env["SGE_HOME"] = str(self.folder / "legacy")
        local = self.root / ".sge/skills" / name
        other = base / name
        shutil.copytree(local, other)
        (other / "VERSION").write_text("9.9.9")
        marker = self.folder / "called"
        script = other / "scripts/validate_dashboard.py"
        script.write_text(
            f"open({str(marker)!r}, 'a').close()\n"
            + script.read_text().replace("from __future__ import annotations", "")
        )
        args = ("--global-skill", name)
        self.assertEqual(self.cli("doctor", "--offline")["skills"][name], str(local))
        self.assertFalse(marker.exists())
        task = self.cli("start", *self.scope, *args)
        self.assertTrue(marker.exists())
        self.assertEqual(task["entries"][name], str(other / "SKILL.md"))
        sources = task["route"]["skill_sources"]
        self.assertEqual(sources[name]["version"], "9.9.9")
        self.assertEqual(sum(p["source"] == "project" for p in sources.values()), 3)
        self.assertNotIn(str(base), (self.ev.parent / "start.json").read_text())
        marker.unlink()
        self.cli("resume", "--id", "S-001", fail="task_skill_selection_mismatch")
        self.assertFalse(marker.exists())
        self.cli("resume", "--id", "S-001", *args)
        marker.unlink()
        next_task = self.cli("start", "--goal", "another", *self.scope[2:])
        self.assertEqual(next_task["entries"][name], str(local / "SKILL.md"))
        self.assertFalse(marker.exists())
        (other / "VERSION").write_text("10.0.0")
        self.cli("resume", "--id", "S-001", *args, fail="global_skill_drift")
        self.assertFalse(marker.exists())
        self.assertFalse((self.folder / "legacy").exists())

    def test_local_failure_never_falls_back(self):
        name = "dashboard-governance"
        base = self.folder / "global"
        self.env["AGENT_SKILLS_ROOT"] = str(base)
        local = self.root / ".sge/skills" / name
        shutil.copytree(local, base / name)
        (local / "SKILL.md").write_text("broken")
        self.cli("start", *self.scope, fail="摘要")
        local.rename(self.folder / "removed")
        self.cli("start", *self.scope, fail="缺少项目技能")
        self.assertFalse(self.ev.parent.exists())

    def test_global_override_rejects_links_and_wrong_identity(self):
        name = "dashboard-governance"
        base = self.folder / "global"
        self.env["AGENT_SKILLS_ROOT"] = str(base)
        base.mkdir()
        args = ("start", *self.scope, "--global-skill", name)
        self.cli(*args, fail="全局技能")
        (base / name).symlink_to(self.root / ".sge/skills" / name)
        self.cli(*args, fail="链接")
        (base / name).unlink()
        shutil.copytree(self.root / ".sge/skills" / name, base / name)
        (base / name / "SKILL.md").write_text("---\nname: wrong\n---")
        self.cli(*args, fail="名称不符")
        self.assertFalse(self.ev.parent.exists())

    def test_negative_write_boundary_does_not_create_a_permission_change(self):
        plain = [
            "修正文案，不要更改权限。",
            "修复导出。禁止安装软件或修改文件权限。",
            "更新导出入口，不可提交、发布或更改权限。",
            "Fix export. Do not change permissions.",
        ]
        for goal in plain:
            self.assertFalse(self.cli("route", "--work", "repair", "--goal", goal)["high"], goal)
        for goal in [
            "修改文件权限",
            "实现权限检查，不得更改权限",
            "调整退款规则，不要更改权限",
            "Do not change permissions. Change the payment policy.",
            "更新授权范围，禁止发布",
            "请实现禁止更改权限的策略",
        ]:
            self.assertTrue(self.cli("route", "--work", "repair", "--goal", goal)["high"], goal)
        self.assertTrue(self.cli("route", "--work", "repair", "--goal", plain[0], "--high")["high"])

    def legacy_signed_case(self, kb, error):
        # A previous local checker accepted the claim. Trusted finish and CI must recheck.
        self.ev.write_text("recorded run")
        self.legacy = True
        self.sign(kb=kb)
        self.cli("finish", "--id", "S-001")
        self.legacy = False
        table = self.root / "Dashboard/Sessions.md"
        done = table.read_bytes()
        table.write_bytes(done.replace(b"| done |", b"| doing |"))
        self.commit()
        for args in [("finish", "--id", "S-001"), ("check", "--ci", "--base", "HEAD~1")]:
            if args[0] == "check":
                table.write_bytes(done)
            p = subprocess.run(
                [sys.executable, "-I", "-B", ROOT / ".sge/sge.py", "--project", self.root, *args],
                env=self.env,
                capture_output=True,
            )
            self.assertIn(error, p.stdout.decode())
            self.assertNotEqual(p.returncode, 0)

    def test_documentation_product(self):
        config = self.root / ".sge/project.json"
        config.write_text(
            json.dumps(dict(json.loads(config.read_text()), product_paths=["manual/*.md"]))
        )
        self.commit()
        self.cli("start", *self.scope)
        (self.root / "manual").mkdir()
        (self.root / "manual/export.md").write_text("Preserve every row")
        self.ev.write_text("manual matches approved examples")
        self.sign()
        self.cli("finish", "--id", "S-001")
        self.commit()
        self.cli("check", "--ci", "--base", "HEAD~1")

    def test_signed_report_only(self):
        self.cli("start", *self.scope)
        for name in ["report.md", "output.log", "results.json", "report.html", "test_only.py"]:
            (self.root / name).write_text("nothing implemented")
        self.legacy_signed_case("unchanged", "missing_product_change")

    def test_signed_placeholder_knowledge(self):
        self.cli("start", *self.scope)
        (self.root / "openapi.yaml").write_text("version: 2")
        (self.root / "kb/data/notes.txt").write_text("")
        self.legacy_signed_case("updated", "knowledge_change_required")

    def test_knowledge_binding(self):
        prior = self.root / "kb/data/unrelated.json"
        prior.write_text('{"old":"note"}')
        self.commit()
        self.cli("start", *self.scope)
        (self.root / "openapi.yaml").write_text("version: 2")
        prior.unlink()
        note = self.root / "kb/data/endpoint.json"
        for data in [
            None,
            {},
            {"note": "placeholder"},
            {"sources": ["other"], "impact": "v2"},
            {"sources": ["openapi.yaml"], "impact": "  "},
        ]:
            if data is not None:
                note.write_text(json.dumps(data))
            self.cli(
                "prepare",
                "--id",
                "S-001",
                "--reviewer",
                "independent",
                "--reason",
                "review",
                "--kb",
                "updated",
                "--evidence",
                "test.log",
                fail="knowledge_change_required",
            )
        note.write_text('{"sources":["openapi.yaml"],"impact":"Use the v2 export endpoint."}')
        self.ev.write_text("two rows passed")
        self.sign(kb="updated")
        self.cli("finish", "--id", "S-001")
        self.commit()
        self.cli("check", "--ci", "--base", "HEAD~1")

    def test_nested_instructions(self):
        docs = self.root / "docs/sub"
        docs.mkdir(parents=True)
        for name in ["AGENTS.md", "CLAUDE.md", "guide.md"]:
            (docs / name).write_text("initial")
        self.commit()
        for name in ["AGENTS.md", "CLAUDE.md", "guide.md"]:
            (docs / name).write_text("changed")
            self.commit()
            self.cli(
                "check",
                "--ci",
                "--base",
                "HEAD~1",
                fail=None if name == "guide.md" else "untracked_work",
            )

    def test_readonly(self):
        self.assertFalse(self.cli("route", "--work", "consult")["register"])
        self.assertFalse((self.root / "Dashboard/Artifacts").exists())
        self.assertTrue(self.cli("route", "--work", "experiment")["register"])
        self.cli("route", "--work", "unknown", fail="unknown")
        self.assertTrue(self.cli("route", "--work", "release")["external"])

    def test_missing_registration(self):
        self.src.write_text("pass")
        self.cli("check", fail="untracked_work")
        self.commit()
        self.cli("check", "--base", "HEAD~1", fail="untracked_work")

    def test_report_alone(self):
        d = self.root / "Dashboard/Artifacts/Goal-S-777"
        d.mkdir(parents=True)
        (d / "report.md").write_text("completed")
        self.cli("check", fail="orphan")

    def test_review(self):
        self.cli("start", *self.scope)
        self.assertEqual(self.cli("resume", "--id", "S-001")["goal"], "Preserve every row")
        self.src.write_text("def rows(xs): return list(xs)")
        self.ev.write_text("two rows and empty passed")
        self.cli("check", fail="pending")
        self.cli(
            "prepare",
            "--id",
            "S-001",
            "--reviewer",
            "developer",
            "--reason",
            "ok",
            "--kb",
            "unchanged",
            "--evidence",
            "test.log",
            fail="self_review",
        )
        self.sign()
        self.cli("finish", "--id", "S-001")
        self.cli("check")
        self.commit()
        self.cli("check", "--base", "HEAD~1")
        self.ev.write_text("changed")
        self.cli("check", fail="evidence")

    def test_drift(self):
        self.cli("start", *self.scope)
        self.src.write_text("pass")
        self.ev.write_text("original")
        self.sign()
        self.src.write_text("modified")
        self.cli("finish", "--id", "S-001", fail="candidate")

    def test_semantic(self):
        self.cli("start", *self.scope, "--high")
        self.cli("admit", "--id", "S-001", fail="pre")
        self.sign("pre")
        self.cli("admit", "--id", "S-001")
        self.src.write_text("pass")
        self.ev.write_text("sample")
        self.sign()
        self.cli("finish", "--id", "S-001")
        self.cli("check")

    def test_facts_must_be_booleans(self):
        facts = self.root / ".sge/schemas/facts.json"
        data = json.loads(facts.read_bytes())
        for invalid in [1, None, "yes", 0]:
            facts.write_text(json.dumps(dict(data, tracked_work=invalid)))
            self.cli("route", "--work", "repair", "--facts", facts, fail="invalid_facts")
        del data["read_only"]
        facts.write_text(json.dumps(data))
        self.cli("route", "--work", "repair", "--facts", facts, fail="invalid_facts")

    def test_index_and_worktree_must_agree(self):
        self.cli("start", *self.scope)
        self.src.write_text("candidate")
        self.ev.write_text("real run")
        self.sign()
        self.src.write_text("NOT reviewed")
        self.run_cmd("git", "add", "app.py")
        self.src.write_text("candidate")
        self.cli("finish", "--id", "S-001", fail="index_worktree")
        self.assertNotIn("| done |", (self.root / "Dashboard/Sessions.md").read_text())

    def test_ci_requires_baseline(self):
        self.src.write_text("new")
        self.commit()
        self.cli("check", "--ci", fail="ci_base")
        self.cli("check", "--ci", "--base", "HEAD", fail="own_base")
        self.cli("check", "--ci", "--base", "HEAD~1", fail="untracked_work")

    def test_late_registration_does_not_hide_code(self):
        self.src.write_text("unregistered")
        self.cli("start", *self.scope)
        self.ev.write_text("already done")
        self.cli(
            "prepare",
            "--id",
            "S-001",
            "--reviewer",
            "independent",
            "--reason",
            "review",
            "--kb",
            "unchanged",
            "--evidence",
            "test.log",
            fail="missing_product_change",
        )

    def test_spoofed_reviewer_with_builder_key(self):
        self.cli("start", *self.scope)
        self.src.write_text("new")
        self.ev.write_text("tracked")
        self.key = self.builder
        self.signers.write_text("independent " + self.builder.with_suffix(".pub").read_text())
        self.sign()
        self.cli("finish", "--id", "S-001", fail="self_review_key_alias")

    def test_signed_scope_and_missing_facts(self):
        self.cli("start", *self.scope, "--scope", "src/*")
        self.src.write_text("out of scope")
        self.ev.write_text("some content")
        self.cli(
            "prepare",
            "--id",
            "S-001",
            "--reviewer",
            "independent",
            "--reason",
            "review",
            "--kb",
            "unchanged",
            "--evidence",
            "test.log",
            fail="outside_scope",
        )

    def test_unsupported_report(self):
        self.cli(
            "start",
            "--work",
            "experiment",
            "--goal",
            "compare",
            "--accept",
            "check both algorithms",
            "--builder",
            "developer",
        )
        self.ev.write_text("passed")
        self.cli(
            "prepare",
            "--id",
            "S-001",
            "--reviewer",
            "independent",
            "--reason",
            "review",
            "--kb",
            "unchanged",
            "--evidence",
            "test.log",
            fail="execution_facts_required",
        )

    def test_external_pre_review_requires_authority(self):
        self.cli(
            "start",
            "--work",
            "release",
            "--goal",
            "deploy",
            "--accept",
            "test only",
            "--builder",
            "developer",
        )
        self.cli(
            "prepare",
            "--id",
            "S-001",
            "--phase",
            "pre",
            "--reviewer",
            "independent",
            "--reason",
            "check target",
            fail="external_authority_missing",
        )

    def test_knowledge_required(self):
        self.cli("start", *self.scope)
        self.src.write_text("new")
        (self.root / "openapi.yaml").write_text("changed")
        self.cli(
            "prepare",
            "--id",
            "S-001",
            "--reviewer",
            "independent",
            "--reason",
            "review",
            "--kb",
            "unchanged",
            "--evidence",
            "test.log",
            fail="knowledge_change_required",
        )

    def test_approved_knowledge_change(self):
        self.cli("start", *self.scope)
        self.src.write_text("new")
        (self.root / "kb/data/export.json").write_text('{"preserve":"all rows"}')
        self.ev.write_text("actual run")
        self.sign(kb="updated")
        self.cli("finish", "--id", "S-001")
        self.cli("check")

    def test_signed_tasks_can_combine(self):
        for sid, name in [("S-001", "a.py"), ("S-002", "b.py")]:
            self.cli("start", *self.scope)
            (self.root / name).write_text("changed")
            (self.ev.parent.parent / ("Goal-" + sid) / "test.log").write_text("run for " + name)
            self.sign(sid=sid)
            self.cli("finish", "--id", sid)
            self.commit()
        self.assertEqual(len(self.cli("check", "--ci", "--base", "HEAD~2")["ownership"]), 2)

    def test_strict_protocol_stays_strict(self):
        settings = self.root / ".sge/project.json"
        settings.write_text('{"protocol":"strict"}')
        self.cli("start", *self.scope, fail="strict_protocol")

    def test_false_completion_by_manual_edit(self):
        self.cli("start", *self.scope)
        path = self.root / "Dashboard/Sessions.md"
        path.write_text(path.read_text().replace("| doing |", "| done |"))
        self.cli("check", fail="pending_final_review")

    def test_existing_copy_edit_but_no_new_report(self):
        readme = self.root / "README.md"
        readme.write_text(readme.read_text() + "\nClarified installation.\n")
        self.cli("check")
        (self.root / "docs").mkdir()
        (self.root / "docs/report.md").write_text("experiment without registration")
        self.cli("check", fail="untracked_work")

    def test_missing_builder_identity_blocks_review(self):
        self.cli("start", *self.scope)
        self.src.write_text("change")
        self.ev.write_text("output")
        self.env.pop("SGE_BUILDERS")
        self.cli(
            "prepare",
            "--id",
            "S-001",
            "--reviewer",
            "independent",
            "--reason",
            "review",
            "--kb",
            "unchanged",
            "--evidence",
            "test.log",
            "--entry",
            "run test",
            "--input",
            "a",
            "--expected",
            "a",
            "--observed",
            "a",
            fail="untrusted_reviewers",
        )

    def test_high_risk_authorization_cannot_drift(self):
        self.cli(
            "start",
            "--work",
            "release",
            "--goal",
            "deploy",
            "--accept",
            "test only",
            "--builder",
            "developer",
        )
        grant = self.ev.parent / "authorization.json"
        grant.write_text(
            json.dumps(
                dict(
                    owner="test owner",
                    action="test release",
                    scope="toy",
                    target="fixture",
                    validity="simulated",
                    source="test case",
                )
            )
        )
        self.sign("pre")
        grant.write_text(grant.read_text().replace("fixture", "other"))
        self.cli("admit", "--id", "S-001", fail="review_binding_mismatch")

    def test_staged_delete_recreated(self):
        self.src.write_text("old")
        self.commit()
        self.run_cmd("git", "rm", "app.py")
        self.src.write_text("old")
        self.cli("check", fail="index_worktree")

    def test_ci_uses_external_checker(self):
        (self.root / ".sge/sge.py").write_text("raise SystemExit(0)")
        self.commit()
        process = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                ROOT / ".sge/sge.py",
                "--project",
                self.root,
                "check",
                "--ci",
                "--base",
                "HEAD~1",
            ],
            cwd=self.folder,
            env=self.env,
            capture_output=True,
        )
        self.assertNotEqual(0, process.returncode)
        self.assertIn(b"untracked_work", process.stdout)


if __name__ == "__main__":
    unittest.main()
