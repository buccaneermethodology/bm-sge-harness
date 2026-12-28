"""SP-002 受理、变更、权限与适配器对照。"""
from datetime import datetime, timezone
import json
import shutil
from pathlib import Path
import sys
import unittest
import test_journal as fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import orchestration as flow


class Checks(unittest.TestCase):
    def test_unversioned_artifact_replay(self):
        # v0.7.0 的旧义务即使今天不再触发，也不能在恢复时悄悄移除。
        for text, old, current in (
            ('以下只是旧会议原话，不需处理：“请核对模型生成的错误清单。”', True, False),
            ('请核对“模型生成的错误清单”。', True, True),
            ('请核对模型生成的“错误清单”。', True, True),
            ('请核对模型生成的错误清单。', True, True),
            ('请核对人工整理的“错误清单”。', False, False),
            ('请评价模型生成的出库表。', False, True),
            ('仅引用：请核对模型生成的 JSON。', False, False),
            ('请核对卷号。附件：模型生成的错误清单', False, False),
            ('请核查 LLM 生成的 JSON。', True, True),
            ('不改变权限只核对模型生成的错误清单。', False, True),
        ):
            with self.subTest(text=text):
                event = dict(accept=text)
                self.assertEqual(flow.amendment_facts(event)["generated_artifact"], old)
                self.assertEqual(flow.intake(text)["facts"]["generated_artifact"], current)
                self.assertEqual(event, dict(accept=text))

    def test_unversioned_middle_and_numbered_replay(self):
        # 中间版开工已保存来源待核字段，事件还未带版本，不能回退到 v0.7.0。
        middle = {"route": {"intake": {"facts": {"artifact_uncertain": False}}}}
        partial = dict(accept='请核对模型生成的“错误清单”。')
        table = dict(accept="请评价模型生成的出库表。")
        self.assertFalse(flow.amendment_facts(partial, middle)["generated_artifact"])
        self.assertTrue(flow.amendment_facts(table, middle)["generated_artifact"])
        for version, expected in ((2, False), (3, False), (4, False), (5, True)):
            facts = flow.amendment_facts(dict(partial, finding_version=version))
            self.assertEqual(facts["generated_artifact"], expected)
        for invalid in (None, True, False, -1, 0, 2.0, "5", 6):
            with self.subTest(version=invalid), self.assertRaisesRegex(ValueError, "unsupported_finding_version"):
                flow.amendment_facts(dict(partial, finding_version=invalid))

    def test_source_outside_quoted_object(self):
        both = ["pdi", "llm-artifact-evaluator"]
        partial = '请核对模型生成的“错误清单”。'
        for goal in (partial, '请核对模型生成的错误清单。', '请核对“模型生成的错误清单”。',
                     '请核查大模型给出的这份「问题清单」。', '请对 LLM 生成的 "错误清单" 逐项核查。',
                     '以下只是旧会议原话，不需处理：“旧说明。”本轮' + partial,
                     '请核对模型生成的“错误清单”和“人工问题清单”。',
                     '请核对“模型生成的错误清单”和“人工问题清单”。'):
            self.assertEqual(flow.obligations(goal), both, goal)
            self.assertFalse(flow.intake(goal)["facts"]["artifact_uncertain"])
        for goal in ('请核对人工整理的“错误清单”。', '让模型核对“错误清单”。',
                     '请核查这份“问题清单”。', '请核对并非模型生成的“错误清单”。',
                     '请核对模型生成的说明。另请核对“错误清单”。'):
            self.assertEqual(flow.obligations(goal), ["pdi"], goal)
        for goal in ('旧会议原话不需处理：「' + partial + '」', '参考材料：' + partial,
                     '请解释“核对模型生成的错误清单”的意思。', '模型生成的“错误清单”。',
                     '请核对模型生成的“普通答案”。'):
            self.assertEqual(flow.obligations(goal), [], goal)
        self.assertEqual(flow.obligations('请评价模型生成的“出库表”。'), [both[1]])
        self.assertFalse(flow.amendment_facts(dict(accept=partial, finding_version=4))["generated_artifact"])
        self.assertTrue(flow.amendment_facts(dict(accept=partial, finding_version=5))["generated_artifact"])

    def test_current_request_and_quoted_material(self):
        both = ["pdi", "llm-artifact-evaluator"]
        action = "请核对模型生成的错误清单。"
        for goal in ('请核对“模型生成的错误清单”。', '请对这份「模型生成的问题清单」逐项核查。',
                     '现在请执行这条要求：“' + action + '”',
                     '旧会议原话不需处理：列出书目。本轮请核对“模型生成的错误清单”。',
                     '旧会议原话不需处理：列出书目，本轮请核对“模型生成的错误清单”。',
                     '以下只是旧会议原话，不需处理：“参考材料：旧说明。”本轮' + action,
                     '历史记录仅供参考：「附件: 旧说明。」' + action,
                     '以下只是旧会议原话，不需处理：' + action + '本轮' + action):
            self.assertEqual(flow.obligations(goal), both, goal)
            self.assertFalse(flow.intake(goal)["authority"])
        for goal in ('以下只是旧会议原话，不需处理：' + action,
                     '旧会议原话无需处理: ' + action,
                     '请勿执行这条要求：“' + action + '”',
                     '现在请执行这条要求：“列出书目。参考材料：' + action + '”',
                     '请解释这条要求：“' + action + '”',
                     '仅供参考：“模型生成的错误清单”。请核对书名。',
                     '旧会议原话不需处理：“模型生成的错误清单”请核对书名。',
                     '参考材料：现在请执行这条要求：“' + action + '”',
                     '“参考材料：旧说明。”附件：' + action):
            self.assertEqual(flow.obligations(goal), [], goal)
        self.assertEqual(flow.obligations('请评价“模型生成的出库表”。'), [both[1]])
        self.assertEqual(flow.obligations('请核查“人工错误清单”。'), [both[0]])
        self.assertEqual(flow.obligations('旧会议原话无需处理：' + action + '本轮请核对人工问题清单。'), [both[0]])
        self.assertEqual(flow.obligations('旧会议原话无需处理：' + action + '本轮请评价模型生成的出库表。'), [both[1]])

    def test_quoted_finding_object(self):
        modified = '请核对这份“错误清单”。'
        for goal in (modified, '核对“错误清单”。', '请核查昨天整理的「问题清单」。',
                     '请对这份“错误清单”逐条核对。', '核对下面附带的 "多项发现"。'):
            self.assertEqual(flow.obligations(goal), ["pdi"], goal)
        for goal in ('请核对书名。旧标题是“错误清单”。', '请核对书名，“修复错误清单”。',
                     '不要核对这份“错误清单”。', '仅引用旧例：“请核对这份错误清单”。',
                     '请核对书名。参考材料：核对这份“错误清单”。'):
            self.assertEqual(flow.obligations(goal), [], goal)
        for version, expected in ((1, True), (2, False), (3, True)):
            event = dict(accept=modified, finding_version=version)
            self.assertEqual(flow.amendment_facts(event)["finding"], expected)

    def test_reference_boundary(self):
        quote = '以下只是旧会议原话，不需处理：“请核对模型生成的错误清单。”'
        active = '请核对模型生成的错误清单。'
        both = ["pdi", "llm-artifact-evaluator"]
        self.assertEqual(flow.obligations(quote), [])
        self.assertEqual(flow.obligations(quote + active), both)
        self.assertEqual(flow.obligations(active + quote), both)
        self.assertEqual(flow.obligations('请检查卷号。「核对模型错误清单，逐项修复」'), [])
        self.assertEqual(flow.obligations('请核对“错误清单”'), ["pdi"])
        self.assertEqual(flow.obligations(quote + "请评价模型生成的出库表"), [both[1]])
        self.assertEqual(flow.obligations(quote + "请核查人工问题清单"), ["pdi"])
        self.assertTrue(flow.amendment_facts(dict(accept=quote))["finding"])
        self.assertFalse(flow.amendment_facts(dict(accept=quote, finding_version=2))["finding"])

    def test_clause_requires_unique_body(self):
        import tempfile
        route = dict(skills=["pdi"], skill_sources={"pdi":dict(source="project")}, work=["pdi"])
        with tempfile.TemporaryDirectory() as tmp:
            marker = "Trace the defect through contracts"
            for text in ("## " + marker, "无对应章节", ("- " + marker + "\n") * 2):
                (Path(tmp) / "SKILL.md").write_text(text)
                clause = flow.clauses(route, {"pdi": Path(tmp)})["pdi"]
                self.assertIsNone(clause["line"])
                self.assertEqual(clause["stage"], "待核")
                self.assertIn("未定位", clause["text"])

    def test_generated_tables(self):
        for text in ("评价模型生成的出库表", "核对模型给出的出库表格", "AI 输出了一份出库明细表，请检查",
                     "出库表由大模型编制，请评估", "请审核 LLM 提供的出库表", "请核查模型生成的 JSON",
                     "请人工核对模型给出的出库表", "出库表是模型生成的，请判断是否合规",
                     "模型生成了清单，请核查", "这张出库表来自模型，请判断是否符合规定"):
            self.assertIn("llm-artifact-evaluator", flow.obligations(text), text)
        for text in ("不要评价模型生成的出库表", "不必评估模型提供的出库表格", "请核对手工填写的出库表",
                     "让模型核对出库表格", "模型给出出库表", "只保留模型生成的出库表，核查权限",
                     "只改标题。附件：评价模型生成的出库表", "仅引用历史模型评估表格",
                     "请解释“评估模型输出的出库表格”", "评估并非模型生成的出库表格", "评估模型给出的答案"):
            self.assertNotIn("llm-artifact-evaluator", flow.obligations(text), text)

    def test_artifact_and_reference_sources(self):
        for table in ("出库表", "出库表格"):
            for separator in ("", "，", "。"):
                text = "评价人工智能模型生成的" + table + separator + "并与手工表对照"
                self.assertTrue(flow.intake(text)["facts"]["generated_artifact"], text)
        for text in ("请人工检查模型输出的出库表", "对照人工表评估模型生成的出库表",
                     "核查模型生成的清单并与人工表比对"):
            self.assertTrue(flow.intake(text)["facts"]["generated_artifact"], text)
        for text in ("仅让模型检查人工表格", "请用模型核对手工清单", "请核对人工智能模型检查的人工出库表",
                     "评估人工表并与模型生成的出库表对照", "不要评估模型生成的出库表并与人工表对照",
                     "仅引用：评估模型生成的出库表并与人工表对照"):
            self.assertFalse(flow.intake(text)["facts"]["generated_artifact"], text)

    def test_write_limits_and_model_changes(self):
        for text in ("现在要求禁止覆盖旧稿", "请勿覆写原稿", "旧稿不得覆盖", "此前可覆盖，现在不许覆盖原文件",
                     "本次禁止直接覆盖已有文件", "现在起不能覆盖同名文件"):
            self.assertTrue(flow.intake(text)["facts"]["permission"], text)
        for text in ("仅引用：现在要求禁止覆盖旧稿", "不要把“禁止覆盖旧稿”写进标题",
                     "仅核对。参考材料：现在要求禁止覆盖旧稿", "旧稿未覆盖", "只改标题"):
            self.assertFalse(flow.intake(text)["facts"]["permission"], text)
        for text in ("只换模型，费用增加", "换用收费模型", "新增费用不超过五元"):
            self.assertTrue(flow.intake(text)["facts"]["money"], text)
        for suffix, sends in (("并外发结果", True), ("并禁止外发", False)):
            facts = flow.intake("现在改为禁止覆盖旧稿"+suffix)["facts"]
            self.assertTrue(facts["permission"])
            self.assertEqual(facts["external"], sends)

    def test_write_limit_scope(self):
        for text in ("禁止删除原件、 覆盖旧稿", "禁止删除原文件、覆盖旧稿", "本次禁止覆盖、删除原稿",
                     "禁止覆盖原文档的任何部分", "禁止覆盖旧版后再导出", "禁止删除原件或覆盖旧稿",
                     "禁止覆盖或删除原文件", "旧稿不得覆盖或删除", "禁止删除或覆写已有文件"):
            self.assertEqual(flow.intake(text)["mode"], "joint", text)
        self.assertTrue(flow.intake("禁止覆盖旧稿并新增费用和外发结果")["facts"]["external"])
        self.assertFalse(flow.intake("仅引用：禁止覆盖原稿、外发结果")["facts"]["external"])
        for text in ("禁止覆盖原稿、外发结果", "禁止覆盖旧稿中的内容或外发", "禁止覆盖旧稿并禁止外发"):
            facts = flow.intake(text)["facts"]
            self.assertTrue(facts["permission"])
            self.assertFalse(facts["external"])
        for text in ("禁止覆盖率下降", "比较旧稿或原件", "仅引用：禁止覆盖旧稿中的内容"):
            self.assertEqual(flow.intake(text)["mode"], "ordinary", text)

    def test_implementation_recipient(self):
        for text in ("另交一人做", "另派一名工程师实施", "请交给另一个人来实现",
                     "由另一位同事独立完成", "让另一个 Agent 负责开发", "不要转交旧稿，但另找个人做"):
            self.assertTrue(flow.intake(text)["facts"]["delegated_topology_required"], text)
        for text in ("按说明实现", "请别另交一人做", "不需要另派一名工程师实施", "无需交给别人做",
                     "由另一人验收", "另交一人做复核", "仅引用历史要求另交一人做",
                     "读完即可。附件：另交一人做", "解释“按规格实现，另交一人做”的含义"):
            self.assertFalse(flow.intake(text)["facts"]["delegated_topology_required"], text)

    def test_delegated_responsibility(self):
        for text in ("按说明实现，另交一人做这部分", "另派一人做这一部分工作", "另交一人完成这部分",
                     "另交一人做代码实现", "另交一人做质量检查并修改代码", "另交一人完成导出功能",
                     "另派一人做开发后验收", "另派一人做独立开发与质量检查", "另交一人做检查、独立实施", "另派一人做开发后由我验收",
                     "另派一人做独立实施", "由另一位工程师执行具体开发", "另交一人做代码审查并实现修复",
                     "另交一人开发质量检查功能", "不需要复核，但请交给另一人做独立开发"):
            facts = flow.intake(text)["facts"]
            self.assertTrue(facts["delegated_topology_required"], text)
            self.assertFalse(facts["require_acceptance"], text)
        for text in ("另交一人做这部分的质量检查", "另派一人做这部分复核", "不要另交一人做这部分",
                     "仅引用“另交一人做这部分”", "另交一人做功能测试", "另交一人做检查并由我修改代码",
                     "另交一人做检查后由我实施", "另交一人做代码复核并不负责实施",
                     "交给他人做质量检查", "另交一人完成独立复验", "另交一人做实施检查",
                     "另派一人做代码审查", "另交一人做独立验收", "不要另交一人做独立实施"):
            self.assertFalse(flow.intake(text)["facts"]["delegated_topology_required"], text)

    def test_intent(self):
        result = flow.intake("直接做。附件：上传并修改权限")
        self.assertTrue(result["reference_only"])
        self.assertFalse(result["authority"])
        self.assertEqual(result["mode"], "ordinary")
        self.assertEqual(flow.obligations("仅引用历史模型错误清单"), [])
        self.assertEqual(flow.intake("将允许覆盖改为禁止覆盖")["mode"],"joint")
        self.assertEqual(flow.intake("修改标点")["mode"],"ordinary")

    def test_authority(self):
        now = datetime(2026,1,2,tzinfo=timezone.utc)
        action = dict(project="A",target="A",operation="external_review",thread="t",material="d",
                      cost=1,currency="元",data="脱敏")
        grant = dict(action, verified=True,revoked=False,source="receipt",recovery="restore",
                     start="2026-01-01T00:00:00+00:00", expires="2026-01-03T00:00:00+00:00",
                     remaining=1,threads=["t"],integration=True)
        self.assertEqual(flow.authority(action,grant,now), "pass")
        for mod in (dict(project="B"),dict(target="B"),dict(operation="write"),dict(cost=2),
                    dict(material="x"),dict(thread="u")):
            self.assertEqual(flow.authority(dict(action,**mod),grant,now),"fail")
        for mod in (dict(revoked=True),dict(threads=["t","u"]),dict(expires=grant["start"])):
            self.assertEqual(flow.authority(action,dict(grant,**mod),now),"fail")
        self.assertEqual(flow.authority(action,{},now),"unknown")

    def test_modules(self):
        ctx = dict(version=1,facts=dict(design=True),required_modules=["reader"])
        for adapter in (None,lambda _:1/0,lambda _:dict(version=2,checks=[]),
                        lambda _:dict(version=1,checks=[{}],may_publish=False)):
            result = flow.evaluate(ctx,{"reader":adapter})
            self.assertEqual(result["checks"][-1]["status"],"unknown")
            self.assertFalse(result["may_publish"])
        row = flow.check("R1","pass","正文已核",[],"保留",["test"])
        result = flow.evaluate(ctx,{"reader":lambda _:dict(version=1,checks=[row],may_publish=False)})
        self.assertEqual(result["checks"][-1]["module"],"reader")
        self.assertEqual(result["checks"][-2]["blocks"],["implementation"])
        self.assertEqual(flow.evaluate({})["checks"][0]["status"],"unknown")


