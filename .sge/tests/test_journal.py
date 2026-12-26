"""所有案例均为本地临时仓库。真实索引、任务证据和只读远端回执分别检验。"""
import json
import shutil
import unittest

import test_lifecycle as fixture

TASK = ("--id", "S-001")
START = ("start", "--work", "snapshot", "--builder", "developer",
         "--goal", "核对上游源码快照", "--accept", "目标文件和版本完整",
         "--counterexample", "临时索引不能证明正式提交")
AMEND = ("amend", *TASK, "--source", "第二轮", "--because", "增加正式交付范围",
         "--owner", "交付负责人", "--counterexample", "预览不算发布")
FINAL = ("finish", *TASK)


class Journal(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    cli = fixture.Lifecycle.cli
    commit = fixture.Lifecycle.commit
    run_cmd = fixture.Lifecycle.run_cmd

    @property
    def batch(self):
        return self.ev.parent

    def submit(self, key="R1", name="test.log", fail=None, result="passed"):
        return self.cli("record", *TASK, "--item", key, "--outcome", result,
                        "--entry", "核对文件", "--input", "两项", "--observed", "比对结果见原始输出",
                        "--before", "未正式纳入", "--evidence", name, fail=fail)

    def test_one_page_and_false_completion(self):
        self.cli(*START)
        self.ev.write_text("源树与快照中的内容一致")
        self.cli(*FINAL, fail="unresolved_requirements: R1")
        self.ev.write_text("# 通过\n\n")
        self.submit(fail="evidence_body_required")
        self.submit(name="README.md", fail="execution_evidence_required")
        self.ev.write_text("两个文件内容一致")
        self.submit()
        self.cli("finish", *TASK)
        self.cli("check")
        page = self.batch / "Progress.md"
        self.assertIn("按证据收尾", page.read_text())
        self.assertFalse((self.batch / "Goal.md").exists())
        page.write_text("# 已验收")
        self.cli("check", fail="task_page_drift")

    def test_scope_change_requires_new_evidence(self):
        self.cli(*START)
        self.ev.write_text("源树与快照中的内容一致")
        self.submit()
        self.cli(*AMEND, "--accept", "核验许可证")
        self.cli("finish", *TASK, fail="unresolved_requirements: R2")
        self.submit("R2")
        self.ev.write_text("changed")
        self.cli("finish", *TASK, fail="evidence_drift")
        self.assertIn("尚未关单", (self.batch / "Closeout.md").read_text())

    def test_owner_change_and_history(self):
        self.cli(*START, "--stage", "导入", "--accept", "检查许可")
        start = (self.batch / "start.json").read_bytes()
        self.cli("note", *TASK, "--next", "第一次核对")
        self.cli("note", *TASK, "--owner", "采购", "--next", "第二次核对")
        self.assertIn("第一次核对", (self.batch / "Execution.md").read_text())
        self.assertIn("采购", self.cli("resume", *TASK)["next"])
        self.cli(*AMEND, "--defer", "R2", fail="scope_decision_required")
        self.cli(*AMEND, "--replaces", "R2", "--accept", "新要求", fail="scope_decision_required")
        (self.batch / "decision.md").write_text("负责人批准延期核对许可，采购在交付前补齐。")
        self.cli(*AMEND, "--defer", "R2", "--decision", "decision.md")
        self.assertEqual(self.cli("resume", *TASK)["requirements"]["R2"]["status"], "deferred")
        self.assertEqual((self.batch / "start.json").read_bytes(), start)
        self.assertEqual(len(self.cli("overview")["tracks"]["BI-001"]["导入"][0]["decisions"]), 1)
        (self.batch / "events/000003.json").unlink()
        self.cli("resume", *TASK, fail="event_pointer_mismatch")

    def test_current_requirements_on_landing_page_after_replacement(self):
        self.cli(*START)
        (self.batch / "decision.md").write_text("有权人修改范围，交付负责人按新要求核对。")
        self.cli(*AMEND, "--replaces", "R1", "--accept", "只核对发布清单", "--decision", "decision.md")
        self.ev.write_text("清单已与源树逐项比对")
        self.submit("R2")
        self.cli(*FINAL)
        landing = (self.batch / "Progress.md").read_text()
        self.assertIn("只核对发布清单", landing)
        self.assertNotIn("目标文件和版本完整", landing)
        self.assertIn("目标文件和版本完整", (self.batch / "Goal.md").read_text())
        self.assertIn("R1 · 已变更", (self.batch / "Closeout.md").read_text())
        self.cli("check")

    def test_specialist_and_counterexample(self):
        route = self.cli("route", "--work", "experiment", "--generated-artifact", "--finding")
        self.assertEqual(route["skills"][-2:], ["pdi", "llm-artifact-evaluator"])
        self.cli("start", "--work", "policy", "--builder", "developer", "--goal", "切换规则",
                 "--accept", "兼容", fail="counterexample_required")
        self.cli(*START, "--finding", "--review-target", "result", "--heuristics", "required")
        self.ev.write_text("比对原始问题与复验日志")
        self.submit()
        self.cli(*FINAL, fail="pdi")
        self.submit("pdi")
        self.cli(*FINAL, fail="review-heuristics")
        self.submit("review-heuristics")
        self.cli(*FINAL)

    def test_render_is_separate_from_adoption(self):
        name = self.root / "kb/data/strategy/strategy_human_ai_development.json"
        original = data = json.loads(name.read_bytes())
        name.write_text(json.dumps(dict(data, sections=data["sections"][:1])))
        self.cli("render")
        self.cli("render", "--check")
        result = self.cli("strategy-check")
        self.assertIn("human_ai_development.change", result["missing_sections"])
        self.assertIn("owner", result["missing_project_fields"])
        name.write_text(json.dumps(original))
        self.cli("render")
        (self.root / "kb/data/project_adoption.json").write_text(json.dumps({
            k: "case " + k for k in result["missing_project_fields"]}))
        result = self.cli("strategy-check")
        self.assertEqual(result["status"], "declared")
        self.assertFalse(result["approved"])
        policy = self.root / ".sge/routing.json"
        text = policy.read_text()
        policy.write_text(text.replace("一次只读咨询", "单次只读问题"))
        self.cli("render", "--check", fail="KB-ROUTE-DRIFT")
        self.cli("render")
        self.assertIn("单次只读问题", (self.root / "kb/docs/strategy/Strategy_Capability_Delivery.md").read_text())

    def test_two_round_import_real_index_commit_and_remote(self):
        upstream = self.folder / "source"
        upstream.mkdir()
        self.run_cmd("git", "-C", upstream, "init", "-q")
        (upstream / "AGENTS.md").write_text("示例项目规则")
        for n in range(71):
            (upstream / f"item-{n}.pyc").write_text(str(n))
        self.run_cmd("git", "-C", upstream, "add", "-f", ".")
        self.run_cmd("git", "-C", upstream, "-c", "user.name=Tester", "-c",
                     "user.email=user@example.invalid", "commit", "-qm", "upstream")
        command = ("inspect-import", "--upstream", str(upstream), "--into", "vendor")
        first = self.cli(*command)
        self.assertEqual(first["protected"], ["vendor/AGENTS.md"])
        self.assertEqual(len(first["ignored"]), 71)
        self.assertEqual(len(first["index"]["missing"]), 72)
        self.env["GIT_INDEX_FILE"] = str(self.folder / "temp-index")
        self.cli(*command, fail="alternate_git_environment")
        del self.env["GIT_INDEX_FILE"]
        self.cli(*START, "--level", "snapshot")
        self.ev.write_text("仅核对来源，预检发现 71 项被忽略")
        self.submit()
        for level in ("index", "commit", "remote"):
            self.cli(*AMEND, "--level", level, "--accept", "逐项检查 " + level)
        self.cli("route", "--work", "release")
        state = self.cli("resume", *TASK)
        self.assertEqual(list(state["pending"]), ["R2", "R3", "R4"])
        self.assertFalse(state["route"]["external"])
        self.submit("R4", fail="external_authority_missing")
        original = self.root
        dest = self.batch
        transfer = self.cli("handoff", *TASK)
        handoff = self.folder / "transfer.json"
        handoff.write_text(json.dumps(transfer))
        args = ("start", "--work", "import_tree", "release", "--goal", "受控导入",
                "--builder", "developer", "--accept", "核对权限", "--counterexample", "禁止漏项",
                "--from-handoff", str(handoff), "--handoff-sha256")
        (original / "conflict.py").write_text("旧差异")
        self.cli(*args, transfer["sha256"], fail="clean_handoff_base_required")
        peer = self.folder / "clean"
        self.run_cmd("git", "clone", "-q", "--no-hardlinks", original, peer)
        self.root = peer
        self.ev = peer / self.ev.relative_to(original)
        self.cli(*args, "0"*64, fail="handoff_digest_mismatch")
        self.cli(*args, transfer["sha256"])
        remote = self.folder / "remote.git"
        self.run_cmd("git", "init", "--bare", "-q", remote)
        (self.batch / "authorization.json").write_text(json.dumps(dict(
            owner="项目方", action="推送", target="local-test", scope="refs/heads/case",
            validity="本轮", source="合成场景")))
        self.ev.write_text("已检查合成授权与独立临时目标")
        self.submit()
        shutil.copytree(upstream, peer / "vendor", ignore=shutil.ignore_patterns(".git"))
        self.run_cmd("git", "add", "vendor")
        partial = self.cli(*command)
        self.assertEqual(len(partial["index"]["missing"]), 71)
        (self.batch / "partial.json").write_text(json.dumps(partial))
        self.submit("P-R2", "partial.json", fail="incomplete_import")
        self.run_cmd("git", "add", "-f", "vendor")
        (self.batch / "index.json").write_text(json.dumps(self.cli(*command)))
        self.submit("P-R2", "index.json")
        self.submit("P-R3", "index.json", fail="incomplete_import")
        self.run_cmd("git", "-c", "user.name=Tester", "-c", "user.email=user@example.invalid",
                     "commit", "-qm", "import", "--", "vendor")
        (self.batch / "commit.json").write_text(json.dumps(self.cli(*command)))
        self.submit("P-R3", "commit.json")
        self.cli(*FINAL, fail="P-R4")
        ref = "refs/heads/case"
        self.run_cmd("git", "push", remote, "HEAD:" + ref)
        response = self.run_cmd("git", "ls-remote", remote, ref).decode().strip()
        receipt = dict(target="local-test", ref=ref, ls_remote=response,
                       commit=self.run_cmd("git", "rev-parse", "HEAD").decode().strip())
        (self.batch / "remote.json").write_text(json.dumps(receipt))
        self.submit("P-R4", "remote.json")
        self.cli("finish", *TASK)
        self.commit()
        self.cli("check", "--ci", "--base", "HEAD~2")
        self.assertIn("尚未关单", (dest / "Closeout.md").read_text())
        self.assertIn("| doing |", (original / "Dashboard/Sessions.md").read_text())

    def test_same_task_external_change_has_no_review_steps(self):
        self.cli(*START)
        self.ev.write_text("已核对上游包中两项文件")
        self.submit()
        self.cli(*AMEND, "--accept", "推送本地分支", "--level", "remote",
                 "--target", "local-test", "--authorization", "负责人限定测试分支一次")
        self.cli("finish", *TASK, fail="unresolved_requirements: R2")
        remote = self.folder / "target.git"
        self.run_cmd("git", "init", "--bare", "-q", remote)
        ref = "refs/heads/check"
        self.run_cmd("git", "push", remote, "HEAD:" + ref)
        proof = dict(target="wrong", ref=ref,
                     commit=self.run_cmd("git", "rev-parse", "HEAD").decode().strip(),
                     ls_remote=self.run_cmd("git", "ls-remote", remote, ref).decode().strip())
        receipt = self.batch / "result.json"
        receipt.write_text(json.dumps(proof))
        self.submit("R2", "result.json", fail="remote_receipt_mismatch")
        receipt.write_text(json.dumps(dict(proof, target="local-test")))
        self.submit("R2", "result.json")
        result = self.cli("finish", *TASK)
        self.assertFalse(result["may_publish"] or result["independent_review"])
        self.assertFalse(list(self.batch.glob("*.sig")))
        self.cli("check")
