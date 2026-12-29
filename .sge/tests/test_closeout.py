"""收尾页按同一回执重建，保留旧版及相互冲突的事实。"""
import sys
import unittest
import test_journal as fixture

sys.path.insert(0, str(fixture.fixture.ROOT / ".sge"))
from tools import closeout, journal
from tools.common import load, digest, encoded


class Closeout(unittest.TestCase):
    setUp = fixture.Journal.setUp
    cli = fixture.Journal.cli
    commit = fixture.Journal.commit
    run_cmd = fixture.Journal.run_cmd
    batch = fixture.Journal.batch
    submit = fixture.Journal.submit

    def test_real_retest(self):
        self.cli(*fixture.START)
        self.ev.write_text("首轮比对缺文件")
        self.submit(result="failed")
        (self.batch / "补核.log").write_text("再次比对已齐")
        self.submit(name="补核.log")
        self.cli(*fixture.FINAL)
        self.cli("check")
        page = (self.batch / "Closeout.md").read_text()
        self.assertIn("同项同输入复验", page)
        self.assertIn("test.log", page)
        self.assertIn("补核.log", page)
        self.assertIn("events/000002.json", page)
        self.assertIn("含 1 次失败", page)

    def test_projection_and_legacy(self):
        self.cli(*fixture.START)
        self.ev.write_text("快照只核对两个文件")
        self.submit()
        self.cli(*fixture.FINAL)
        self.cli("check")
        rec = load(self.batch / "start.json")
        final = load(self.batch / "completion.json")
        state = journal.read(self.batch, rec, final=True)
        content = (self.batch / "Progress.md").read_text()
        for phrase in ("收尾差异", "依据", "原始依据", "分工理由", "未更新的具体理由未知",
                       "本页建议不启动工作", "产品能否使用", "test.log", "原始范围核对"):
            self.assertIn(phrase, content)
        self.assertLess(content.index("## 收尾结论"), content.index("## 未知与下一步"))
        self.assertEqual(final.pop("closeout_version"), 2)
        old = journal.pages(rec,state,final)["README.md"].decode()
        self.assertIn("## 收尾与结论边界", old)
        self.assertIn("仅覆盖列出的结果。此处不声明独立验收或业务批准。", old)
        self.assertNotIn("## 未知与下一步", old)
        self.assertNotIn("closeout_version", final)


class Details(unittest.TestCase):
    def test_retry_needs_same_input(self):
        case = dict(kind="record", item="R1", entry="命令", input="甲", outcome="failed")
        result = dict(case, outcome="passed", candidate=digest(encoded({})))
        lines = closeout.turns([case, dict(result,input="乙"), result], ["首败","异例","同例"], {"candidate":{}})
        joined = "\n".join(lines)
        self.assertIn("首败",joined)
        self.assertNotIn("异例",joined)
        self.assertIn("同例 · 同项同输入复验",joined)

    def test_review_is_not_acceptance(self):
        p = dict(kind="review", actor="甲", phase="semantic", candidate={"revision":"旧"},
                 verdict="block", issue="限制一", opinion="缺对照 | [危险](url)")
        e = dict(kind="observe", payload=p, evidence="原件.json", verified=False)
        reply = dict(e, payload=dict(p,kind="reply",actor="乙",change="补入对照"))
        lines = closeout.reviews({"builder":"乙"}, {"events":[e,reply]},
                                 {"assessment":{"candidate":{"revision":"新"}}},journal.link)
        joined = "\n".join(lines)
        for phrase in ("来源未独立核实","对象不同或未知","限制一","补入对照","答复后","%E5%8E%9F"):
            self.assertIn(phrase,joined)
        self.assertNotIn("[危险]",joined)

    def test_segment_and_two_observations(self):
        seg = dict(source_id="原件甲", locator="第十页", disposition="required", reason="承诺", assertion_ids=["A"])
        b = dict(bindings={"A":"v1"}, results={"A":{"expected":"保留","status":"passed"}},
                 evidence_index={"a":["A","初.log","行1","fail"],"b":["A","终.log","行2","pass"]})
        lines = closeout.coverage({"accept":"保留","intent":{"segments":[seg]}},
                                  {"events":[],"items":{},"boundary":b},journal.link,{}, {})
        for phrase in ("第十页","保留","初.log","终.log","历史观察"):
            self.assertIn(phrase, "\n".join(lines))