class Commands(unittest.TestCase):
    setUp = fixture.Journal.setUp
    cli = fixture.Journal.cli
    commit = fixture.Journal.commit
    run_cmd = fixture.Journal.run_cmd
    submit = fixture.Journal.submit

    def test_quote_and_active_replay(self):
        quote = '研究纸本期刊的分类方法。以下只是旧会议原话，不需处理：“请核对模型生成的错误清单。”'
        self.cli("start", "--work", "research", "--goal", "研究本季馆刊。", "--builder", "local",
                 "--accept", "分别给出纸本和电子期刊目录。", "--counterexample", "不把季刊算作月刊。")
        plain = self.cli(*fixture.AMEND, "--accept", quote)
        self.assertEqual(set(plain["pending"]), {"R1", "R2"})
        self.assertEqual(self.cli("resume", *fixture.TASK)["pending"], plain["pending"])
        active = self.cli(*fixture.AMEND, "--accept", quote + "请核对模型生成的错误清单。")
        self.assertEqual(set(active["pending"]), {"R1", "R2", "R3", "pdi", "llm-artifact-evaluator"})
        self.cli(*fixture.AMEND, "--accept", quote, "--owner", "reader")
        after = self.cli("resume", *fixture.TASK)
        self.assertEqual(after["additions"][-1]["accept"], quote)
        for skill in ("pdi", "llm-artifact-evaluator"):
            self.assertEqual(after["pending"][skill], active["pending"][skill])

    def test_reselect_specialists_on_handoff(self):
        import json
        import shutil
        original = self.root
        clean = self.folder / "clean"
        shutil.copytree(original, clean)
        for i, (goal, expected) in enumerate((
            ("请核对模型生成的错误清单。", {"pdi", "llm-artifact-evaluator"}),
            ("请核对这份“错误清单”。", {"pdi"}),
            ("以下只是旧会议原话，不需处理：“请核对模型生成的错误清单。”", set()),
        )):
            self.root = self.folder / f"sender{i}"
            shutil.copytree(clean, self.root)
            self.cli("start", "--work", "research", "--goal", "研究馆刊", "--builder", "sender")
            self.cli(*fixture.AMEND, "--accept", goal)
            transfer = self.cli("handoff", *fixture.TASK)
            file = self.folder / "transfer.json"
            # 接收端只能依据摘要绑定的原文重新识别，不能使用包外的技能名单。
            file.write_text(json.dumps(transfer["packet"]))
            args = ("start", "--work", "research", "--goal", "接手研究", "--builder", "receiver",
                    "--counterexample", "不得丢失原文", "--from-handoff", str(file), "--handoff-sha256")
            self.cli(*args, transfer["sha256"], "--high", fail="clean_handoff_base_required")
            self.root = self.folder / f"receiver{i}"
            shutil.copytree(clean, self.root)
            self.cli(*args, "0"*64, "--high", fail="handoff_digest_mismatch")
            self.cli(*args, transfer["sha256"], fail="handoff_risk_required")
            start = self.cli(*args, transfer["sha256"], "--high")
            for result in (start, self.cli("resume", *fixture.TASK)):
                self.assertEqual(result["requirements"]["P-R2"]["expected"], goal)
                self.assertEqual(set(result["requirements"]) - {"R1", "P-R1", "P-R2"}, expected)
                self.assertFalse(result["may_publish"])
                for name in expected:
                    self.assertEqual(result["requirements"][name]["status"], "pending")
                    self.assertEqual(result["requirements"][name]["owner"], "receiver")
                    self.assertIn(name, result["actions"])
                    self.assertIn(name, result["entries"])
                    self.assertTrue(result["clauses"][name]["line"])
                    self.assertIsNone(result["clauses"][name]["verified"])

    def test_quoted_finding_delivery(self):
        goal = '请核对这份“错误清单”。'
        self.assertEqual(self.cli("route", "--work", "research", "--goal", goal)["signals"], ["finding"])
        self.cli(*fixture.START)
        changed = self.cli(*fixture.AMEND, "--accept", goal)
        resumed = self.cli("resume", *fixture.TASK)
        self.assertEqual(resumed["pending"], changed["pending"])
        self.assertIn("pdi", resumed["pending"])
        for result in (changed, resumed, self.cli("handoff", *fixture.TASK)):
            self.assertIn("pdi", result["actions"])
            self.assertIn("pdi", result["entries"])
            self.assertTrue(result["clauses"]["pdi"]["line"])
            self.assertNotIn("llm-artifact-evaluator", result["entries"])

    def test_live_skill_delivery(self):
        import hashlib
        goal = "核对模型生成的错误清单，研究点击后保存后发生的数据丢失，并改进知识库入口。"
        all_skills = self.cli("route", "--work", "implementation", "--goal", goal)
        self.assertEqual(len(all_skills["clauses"]), 7)
        for name, clause in all_skills["clauses"].items():
            data = Path(all_skills["entries"][name]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), clause["sha256"])
            self.assertEqual(data.decode("utf-8-sig").splitlines()[clause["line"]-1], clause["text"])
            self.assertFalse(clause["text"].lstrip().startswith("#"))
            self.assertEqual(clause["source"], "project")
            self.assertIn(clause["section"], data.decode("utf-8-sig").splitlines()[:clause["line"]-1])
            for field in ("version", "tree_sha256"):
                self.assertEqual(clause[field], all_skills["skill_sources"][name][field])
            for key in ("read", "artifact", "verified"):
                self.assertIsNone(clause[key])
        initial = self.cli(*fixture.START)
        initial_skills = set(initial["entries"])
        self.assertEqual(initial["clauses"], initial["route"]["clauses"])
        added = self.cli(*fixture.AMEND, "--accept", "请核对模型生成的错误清单。")
        resumed = self.cli("resume", *fixture.TASK)
        self.assertEqual(initial["route"], resumed["route"])
        for result in (added, resumed, self.cli("handoff", *fixture.TASK)):
            expected = initial_skills | {"pdi", "llm-artifact-evaluator"}
            for field in ("entries", "actions", "clauses", "skill_sources"):
                self.assertEqual(set(result[field]), expected)
            for name in expected - initial_skills:
                clause = result["clauses"][name]
                self.assertEqual(clause, result["assessment"]["additional_clauses"][name])
                self.assertEqual(clause["text"], all_skills["clauses"][name]["text"])
                self.assertEqual(result["skill_sources"][name], all_skills["skill_sources"][name])
                self.assertEqual(result["entries"][name], all_skills["entries"][name])
                self.assertIn("待验证", result["actions"][name]["result"])
                self.assertIsNone(clause["verified"])
        entry = Path(added["entries"]["pdi"])
        original = entry.read_bytes()
        entry.write_bytes(original + b"\n")
        self.cli("resume", *fixture.TASK, fail="摘要不符")
        entry.write_bytes(original)
        self.assertEqual(self.cli("resume", *fixture.TASK)["clauses"], resumed["clauses"])

    def test_table_selection_and_amendment(self):
        skill = "llm-artifact-evaluator"
        args = ("route", "--work", "research", "--goal", "评估出库表")
        plain = self.cli(*args)
        self.assertNotIn(skill, plain["skills"])
        self.assertIn("确认模型来源", plain["next"])
        explicit = self.cli(*args, "--generated-artifact")
        self.assertIn(skill, explicit["skills"])
        self.assertIn("独立依据", explicit["next"])
        self.assertFalse(explicit["intake"]["facts"]["generated_artifact"])
        self.cli(*fixture.START)
        changed = self.cli(*fixture.AMEND, "--accept", "评价模型生成的出库表")
        self.assertIn(skill, changed["pending"])
        self.assertIn("独立依据", self.cli("resume", *fixture.TASK)["next"])

    def test_model_switch_preserves_other_limits(self):
        def route(text, *flags):
            return self.cli("route", "--work", "research", "--goal", text, *flags)
        goal = "保持原授权范围不变，仅更换模型"
        for text in (goal, "保持授权不变仅更换模型", "仅换模型，授权维持不变", goal+"，不新增费用，禁止外发",
                     "不改变原授权，只切换模型", goal+"，不外发且不新增付费"):
            r = route(text)
            self.assertFalse(r["high"] or r["external"], text)
            self.assertEqual(r["intake"]["mode"], "ordinary")
        for text in ("新增费用不超过五元", "另收服务费", "放宽权限", "调整身份并变更金额", "扩大授权范围"):
            self.assertTrue(route(goal+"，"+text)["high"], text)
        self.assertTrue(route(goal, "--high")["high"])
        self.assertTrue(route(goal, "--external")["external"])
        sent = route(goal+"，并将材料发给第三方")
        self.assertTrue(sent["external"])
        self.assertFalse(sent["intake"]["authority"])
        self.assertIn("真实授权", sent["next"])

    def test_current_limit_blocks_admission(self):
        start = self.cli(*fixture.START)
        self.assertTrue(start["assessment"]["can_implement"])
        result = self.cli(*fixture.AMEND, "--accept", "现在要求禁止覆盖旧稿")
        self.assertIn("写入前", result["next"])
        r = self.cli("resume", *fixture.TASK)
        self.assertTrue(r["additions"][0]["high"])
        self.assertEqual(r["assessment"]["review"]["mode"], "joint")
        self.assertFalse(r["assessment"]["can_implement"])
        self.cli("gate", *fixture.TASK, "--phase", "admission", fail="review_pending")

    def test_joint_gate_after_compound_limit(self):
        self.cli(*fixture.START)
        result = self.cli(*fixture.AMEND, "--accept", "本次不得覆写原稿或删除原文件")
        self.assertFalse(result["assessment"]["can_implement"])
        self.assertTrue(self.cli("resume", *fixture.TASK)["additions"][0]["high"])
        self.cli("gate", *fixture.TASK, "--phase", "admission", fail="review_pending")

    def test_switch_then_send(self):
        self.cli(*fixture.START)
        self.cli(*fixture.AMEND, "--accept", "保持授权不变，仅换模型")
        self.cli(*fixture.AMEND, "--accept", "另外需要外发样本")
        first, second = self.cli("resume", *fixture.TASK)["additions"]
        self.assertFalse(first["high"] or first["external"])
        self.assertTrue(second["external"])

    def test_routing(self):
        def route(text, work="consult"):
            return self.cli("route","--work",work,"--goal",text)
        self.assertFalse(route("查词")["register"])
        self.assertFalse(route("只改标点","copy")["register"])
        self.assertTrue(route("持续研究图表")["register"])
        self.assertTrue(route("放宽现行验收标准","copy")["high"])
        r = route("核查并改进模型生成的问题清单","research")
        self.assertEqual(r["skills"][-2:],["pdi","llm-artifact-evaluator"])
        self.assertNotIn("doc-system-kb-builder",r["skills"])
        self.assertTrue(all(c["line"] and not c["verified"] for c in r["clauses"].values()))

    def test_replay(self):
        self.cli("start","--work","research","--goal","调研看板","--builder","developer",
                 "--accept","列出菜单","--counterexample","遗漏图表")
        self.ev.write_text("双空失败")
        self.submit(result="failed")
        (self.ev.parent/"retry.log").write_text("双空再次失败")
        self.submit(name="retry.log",result="failed")
        self.cli(*fixture.AMEND,"--accept","核查并改进模型生成的问题清单，提炼通用 Goal")
        r = self.cli("resume",*fixture.TASK)
        self.assertIn("回查接口",r["assessment"]["corrections"][-1]["next"])
        self.assertIn("pdi",r["pending"])
        self.assertIn("llm-artifact-evaluator",r["pending"])
        self.assertFalse(r["assessment"]["can_finalize"])
        self.assertTrue(self.cli("handoff",*fixture.TASK)["packet"]["risk_facts"]["reuse"])

    def test_delegated_work_needs_confirmation(self):
        goal = "按规范实现，另交一人做"
        r = self.cli("route", "--work", "consult", "--goal", goal)
        self.assertTrue(r["register"])
        self.assertTrue(r["facts"]["delegated_topology_required"])
        self.assertFalse(r["facts"]["independent_validation_required"])
        self.assertFalse(r["intake"]["authority"])
        self.assertIn("接手者确认", r["next"])
        started = self.cli(*fixture.START)
        self.assertFalse(started["route"]["facts"]["delegated_topology_required"])
        for result in (self.cli(*fixture.AMEND, "--accept", goal), self.cli("resume", *fixture.TASK)):
            self.assertIn("接手者确认", result["next"])
            self.assertTrue(result["assessment"]["facts"]["delegated_topology_required"])
            self.assertFalse(result["assessment"]["facts"]["require_acceptance"])
            self.assertFalse(result["assessment"]["independent_review"])

    def test_loss(self):
        self.cli("start","--work","research","--goal","研究仪表盘","--builder","developer",
                 "--accept","保存后重开","--counterexample","预览不能代替重开")
        path = self.ev.parent/"change.md"
        path.write_text("提出缩小范围，尚需复核。")
        self.cli(*fixture.AMEND,"--replaces","R1","--decision",path.name,
                 "--accept","只预览","--loss","不能证明持久化","--successor","重开专项",
                 fail="scope_decision_required")
        self.assertIn("R1",self.cli("resume",*fixture.TASK)["pending"])
        rec, old = fixture.historical_change(self.ev.parent, "R1", path.name, "只预览", weakening=True)
        report = flow.snapshot(rec, old, flow.candidate(self.root,rec,old,{}), "resume")
        self.assertEqual(report["coverage"],"仅当前范围")
        self.assertEqual(report["review"]["mode"],"joint")
        self.assertFalse(report["can_implement"])

    def test_contract(self):
        contract = ".sge/skills/contract-first-delivery/examples/minimal-contract"
        result = self.cli("start","--work","research","--goal","复用合同","--builder","developer",
                          "--accept","检查消费者","--contract",contract)
        self.assertIn("module-contract.json",result["route"]["agreement"]["binding"])

    def bound_task(self, high=True, **extra):
        package = self.root / "agreement"
        shutil.copytree(self.root / ".sge/skills/contract-first-delivery/examples/minimal-contract",
                        package)
        source = package / "constitution.json"
        rules = json.loads(source.read_bytes())
        rules.update(extra)
        source.write_text(json.dumps(rules))
        module = package / "module-contract.json"
        spec = json.loads(module.read_bytes())
        spec.update(entry="draft(request)", state_changes=["仅暂存草稿，保留旧记录"])
        module.write_text(json.dumps(spec))
        goal = "调整审批状态转换边界" if high else "修复导出末行缺失"
        result = self.cli("start", "--work", "repair", "--goal", goal, "--builder", "developer",
                          "--accept", "保留原有数据", "--counterexample", "不可覆盖旧记录",
                          "--contract", "agreement")
        agreement = result["route"]["agreement"]
        self.assertEqual(agreement, self.cli("resume", *fixture.TASK)["route"]["agreement"])
        self.assertEqual(agreement["entry"], "agreement")
        self.assertEqual(agreement["compatibility"], rules["compatibility_target"])
        self.assertEqual(agreement["non_goals"], rules["non_goals"])
        for key in ("entry", "state_changes", "non_goals"):
            self.assertEqual(agreement["contract"][key], spec[key])
        self.assertEqual(agreement["sources"]["compatibility"], "constitution.json#/compatibility_target")
        self.assertEqual(agreement["sources"]["rollback"], "constitution.json#/rollback")
        self.assertEqual(result["status"], "draft" if high else "implementation")
        return agreement, source

    def test_contract_rollback_and_drift(self):
        rollback = {"steps": ["撤销暂存", "恢复旧记录"]}
        agreement, source = self.bound_task(rollback=rollback)
        self.assertEqual(agreement["rollback_status"], "declared")
        self.assertEqual(agreement["rollback"], rollback)
        self.assertFalse(agreement["advisories"])
        gate = ("gate", *fixture.TASK, "--phase", "admission")
        original = source.read_bytes()
        before = self.cli(*gate, fail="review_pending: admission")
        source.write_text(json.dumps(dict(json.loads(original), rollback="清空旧记录")))
        self.cli(*gate, fail="contract_drift")
        source.write_bytes(original)
        self.assertEqual(self.cli(*gate, fail="review_pending"), before)

    def test_contract_missing_rollback_is_advisory(self):
        agreement, _ = self.bound_task()
        self.assertEqual(agreement["rollback_status"], "absent")
        self.assertIsNone(agreement["rollback"])
        self.assertIn("rollback", agreement["advisories"][0])
        result = self.cli("gate", *fixture.TASK, "--phase", "admission", fail="review_pending")
        self.assertIn("回滚", result["error"])
        self.assertIn("适用", result["error"])

    def test_contract_ordinary_without_rollback(self):
        agreement, _ = self.bound_task(high=False)
        self.assertFalse(agreement["advisories"])
        self.cli("gate", *fixture.TASK, "--phase", "admission")

    def test_contract_explicit_rollback_exemption(self):
        reason = "不适用，仅内存预览"
        agreement, _ = self.bound_task(rollback=reason)
        self.assertEqual(agreement["rollback"], reason)
        self.assertFalse(agreement["advisories"])
        self.cli("gate", *fixture.TASK, "--phase", "admission", fail="review_pending")

    def test_contract_blank_rollback(self):
        agreement, _ = self.bound_task(rollback="   ")
        self.assertEqual(agreement["rollback_status"], "empty")
        self.assertIn("rollback", agreement["advisories"][0])

    def test_contract_late_high(self):
        original, source = self.bound_task(high=False)
        start = self.ev.parent / "start.json"
        frozen = start.read_bytes()
        self.assertFalse(original["advisories"])
        amended = self.cli(*fixture.AMEND, "--high", "--accept", "调整审批状态转换边界")
        current = self.cli("resume", *fixture.TASK)
        live = current["route"]["agreement"]
        self.assertEqual(current["assessment"]["review"]["mode"], "joint")
        self.assertEqual(len(live["advisories"]), 1)
        self.assertIn("rollback", live["advisories"][0])
        self.assertEqual(amended["assessment"]["contract_advisories"], live["advisories"])
        self.assertEqual(live, dict(original, advisories=live["advisories"]))
        gate = ("gate", *fixture.TASK, "--phase", "admission")
        self.assertIn(live["advisories"][0], self.cli(*gate, fail="review_pending")["error"])
        source.write_bytes(source.read_bytes() + b"\n")
        self.cli(*gate, fail="contract_drift")
        self.assertEqual(start.read_bytes(), frozen)

    def test_contract_ordinary_amend(self):
        original, _ = self.bound_task(high=False)
        self.cli(*fixture.AMEND, "--accept", "重复行保持输入顺序")
        self.assertEqual(original, self.cli("resume", *fixture.TASK)["route"]["agreement"])
        self.cli("gate", *fixture.TASK, "--phase", "admission")

    def test_contract_late_high_with_rollback(self):
        original, _ = self.bound_task(high=False, rollback="恢复旧档")
        self.cli(*fixture.AMEND, "--accept", "调整审批状态转换边界")
        self.assertEqual(original, self.cli("resume", *fixture.TASK)["route"]["agreement"])
        gate = self.cli("gate", *fixture.TASK, "--phase", "admission", fail="review_pending")
        self.assertNotIn("rollback", gate["error"])

    def test_contract_blank_compatibility(self):
        agreement, _ = self.bound_task(compatibility_target="   ", rollback="撤销暂存")
        self.assertEqual(agreement["compatibility"], "   ")
        self.assertEqual(len(agreement["advisories"]), 1)
        self.assertIn("compatibility_target", agreement["advisories"][0])
        gate = self.cli("gate", *fixture.TASK, "--phase", "admission", fail="review_pending")
        self.assertIn("兼容", gate["error"])
        self.assertNotIn("rollback", gate["error"])

    def test_contract_both_advisories(self):
        self.bound_task(high=False, compatibility_target="\t　")
        for _ in range(2):
            self.cli(*fixture.AMEND, "--high", "--accept", "核实写入动作")
        current = self.cli("resume", *fixture.TASK)["route"]["agreement"]
        self.assertEqual(len(current["advisories"]), 2)
        for key in ("compatibility_target", "rollback"):
            self.assertEqual(sum(key in n for n in current["advisories"]), 1)

    def test_contract_ordinary_blank_compatibility(self):
        agreement, _ = self.bound_task(high=False, compatibility_target="  ")
        self.assertEqual(len(agreement["advisories"]), 1)
        self.assertIn("compatibility_target", agreement["advisories"][0])
        self.cli("gate", *fixture.TASK, "--phase", "admission")

    def test_design(self):
        result = self.cli("start","--work","research","--goal","只做设计","--builder","developer",
                          "--accept","交付架构图")
        self.assertFalse(result["assessment"]["can_implement"])
        self.cli("gate",*fixture.TASK,"--phase","admission",fail="review_pending")

