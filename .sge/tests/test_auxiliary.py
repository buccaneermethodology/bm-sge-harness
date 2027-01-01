"""只用临时技能目录，不访问用户安装。"""
import unittest
import test_lifecycle as fixture

ID = ("--id","S-001")
AUX = "--auxiliary-skill"
BASE = ("start","--work","research","--builder","writer","--goal","整理说明",
        "--accept","记录要点","--counterexample","遗漏限制")
USE = ("record", *ID, "--item","R1","--entry","阅读","--input","材料","--observed","核对要点",
       "--evidence","test.log","--outcome","passed","--used-skill","example-note",
       "--skill-stage","整理","--skill-purpose","记录限制")


class Auxiliary(unittest.TestCase):
    cli = fixture.Lifecycle.cli
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit

    def setUp(self):
        fixture.Lifecycle.setUp(self)
        self.base = self.folder/"library"
        self.env["AGENT_SKILLS_ROOT"] = str(self.base)
        for name in ("example-note","other"):
            path = self.base/name
            path.mkdir(parents=True)
            (path/"SKILL.md").write_text(f"---\nname: {name}\n---\n整理方法\n")
        self.note = self.base/"example-note"
        (self.note/"VERSION").write_text("1.2.3")
        (self.note/"scripts").mkdir()
        (self.note/"scripts"/"run.py").write_text("raise SystemExit('不应执行')")

    def test_separate_and_replay(self):
        lock = self.root/".sge/skills.lock.json"
        before = lock.read_bytes()
        self.cli("route","--work","research","--global-skill","example-note",fail="未知")
        result = self.cli(*BASE,AUX,"example-note",AUX,"other")
        self.assertNotIn("example-note", result["skill_sources"])
        self.assertEqual(result["auxiliary_skills"]["example-note"]["version"], "1.2.3")
        self.assertEqual(result["auxiliary_skills"]["other"]["version"], "unknown")
        self.assertEqual(result["auxiliary_uses"], [])
        self.assertNotIn(str(self.base), (self.ev.parent/"start.json").read_text())
        self.ev.write_text("保留所有限制")
        self.cli(*USE,"--skill-effect","找到一项限制")
        self.note.rename(self.base/"removed")
        self.cli("resume",*ID,AUX,"example-note",fail="缺失")
        self.cli("finish",*ID)
        state = self.cli("resume",*ID)
        self.assertEqual(len(state["auxiliary_uses"]),1)
        hint = state["testing_hint"]["auxiliary"]
        self.assertEqual(hint["unreported"], ["other"])
        self.assertEqual(hint["reported"], ["example-note"])
        self.assertEqual(hint["invocation"], "unknown")
        close = (self.ev.parent/"Closeout.md").read_text()
        for value in ("已选择，尚无使用记录","找到一项限制","记录限制","test.log","1.2.3"):
            self.assertIn(value,close)
        self.assertEqual(before,lock.read_bytes())
        self.cli("check")
        self.ev.write_text("证据变化")
        self.cli("resume",*ID,fail="evidence_drift")

    def test_drift_and_unselected(self):
        self.cli(*BASE,AUX,"example-note")
        self.ev.write_text("验证记录")
        self.cli(*USE[:-6],"--used-skill","other",*USE[-4:],fail="未选择")
        self.cli(*USE,"--used-skill","other",fail="只能声明一次")
        self.cli(*USE[:-2],fail="同时指明")
        (self.note/"scripts"/"run.py").write_text("changed")
        self.cli(*USE,fail="已变化")
        self.assertFalse(self.cli("resume",*ID)["auxiliary_uses"])
        self.cli(*USE[:-6])
        self.cli("finish",*ID)
        self.assertIn("尚无使用记录",(self.ev.parent/"Closeout.md").read_text())

    def test_invalid_sources(self):
        for name in ("../other","/tmp","pdi","review-heuristics","missing","Example"):
            self.cli(*BASE,AUX,name,fail="辅助技能")
        self.cli(*BASE,AUX,"other",AUX,"other",fail="重复")
        self.env["CI"]="true"
        self.cli(*BASE,AUX,"other",fail="auxiliary_requires_local_task")
        del self.env["CI"]
        (self.note/"SKILL.md").write_text("---\nname: other\n---\n错误身份")
        self.cli(*BASE,AUX,"example-note",fail="名称不符")
        for duplicate in ("name: wrong", "name:", '"name": other', "name: 'example-note'"):
            (self.note/"SKILL.md").write_text(
                '---\nname: example-note\ndescription: "before---after"\n'+duplicate+'\n---\n正文')
            self.cli(*BASE,AUX,"example-note",fail="名称不符")
        (self.note/"SKILL.md").write_text('---\nname: "example-note"\ndescription: before---after\n---\n正文')
        self.cli("route","--work","research",AUX,"example-note")
        (self.note/"link").symlink_to(self.ev)
        self.cli(*BASE,AUX,"example-note",fail="链接")

    def test_direct_goal_and_reminder(self):
        goal = "请使用 Example-Note 技能整理报告"
        result = self.cli(*BASE[:6], goal, *BASE[7:])
        self.assertEqual(result["testing_hint"]["auxiliary"]["unreported"], ["example-note"])
        test = ("testing","--facts","tracked","claim","--task","S-001")
        self.assertEqual(self.cli(*test)["auxiliary"]["unreported"], ["example-note"])
        self.ev.write_text("摘要")
        self.cli(*USE)
        self.assertEqual(self.cli(*test)["auxiliary"]["reported"], ["example-note"])
        self.assertEqual(self.cli(*test)["auxiliary"]["unreported"], [])

    def test_direct_language(self):
        route = ("route","--work","research","--goal")
        for goal in ("讨论如何使用 BM-ISP", "请勿使用 BM-ISP", "请使用 BM-ISP 吗？",
                     "如果可用就用 BM-ISP", "使用 BM-ISP，然后不要用了",
                     "“使用 BM-ISP”", "请使用 BM-ISP/other", "用 Python 处理文档", "使用 BM-ISP 技能的示例", "使用 BM-ISP，改成别的",
                     "使用 BM-ISP 的优缺点", "使用 BM-ISP 的风险分析", "请使用全局 Python 解释器"):
            self.assertNotIn("auxiliary_skills", self.cli(*route,goal))
        for text in ("请使用 BM-ISP 技能整理报告","请使用 BM-ISP 整理，禁止外发",
                     "请使用 BM-ISP 整理，不要泄露隐私"):
            self.cli(*route,text,fail="缺失")
        self.cli(*route,"用全局 review-heuristics 技能审查",fail="review_requires_project_lock")
        self.cli(*route,"请使用全局 dashboard-governance 技能",fail="全局技能不存在")
        import shutil
        name = "dashboard-governance"
        shutil.copytree(self.root/".sge/skills"/name, self.base/name)
        self.assertEqual(self.cli(*route,"请使用全局 dashboard-governance 技能")["skill_sources"][name]["source"],"global")
        self.assertEqual(self.cli(*route,"请使用 dashboard-governance 技能")["skill_sources"][name]["source"],"project")
        names = self.cli(*route,"调用 example-note 和 other 技能",AUX,"other")
        self.assertEqual(sorted(names["auxiliary_skills"]),["example-note","other"])
