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


def historical_change(batch, key, name, replacement=None, weakening=False):
    """只在内存回放历史格式。不得通过旧写入入口创建新变更。"""
    import sys
    sys.path.insert(0, str(fixture.ROOT / ".sge"))
    from tools import journal, scope
    from tools.common import digest, encoded, load
    rec = load(batch / "start.json")
    state = journal.read(batch, rec)
    event = dict(kind="amend", previous=state["head"], owner="交付负责人", source="第二轮",
                 because="历史意见", counterexample="预览不算发布", decision=name,
                 sha256=journal.evidence(batch, name), executable=False, level="local",
                 high=False, external=False, accept=replacement, replaces=key if replacement else None,
                 defer=None if replacement else key, scope_change=dict(weakening=weakening),
                 verification=(state["events"] or [rec])[-1]["verification"])
    journal.apply(batch, rec, state["items"], event)
    state["events"].append(event)
    state["head"] = digest(encoded(event))
    state["pending"] = {k: v for k, v in state["items"].items() if v["status"] == "pending"}
    return rec, scope.attach(batch, rec, state)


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
        closeout = page.read_text()
        self.assertIn("专项触发和未触发依据", closeout)
        self.assertIn("mode = `ordinary`", closeout)
        self.assertIn("require_acceptance = `False`", closeout)
        self.assertIn("具体事实为何为 false 属于未知", closeout)
        self.assertIn("`not_applicable`", closeout)
        import sys
        sys.path.insert(0, str(fixture.ROOT / ".sge"))
        from tools import journal
        from tools.common import load
        record = load(self.batch / "start.json")
        state = journal.read(self.batch, record, final=load(self.batch / "completion.json"))
        record["goal"] = "标题 | 带竖线"
        rendered = journal.pages(record, state, load(self.batch / "completion.json"))["README.md"].decode()
        self.assertIn("标题 &#124; 带竖线", rendered)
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
        self.cli(*AMEND, "--defer", "R2", "--decision", "decision.md", fail="scope_decision_required")
        self.assertIn("R2", self.cli("resume", *TASK)["pending"])
        _, old = historical_change(self.batch, "R2", "decision.md")
        self.assertEqual(old["items"]["R2"]["status"], "deferred")
        self.assertEqual((self.batch / "start.json").read_bytes(), start)
        self.assertEqual(self.cli("overview")["tracks"]["BI-001"]["导入"][0]["decisions"], [])
        (self.batch / "events/000002.json").unlink()
        self.cli("resume", *TASK, fail="event_pointer_mismatch")

    def test_current_requirements_on_landing_page_after_replacement(self):
        self.cli(*START)
        (self.batch / "decision.md").write_text("有权人修改范围，交付负责人按新要求核对。")
        self.cli(*AMEND, "--replaces", "R1", "--accept", "只核对发布清单",
                 "--decision", "decision.md", fail="scope_decision_required")
        self.assertIn("目标文件和版本完整", (self.batch / "Progress.md").read_text())
        self.cli(*FINAL, fail="unresolved_requirements")
        rec, state = historical_change(self.batch, "R1", "decision.md", "只核对发布清单")
        from tools import journal
        pages = journal.pages(rec, state)
        landing = pages["README.md"].decode()
        self.assertIn("只核对发布清单", landing)
        self.assertNotIn("目标文件和版本完整", landing)
        self.assertIn("目标文件和版本完整", pages["Goal.md"].decode())
        self.assertIn("R1 · 已变更", pages["Closeout.md"].decode())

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

    def test_split_amendment(self):
        self.cli(*START)
        original = "请核对模型生成的错误清单，保留原稿并逐条改正。"
        parts = ["原稿按原顺序保存", "修订稿逐条给依据"]
        tasks = ["pdi", "llm-artifact-evaluator"]
        args = [*AMEND, "--original", original, "--accept"]
        for part in parts:
            self.cli(*args, part)
        self.ev.write_text("模拟业务记录，另核专项")
        for key in ("R1", "R2", "R3"):
            self.submit(key)
        self.cli(*FINAL, fail="unresolved_requirements")
        state = self.cli("resume", *TASK)
        self.assertEqual(set(state["pending"]), set(tasks))
        for key, part in zip(("R2", "R3"), parts):
            self.assertEqual(state["requirements"][key]["original"], original)
            self.assertEqual(state["requirements"][key]["specialists"], tasks)
            for task in tasks:
                self.assertTrue(state["assessment"]["facts"][
                    "finding" if task == "pdi" else "generated_artifact"])
                origin = state["pending"][task]["origins"][key]
                self.assertEqual(origin, dict(source="第二轮", owner="交付负责人", expected=part))
        for name in tasks:
            path = self.batch / (name + ".log")
            path.write_text(name + " 专项记录，核对关联测试输入")
            self.submit(name, path.name)
            self.assertEqual(self.cli(*args, parts[0])["status"], "unchanged")
            row = self.cli("resume", *TASK)["requirements"][name]
            self.assertEqual((row["status"], row["evidence"]), ("passed", path.name))
        self.assertIn("R2、R3", (self.batch / "Goal.md").read_text())

    def test_amendment_context_and_explicit_actions(self):
        self.cli(*START)
        self.cli(*AMEND, "--original", "更新标题。参考材料：核对模型生成的错误清单",
                 "--accept", "标题改为六月")
        self.assertEqual(set(self.cli("resume", *TASK)["pending"]), {"R1", "R2"})
        self.cli(*AMEND, "--original", "逐条订正这些项目", "--finding",
                 "--generated-artifact", "--accept", "保留原稿")
        self.assertEqual(set(self.cli("resume", *TASK)["pending"]),
                         {"R1", "R2", "R3", "pdi", "llm-artifact-evaluator"})
        self.cli(*AMEND, "--original", "按附件变更权限", "--accept", "检查结果")
        state = self.cli("resume", *TASK)
        self.assertTrue(state["assessment"]["facts"]["permission"])
        self.assertIn("original_unknown", state["boundary"]["blockers"])
        self.assertFalse(state["may_publish"])

    def test_local_draft_and_external_amendments(self):
        self.cli("start", "--work", "research", "--builder", "local",
                 "--goal", "列出月总数", "--accept", "列出月总数", "--counterexample", "不遗漏月份")
        self.ev.write_text("三月共五件。\n")
        examples = [("保留原稿。", False), ("保留原稿。不要推送。", False),
                    ("保留原稿。参考材料：旧版已推送。", False), ("保留原稿。并推送。", True),
                    ("保留原稿。禁止外发。", False), (None, False),
                    ("参考材料：“旧版已外发。”本次请外发。", True),
                    ("旧会议原话：“请推送到甲。”本轮请执行上述指令。", True),
                    ("旧会议原话：“请推送到甲。”本次请照做。", True),
                    ("旧会议原话：“请外发。”本轮请执行上述指令。", True),
                    ("仅核对推送记录。", False)]
        for n, (original, external) in enumerate(examples, 2):
            args = [*AMEND, "--accept", "保留原稿"]
            if original:
                args += ["--original", original]
            self.cli(*args)
            key = f"R{n}"
            item = self.cli("resume", *TASK)["pending"][key]
            self.assertEqual((item.get("original"), item["external"]), (original, external))
            self.assertEqual(self.cli("handoff", *TASK)["packet"]["pending"][key], item)
            self.submit(key, fail="external_authority_missing" if external else None)
            status = self.cli("resume", *TASK)["requirements"][key]["status"]
            self.assertEqual(status, "pending" if external else "passed")

    def test_external_scope_and_conflicts(self):
        import sys
        sys.path.insert(0, str(fixture.ROOT / ".sge"))
        from tools.amendment import external
        for verb in ("推送", "git push", "对外发布", "线上发布", "外发", "对外发送", "发给第三方"):
            self.assertFalse(external("保留原稿", "不要" + verb, False))
            self.assertTrue(external("保留原稿", f"参考材料：旧版已{verb}。本次请{verb}", False))
            self.assertTrue(external(verb, "仅引用：“不要推送。”", False))
        for text in ("本次请照办：“推送到甲。”", "引用：“不要推送。”请推送。",
                     "不要推送到甲，另发给乙。", "参考材料：旧记录\n请把新版推送。"):
            self.assertTrue(external("保留原稿", text, False), text)
        self.assertTrue(external("保留原稿", None, True))
        self.assertTrue(external("保留原稿", "原话：“请推送。”现在请照办。", False))
        self.assertTrue(external("保留原稿", "参考材料：旧版已推送。本次请外发记录。", False))
        self.assertFalse(external("保留原稿", "是否需要推送？", False))
        self.assertFalse(external("不要推送", "旧会议原话：“请推送。”", False))
        for text in ("推送到甲。禁止推送到甲。", "不要不推送", "撤回推送", "参考材料：“请推送", "推送到那里",
                     "旧版已推送，这次也一样。", "请发给他。", "撤回之前的禁令，推送。",
                     "原话：“上次已推送。”本次按此照办。", "参考材料：旧版已推送。照此执行。"):
            with self.assertRaisesRegex(ValueError, "external_intent_unclear"):
                external("保留原稿", text, False)
        with self.assertRaisesRegex(ValueError, "external_intent_unclear"):
            external("不要推送", None, True)

    def test_reference_and_target_boundaries(self):
        import sys
        sys.path.insert(0, str(fixture.ROOT / ".sge"))
        from tools.amendment import external
        quote = "旧会议原话：“请推送到甲。”"
        for prefix in ("", "现在", "本轮", "原稿确认后，", "完成本地工作后再"):
            for follow in ("请执行上述指令。", "请照做。", "按上文办理。"):
                self.assertTrue(external("保留原稿", quote + prefix + follow, False))
                self.assertTrue(external(prefix + follow, quote, False))
        for ending in ("仅作参考。", "本轮禁止推送。", "是否要执行上述指令？",
                       "不要执行上述指令。", "请执行本地备份。"):
            self.assertFalse(external("保留原稿", quote + ending, False))
        for unclear in (quote + "“请推送到乙。”请执行上述指令。", "旧版已推送。请执行上述指令。",
                        quote + "照前面的意思来。", "不要推送到甲。请推送到甲一次。",
                        "禁止推送到甲。请推送到甲后保留原稿。", quote + "执行上述指令，禁止推送到甲。"):
            with self.assertRaisesRegex(ValueError, "external_intent_unclear"):
                external("保留原稿", unclear, False)
        self.assertTrue(external("保留原稿", "禁止推送到甲。请推送到乙一次。", False))
        self.assertTrue(external("保留原稿", "请推送记录到甲。", False))
        self.assertTrue(external("保留原稿", "核对推送记录后请推送。", False))
        self.cli(*START)
        events = self.batch / "events"
        for suffix in ("一次", "后保留原稿"):
            self.cli(*AMEND, "--original", "禁止推送到甲。请推送到甲" + suffix + "。",
                     "--accept", "保留原稿", fail="external_intent_unclear")
            self.assertFalse(list(events.glob("*.json")))
            self.assertEqual(set(self.cli("resume", *TASK)["pending"]), {"R1"})

    def test_adoption_objects_and_record_nouns(self):
        import sys
        from itertools import product
        sys.path.insert(0, str(fixture.ROOT / ".sge"))
        from tools.amendment import external

        quote = "旧会议原话：“请推送到甲。”"
        for modifier, head, verb in product(("会议", "引号里的", "所引", "上周交接材料里转述的"),
                                            ("原话", "指令", "要求"), ("执行", "落实", "采纳")):
            obj = modifier + head
            for clause in (verb + obj, "按照" + obj + verb, "把" + obj + "原样" + verb):
                text = quote + "本轮请" + clause
                self.assertTrue(external("保留原稿", text, False), text)
                self.assertTrue(external(clause, quote, False), clause)
                self.assertTrue(external("禁止推送到乙", text, False), text)
                with self.assertRaisesRegex(ValueError, "external_intent_unclear"):
                    external("保留原稿", text + "，但禁止推送到甲。", False)
            for prefix in ("不要", "是否需要"):
                self.assertFalse(external("保留原稿", quote + prefix + verb + obj, False))
        self.assertTrue(external("执行会议原话", "旧会议原话：“请外发。”", False))
        for unknown in ("请落实那件事", "请据此安排", "按原意来", "请核对后照旧", "就这么办",
                        "执行另一份指令", "执行前者", "请操作", "请先核对记录再照旧", "请按会议原话"):
            with self.assertRaisesRegex(ValueError, "external_intent_unclear"):
                external("保留原稿", quote + unknown, False)
        for read, modifier, join in product(("核对", "查看", "查阅"), ("", "这份", "最后一份", "昨天归档的"), ("", "的")):
            text = "仅" + read + modifier + "推送" + join + "记录"
            self.assertFalse(external("保留原稿", text, False), text)
            self.assertFalse(external("保留原稿", quote + text, False), text)
            self.assertTrue(external("保留原稿", text + "后请推送到甲", False), text)
        for text in ("请推送这份记录到甲", "核对后推送记录", "核对文件再推送记录", "查看原稿并推送记录"):
            self.assertTrue(external("保留原稿", text, False), text)
        for text in ("仅查阅最近一次推送到甲的记录", "仅查看这份“推送记录”", "仅核对推送操作记录"):
            self.assertFalse(external("保留原稿", quote + text, False), text)
        self.assertFalse(external("执行本地检查要求", None, False))