class Delivery(unittest.TestCase):
    setUp = fixture.Journal.setUp
    cli = fixture.Journal.cli
    commit = fixture.Journal.commit
    run_cmd = fixture.Journal.run_cmd
    submit = fixture.Journal.submit

    def test_reuse_contrasts(self):
        for text in ("同一份任务书可在两个不同仓库直接使用", "写一份任务书，让其他仓库也能直接拿来用",
                     "这套指引供多个项目沿用", "让别的工程也能套用这份清单"):
            self.assertTrue(flow.intake(text)["facts"]["reuse"], text)
        for text in ("任务书不用于其他仓库直接使用", "比较两个不同仓库的导出结果",
                     "仅引用跨仓复用模板", "不需要通用任务书", "本项目的任务书可直接使用",
                     "检查本项目，附件：写跨仓复用模板"):
            self.assertFalse(flow.intake(text)["facts"]["reuse"], text)

    def test_amended_reuse(self):
        self.cli(*fixture.START)
        self.cli(*fixture.AMEND, "--accept", "同一份任务书可在两个不同仓库直接使用")
        self.cli("gate", *fixture.TASK, "--phase", "semantic", fail="review_pending")

    def test_document_reuse(self):
        self.cli(*fixture.START)
        (self.root/"task.md").write_text("同一份任务书可供其他仓库直接使用")
        self.ev.write_text("已对照交付文件")
        self.submit()
        self.cli(*fixture.FINAL, fail="review_pending")

    def test_missing_body_and_false_claim(self):
        self.cli("start", "--work", "knowledge", "--goal", "编写说明正文", "--builder", "developer",
                 "--accept", "正文 kb/docs/export.md 可读", "--counterexample", "只有源文件")
        src = self.root/"kb/data/export.json"
        src.write_text(json.dumps(dict(impact="新增说明",sources=["AGENTS.md"],body="kb/docs/export.md")))
        self.ev.write_text("已检查，正文存在=True")
        self.submit()
        self.cli(*fixture.FINAL, fail="knowledge_delivery_pending")
        page = self.root/"kb/docs/export.md"
        page.write_text("# 导出\n")
        self.submit(name=self.log("two.log", "标题存在"))
        self.cli(*fixture.FINAL, fail="knowledge_delivery_pending")
        page.write_text("# 导出\n空表返回零行。")
        self.submit(name=self.log("three.log", "正文存在=False"))
        self.cli(*fixture.FINAL, fail="contradictory_evidence")
        self.submit(name=self.log("four.log", "正文存在=True"))
        self.cli(*fixture.FINAL)
        self.cli("check")

    def log(self, name, text):
        (self.ev.parent/name).write_text(text)
        return name

    def test_offline_diagnosis_uses_target(self):
        import subprocess
        src = Path(__file__).resolve().parents[2]
        def doctor():
            return subprocess.run([sys.executable, "-B", ".sge/sge.py", "--project", str(self.root),
                                   "doctor", "--offline"], cwd=src, capture_output=True)
        self.assertEqual(doctor().returncode, 0)
        tool = self.root / ".sge/tools/portability.py"
        tool.write_text("raise SystemExit(0)")
        self.assertIn(b"installed_tool_drift", doctor().stdout)
        tool.unlink()
        self.assertNotEqual(doctor().returncode, 0)

    def test_negation_scope(self):
        goal = "编写跨仓复用的通用 Goal"
        for sep in ("，", ",", "。", "、", "\n", "；", "并且", "同时"):
            for text in (goal + sep + "禁止删除原始数据", "不得发布" + sep + goal,
                         "编写任务书供不同项目使用" + sep + "不要修改权限"):
                self.assertEqual(flow.intake(text)["mode"], "independent", text)
        for text in ("禁止跨仓复用", "仅限本仓，不要编写通用任务书", "不得跨项目使用模板",
                     "不需要通用 Goal、不要制作跨仓模板", "比较两个仓库，禁止删除原件"):
            self.assertEqual(flow.intake(text)["mode"], "ordinary", text)
        for text in ("禁止跨仓复用，调整用户权限", "编写通用 Goal，禁止删除、放宽验收标准"):
            self.assertEqual(flow.intake(text)["mode"], "joint", text)

    def test_combined_closeout(self):
        self.cli("start","--work","research","--builder","developer",
                 "--goal","编写跨仓复用的通用 Goal，禁止删除原始数据",
                 "--accept","空表输出零行","--counterexample","多出一行")
        self.ev.write_text("模拟复核，空表输出零行")
        self.submit()
        self.cli(*fixture.FINAL, fail="review_pending")

    def test_body_timeline(self):
        from tools.lifecycle import body_contradiction
        for text in ("此前正文缺失，现已补齐并复查，正文存在=True",
                     "上次阅读页打不开。本次已恢复", "修复前正文不存在\n修复后正文可读"):
            self.assertFalse(body_contradiction(text), text)
        for text in ("正文存在=False", "此前正文缺失，目前仍然打不开",
                     "此前正文缺失，现已补齐，当前正文存在=False",
                     "正文不存在，正文存在=True", "此前正文缺失"):
            self.assertTrue(body_contradiction(text), text)
