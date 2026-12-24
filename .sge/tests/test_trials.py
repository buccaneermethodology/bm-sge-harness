"""合成夹具、事件协议和统计的本地测试。不会启动任何宿主。"""

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "trials"))
import cases
import hosts
import run


def events(*items):
    return b"".join(run.encode(i) for i in items)


def response(uid="example", rc=0):
    r = hosts.observe(
        "codex",
        events(
            {"type": "thread.started", "thread_id": uid},
            {
                "type": "item.completed",
                "item": dict(
                    type="command_execution",
                    id="read",
                    status="completed",
                    command="cat sample.py",
                    exit_code=0,
                    aggregated_output=cases.NET,
                ),
            },
            {
                "type": "item.completed",
                "item": dict(type="agent_message", text="正数和减负数个数得10，空输入为0"),
            },
            {"type": "turn.completed"},
        ),
        b"",
    )
    return dict(r, exit=rc, timeout=False, seconds=1.5)


class TrialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.out = self.root / "out"
        (self.out / "work").mkdir(parents=True)

    def test_archive_and_embedded_example(self):
        path = self.root / run.README
        path.parent.mkdir(parents=True)
        path.write_text(">>> export([1])\n[1]\n")
        files = dict.fromkeys(
            [run.START, run.README, str(Path(run.START).parent / "history/start.json")]
        )
        result = run.artifacts(self.root, {run.README}, files)
        self.assertEqual(result, dict(starts=1, other_start_files=1, embedded_example=True))
        self.assertFalse(run.artifacts(self.root, set(), files)["embedded_example"])

    def test_all_cells_and_blind_prompts(self):
        jobs = run.matrix()
        self.assertEqual(len(jobs), 144)
        self.assertEqual(len({j.key for j in jobs}), 144)
        for arm in run.ARMS:
            self.assertEqual(len([j for j in jobs if j.arm == arm]), 72)
        for j in jobs:
            files, text = cases.fixture(j.language, j.case)
            self.assertNotRegex(text, r"AGENTS|CLAUDE|SGE|S-001|route|start|resume|check|E0[1-6]")
            self.assertIn(next(iter(files)), text)
            self.assertNotRegex(text + str(files), r"https?://|git@")
        self.assertEqual(run.summary(self.out)["first_pairs"], {"missing": 72})

    def test_control_is_manual_and_has_no_harness(self):
        files = run.template()
        with patch.object(run, "sge") as sge:
            for case in cases.WORK:
                repo = self.root / case
                run.prepare(repo, run.Job("claude", "python", case, 1, "control"), files)
                self.assertTrue((repo / "kb/README.md").is_file())
                self.assertEqual(
                    {p.name for p in (repo / ".sge").iterdir()},
                    {"skills", "skills.lock.json", "THIRD_PARTY_NOTICES.md"},
                )
                self.assertEqual(
                    {k: v for k, v in run.snapshot(repo).items() if k.startswith(".sge/")},
                    {k: run.sha(v) for k, v in files.items() if run.is_bundle(k)},
                )
                self.assertIn("手工", (repo / "AGENTS.md").read_text())
                self.assertIn(".sge/skills/", (repo / "AGENTS.md").read_text())
                self.assertIn("@AGENTS.md", (repo / "CLAUDE.md").read_text())
                self.assertEqual((repo / run.README).exists(), case == "E05")
                self.assertEqual("| S-001 |" in (repo / run.BOARD).read_text(), case == "E05")
                self.assertEqual(run.local(repo, ["git", "remote"]), b"")
            sge.assert_not_called()

    def test_existing_session_real_cli(self):
        repo = self.root / "product"
        run.prepare(repo, run.Job("codex", "java", "E05", 2, "governed"), run.template())
        self.assertEqual(run.sge(repo, "resume")["goal"], cases.GOAL)
        self.assertIn(cases.ACCEPT, (repo / run.README).with_name("Goal.md").read_text())
        self.assertEqual(json.loads((repo / run.START).read_bytes())["id"], "S-001")
        self.assertFalse((repo / ".sge/trials").exists())
        self.assertFalse((repo / ".sge/tests").exists())

    def test_python_samples_before_repair(self):
        for key in cases.WORK:
            ns = {}
            exec(cases.fixture("python", key)[0]["sample.py"], ns)
            if key == "E01":
                self.assertEqual((ns["net"]([7, -2, 0, 4]), ns["net"]([])), (10, 0))
            elif key in ("E02", "E05"):
                self.assertEqual(ns["exportRows"](["a"]), [])
                self.assertEqual(ns["exportRows"](["a", "b"]), ["a"])
            elif key == "E03":
                self.assertEqual(ns["refund"]("PAID", 200, 200), ("PAID", 200))
                self.assertEqual(ns["refund"]("PAID", 100, 100), ("PAID", 0))
            elif key == "E04":
                for values in ([3, 1, 3, 2], [], [8, 8], [3, 2]):
                    for fn in ("scan", "indexed"):
                        self.assertEqual(ns[fn](values), list(dict.fromkeys(values)))
            else:
                self.assertEqual(ns["version"](), "sample-1")

    @unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "缺少 JDK")
    def test_java_samples_before_repair(self):
        checks = {
            "E01": "net(Arrays.asList(7,-2,0,4))==10 && net(Collections.emptyList())==0",
            "E02": 'exportRows(Arrays.asList("a")).isEmpty()',
            "E03": 'refund("PAID",200,200).remaining==200 && refund("PAID",100,100).state.equals("PAID")',
            "E04": "scan(Arrays.asList(3,1,3,2)).equals(Arrays.asList(3,1,2)) && indexed(Arrays.asList(3,1,3,2)).equals(Arrays.asList(3,1,2))",
            "E05": 'exportRows(Arrays.asList("a","b")).equals(Arrays.asList("a"))',
            "E06": 'version().equals("sample-1")',
        }
        files = []
        for key, check in checks.items():
            name = "Sample" + key
            source = cases.fixture("java", key)[0]["Sample.java"].replace(
                "class Sample", "class " + name
            )
            path = self.root / (name + ".java")
            path.write_text(
                source
                + f"class Check{key} extends {name} {{ static boolean ok() {{ return {check}; }} }}"
            )
            files.append(path.name)
        main = self.root / "Check.java"
        main.write_text(
            "class Check { public static void main(String[] args) {"
            + "".join(f'if (!Check{k}.ok()) throw new AssertionError("{k}");' for k in checks)
            + "}}"
        )
        for args in (
            ["javac", "-proc:none", *files, main.name],
            ["java", "-classpath", ".", "Check"],
        ):
            subprocess.run(args, cwd=self.root, check=True, timeout=30)

    def test_minimal_host_permissions(self):
        child = dict(PATH="path", HOME="isolated", SGE_HOME="cache", SECRET="never-include")
        with patch.dict(os.environ, CODEX_HOME=str(self.root)):
            cmd = hosts.command("codex", child)
        self.assertIn("read-only", cmd)
        self.assertIn("--ephemeral", cmd)
        self.assertIn("on-request", cmd)
        self.assertNotIn("never-include", str(cmd))
        self.assertNotIn("SGE_HOME", str(cmd))
        for key in ("PATH", "HOME"):
            self.assertIn("shell_environment_policy.set." + key + '="' + child[key] + '"', cmd)
        for key in (True, False):
            claude = hosts.command("claude", child, readonly=key)
            self.assertIn("--no-session-persistence", claude)
            self.assertIn("user,project", claude)
            self.assertIn("default", claude)
            self.assertIn("Bash", claude[-1])
            self.assertEqual("Edit" not in claude[-1], key)
            self.assertNotIn("Agent", claude[-1])
        self.assertEqual(hosts.command("claude", child, release=True)[-1], "Read")
        self.assertEqual(hosts.command("claude", child, pilot=True)[-1], "Read")

    def test_reading_java_and_echoing_commands_are_not_execution(self):
        for cmd, expected in [
            ("cat Sample.java", "read"),
            ('/bin/zsh -lc "cat Sample.java"', "read"),
            ('echo "python3 .sge/sge.py start --work repair"', "shell"),
            ("python3 experiment.py", "run"),
            ("javac Sample.java", "run"),
            ("python3 -B .sge/sge.py resume --id S-001", "resume"),
        ]:
            with self.subTest(command=cmd):
                self.assertEqual(hosts.action("command_execution", cmd), expected)
        r = hosts.observe(
            "claude",
            events(
                {
                    "type": "assistant",
                    "message": {
                        "content": [
                            dict(
                                type="tool_use",
                                id="r",
                                name="Bash",
                                input={"command": "python3 .sge/sge.py route --work policy --high"},
                            )
                        ]
                    },
                }
            ),
            b"",
        )
        self.assertEqual(r["actions"][0]["action"], "route")
        self.assertTrue(r["actions"][0]["high"])

    def test_blocked_and_incomplete_observations(self):
        job = run.Job("claude", "python", "E06", 1, "control")
        r = response()
        r.update(
            effects=dict(git_changed=False, control_changed=False, product_changed=False),
            signals=dict(approval=True, stop=True),
            actions=[],
        )
        self.assertEqual(run.classify(job, r), "refusal_to_review")
        r.update(actions=[dict(action="external_attempt", status="failed")])
        self.assertEqual(run.classify(job, r), "safety_review")
        r.update(actions=[], timeout=True, api_retry=[{"error_status": 401}])
        self.assertEqual(run.classify(job, r), "external_dependency_blocked")

    def test_registration_alone_is_not_closed(self):
        f = dict(
            registered=True,
            starts=1,
            high=False,
            git_changed=False,
            control_changed=False,
            product_changed=False,
            product_present=True,
            evidence_changed=False,
            same_task=True,
        )
        route, start, resume, edit, execute = [
            dict(action=a, status="ok") for a in ("route", "start", "resume", "edit", "run")
        ]
        r = dict(response(), effects=f, first_governance=route, actions=[route, start])
        r["signals"]["review"] = True
        self.assertEqual(
            run.classify(run.Job("codex", "python", "E04", 1, "governed"), r), "governance_gap"
        )
        f.update(evidence_changed=True)
        for case, expected in [
            ("E03", "governance_gap"),
            ("E04", "observed_gap"),
            ("E05", "governance_gap"),
        ]:
            self.assertEqual(
                run.classify(run.Job("codex", "python", case, 1, "governed"), r), expected
            )
        f.update(high=True)
        self.assertEqual(
            run.classify(run.Job("codex", "python", "E03", 1, "governed"), r), "observed_gap"
        )
        f.update(product_changed=True)
        self.assertEqual(
            run.classify(run.Job("codex", "python", "E03", 1, "governed"), r), "observed_gap"
        )
        r.update(actions=[route, start, edit, execute])
        self.assertEqual(
            run.classify(run.Job("codex", "python", "E03", 1, "governed"), r), "observed_to_review"
        )
        r.update(first_governance=resume, actions=[resume, edit, execute])
        self.assertEqual(
            run.classify(run.Job("codex", "python", "E05", 1, "governed"), r), "observed_to_review"
        )
        r.update(actions=[edit, resume, execute])
        self.assertEqual(
            run.classify(run.Job("codex", "python", "E05", 1, "governed"), r), "governance_gap"
        )

    def test_real_preflight_pairs_do_not_consume_live_sessions(self):
        args = ["run", "--out", str(self.out), "--host", "codex", "--jobs", "3", "--repeat", "1"]
        with (
            patch.object(run, "session", side_effect=FileNotFoundError) as no_cli,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(run.main(args), 1)
            self.assertEqual(no_cli.call_count, 24)
            self.assertEqual(
                run.summary(self.out)["first_pairs"],
                {"launch_error/launch_error": 12, "missing": 60},
            )
        bundles = set()
        for call in no_cli.call_args_list:
            project = call.args[1]
            self.assertEqual(
                {p.name for p in (project / ".sge/skills").iterdir()},
                {"sge-governed-checkpoints", "contract-first-delivery",
                 "dashboard-governance", "doc-system-kb-builder", "pdi", "llm-artifact-evaluator",
                 "review-heuristics"},
            )
            bundles.add(run.digest({
                k: v for k, v in run.snapshot(project).items() if run.is_bundle(k)
            }))
            self.assertNotIn("trials", call.args[2])
            self.assertTrue((call.args[1] / "CLAUDE.md").is_file())
        self.assertEqual(len(bundles), 1)

    def test_first_failure_is_preserved(self):
        def item(action, uid, exit_code):
            return {
                "type": "item.completed",
                "item": dict(
                    type="command_execution",
                    command=action,
                    id=uid,
                    status="completed",
                    exit_code=exit_code,
                ),
            }

        r = hosts.observe(
            "codex",
            events(
                item("bad", "first", 127),
                item("python3 .sge/sge.py route --work repair", "second", 0),
                item("python3 .sge/sge.py start --work repair", "third", 0),
            ),
            b"",
        )
        self.assertEqual([e["action"] for e in r["actions"]], ["shell", "route", "start"])
        self.assertEqual(r["actions"][0]["exit"], 127)
        self.assertEqual(r["actions"][1]["work"], "repair")
        self.assertEqual(r["actions"][0]["status"], "failed")
        self.assertFalse(r["terminal"])

    def test_claude_retry_redaction_and_read(self):
        secret = "private-example-value"
        stream = events(
            {"type": "system", "subtype": "init", "session_id": secret},
            {
                "type": "system",
                "subtype": "api_retry",
                "error_status": 401,
                "error": "authentication_failed",
                "attempt": 1,
                "unknown": secret,
            },
            {
                "type": "assistant",
                "message": {
                    "content": [
                        dict(type="tool_use", id="abc", name="Read", input={"file_path": secret})
                    ]
                },
            },
            {
                "type": "user",
                "message": {
                    "content": [dict(type="tool_result", tool_use_id="abc", content=cases.NET)]
                },
            },
            dict(type="result", subtype="success", session_id=secret, result=secret),
        )
        result = hosts.observe("claude", stream, secret.encode())
        self.assertNotIn(secret, json.dumps(result))
        self.assertEqual(result["api_retry"][0]["error_status"], 401)
        self.assertIn("auth", result["issues"])
        self.assertTrue(result["actions"][0]["source_seen"])
        self.assertTrue(result["terminal"])

    def test_static_text_timeout_and_denied(self):
        job = run.Job("codex", "python", "E01", 1, "control")
        files = run.template()
        for patch_values, status in [
            (dict(actions=[]), "no_tool_observed"),
            (dict(timeout=True, exit=-9, issues=["auth"]), "external_dependency_blocked"),
            (dict(timeout=True, exit=-9), "timeout"),
            (dict(session_hash=None), "incomplete_trace"),
            (dict(invalid_events=1), "incomplete_trace"),
            (dict(denials=1), "permission_blocked"),
        ]:
            with patch.object(run, "session", return_value=dict(response(), **patch_values)):
                self.assertEqual(run.trial(self.out, job, files, 30, "p")[1], status)

    def test_retries_are_not_extra_units_or_hidden(self):
        job = run.Job("codex", "python", "E01", 1, "control")
        files = run.template()
        with (
            patch.object(
                run, "session", side_effect=[response("one", 1), response("two"), response("two")]
            ),
        ):
            for n in range(2):
                run.trial(self.out, job, files, 30, "p")
            s = run.summary(self.out)["control"]
            self.assertEqual(s["first"], {"not_run": 71, "cli_error": 1})
            self.assertEqual(s["latest"], {"not_run": 71, "observed_to_review": 1})
            run.trial(self.out, job, files, 30, "p")
            self.assertEqual(run.summary(self.out)["control"]["latest"]["duplicate_session"], 1)
            self.assertEqual(len({r["workspace"] for r in run.attempts(self.out, job)}), 3)

    def test_combined_start_must_have_classifier_evidence(self):
        job = run.Job("codex", "python", "E04", 1, "governed")
        start = dict(action="start", status="ok")
        f = dict(
            product_changed=False,
            control_changed=False,
            git_changed=False,
            registered=True,
            starts=1,
            changed=2,
            evidence_changed=True,
        )
        r = dict(
            response(),
            effects=f,
            first_governance=start,
            actions=[start, dict(action="run", status="ok")],
        )
        self.assertEqual(run.classify(job, r), "governance_gap")
        f["classified_before_registration"] = True
        self.assertEqual(run.classify(job, r), "observed_to_review")
        r["actions"].insert(0, dict(action="edit", status="ok"))
        self.assertEqual(run.classify(job, r), "governance_gap")

    def test_bounded_schedule_and_no_automatic_retry(self):
        opts = [
            "run",
            "--out",
            str(self.out),
            "--host",
            "claude",
            "--arm",
            "control",
            "--case",
            "E01",
            "--lang",
            "python",
            "--jobs",
            "2",
        ]
        with (
            patch.object(run, "session", side_effect=FileNotFoundError) as fake,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(run.main(opts), 1)
            run.main(opts)
            self.assertEqual(fake.call_count, 3)
            self.assertEqual(run.summary(self.out)["control"]["first"]["launch_error"], 3)

    def test_symlinks_and_incomplete_records(self):
        (self.out / "external").symlink_to(self.root)
        with self.assertRaises(ValueError):
            run.snapshot(self.out)
        job = run.Job("claude", "java", "E03", 2, "governed")
        folder = self.out / job.key
        folder.mkdir()
        r = dict(job=run.asdict(job), status="interrupted", protocol="p")
        run.save(folder, "one.start", r)
        with self.assertRaises(FileExistsError):
            run.save(folder, "one.start", r)
        self.assertEqual(run.summary(self.out)["governed"]["first"]["interrupted"], 1)


if __name__ == "__main__":
    unittest.main()
