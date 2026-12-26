"""在临时仓库创建两次提交并独立克隆，不依赖宿主历史或网络。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import candidate_audit as audit


class Audit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # 浅检出和解压包不保证有父提交。两个接收目录要来自同一段真实历史。
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.source = Path(tmp.name).resolve() / "source"
        self.source.mkdir()
        self.root = self.source
        self.git("init", "-q", "--template=")
        for text in ("初稿", "定稿"):
            (self.source / "README.md").write_text(text, encoding="utf-8")
            self.git("add", "--", "README.md")
            self.git("-c", "user.name=Tester", "-c", "user.email=test@example.invalid",
                     "commit", "-qm", text)
        self.root = self.source.parent / "first"
        self.clone(self.root)
        self.base = self.git("rev-parse", "HEAD^")
        (self.root / "new").write_text("第一版")
        self.req = {"R1": ["new"], "R2": ["README.md"]}
        self.snapshot = audit.capture(self.root, self.base, self.req)
        self.assertEqual(self.snapshot["committed"], ["README.md"])
        self.ctx = {"version": 1, "candidate": self.snapshot, "requirements": self.req,
                    "receiver": "reader", "builder": "writer", "reviewer": "reader",
                    "goal": "验证新版本", "entry": "new", "expected": {"R1": "第一版", "R2": "文档"},
                    "writable": ["new", "README.md"], "failures": [], "untested": [],
                    "authority": "A1", "dependencies": "D1", "evidence": "E1"}
        self.ctx["receipt"] = audit.receive(self.root, self.ctx)

    def clone(self, dest):
        subprocess.run(["git", "clone", "-q", "--local", "--no-hardlinks",
                        str(self.source), str(dest)], check=True, env=self.env,
                       capture_output=True)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args],
                                       env=self.env).decode().strip()

    def result(self):
        return audit.evaluate(self.ctx, root=self.root)

    def test_wrong_tree(self):
        self.assertEqual(self.result()["status"], "pass")
        self.root = self.root.parent / "second"
        self.clone(self.root)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.snapshot["head"])
        self.assertEqual(self.result()["status"], "fail")
        (self.root / "new").write_text("第一版")
        self.assertEqual(self.result()["status"], "fail")

    def test_scopes(self):
        p = self.root / "README.md"
        p.write_text("暂存")
        self.git("add", "--", "README.md")
        p.write_text("现态")
        r = self.result()
        self.assertEqual(r["affected"], ["R2"])
        s = r["actual"]
        self.assertIn("README.md", s["staged"])
        self.assertIn("README.md", s["worktree"])
        self.assertIn("new", s["untracked"])
        self.assertTrue(s["committed"])
        self.assertEqual(s["remote"], "unknown")
        p.unlink()
        self.assertEqual(self.result()["status"], "fail")

    def test_receipt(self):
        self.ctx.pop("receipt")
        self.assertEqual(self.result()["status"], "unknown")
        self.ctx["receiver"] = "writer"
        self.ctx["reviewer"] = "writer"
        self.ctx["receipt"] = audit.receive(self.root, self.ctx)
        self.assertFalse(self.result()["independent"])
        self.ctx["authority"] = "A2"
        self.assertEqual(self.result()["affected"], ["R1", "R2"])

    def test_absent_required_file(self):
        self.req["R2"].append("missing")
        self.ctx["candidate"] = audit.capture(self.root, self.base, self.req)
        with self.assertRaises(ValueError):
            audit.receive(self.root, self.ctx)

    def test_new(self):
        (self.root / "new").rename(self.root / "other")
        self.assertEqual(self.result()["affected"], ["R1", "R2"])
        self.assertIn("other", self.result()["outside"])

    def test_replacement(self):
        (self.root / "new").write_text("第二版")
        self.assertEqual(self.result()["affected"], ["R1"])
        with self.assertRaises(ValueError):
            audit.receive(self.root, self.ctx)
        self.ctx["version"] = 2
        self.assertEqual(self.result()["status"], "unknown")

    def test_scope_report(self):
        old = {"S1": {"status": "todo"}}
        rows = dict(old, S2={"status": "paused"}, S3={"status": "cancelled"})
        s = dict(self.snapshot, staged=["Dashboard/Sessions.md"])
        r = audit.scope_report(s, old, rows, {"new": ["S3"]}, {}, s["head"])
        self.assertEqual(r["findings"], [["S2", "保留暂停"], ["S3", "取消缺决定"]])
        self.assertEqual(r["scopes"]["remote"], "pass")
        self.assertEqual(r["scopes"]["staged"][0]["tasks"], ["S2", "S3"])
        self.assertEqual(r["scopes"]["worktree"][0]["reason"], "关联改动尚未核结")
        rows["S3"]["decision"] = "D"
        r = audit.scope_report(s, old, rows, {}, {"S3": "D"})
        self.assertEqual(r["findings"], [["S2", "保留暂停"]])


class History(unittest.TestCase):
    def test_evolution(self):
        before = {"289": "a", "1.json": "b", "2.json": "c"}
        after = {"新名": "a", "1.json": "d", "2.json": "e"}
        events = [dict(old=a, new=b, before=c, after=d, task="S1", basis=str(i))
                  for i, (a,b,c,d) in enumerate([
                      ("289","新名","a","a"), ("1.json","1.json","b","f"),
                      ("1.json","1.json","f","d"), ("2.json","2.json","c","e")])]
        decisions = {e["basis"]: e for e in events}
        self.assertEqual(audit.evolution(before, after, events, decisions)["steps"], 4)
        for bad in [events[1:], events[:1]+events[2:], events+[dict(events[0],new=None)],
                    events+[dict(events[0],task="S2",old="新名",new="other",basis="4")]]:
            with self.assertRaises((KeyError, ValueError)):
                audit.evolution(before, after, bad, dict(decisions, **{"4":bad[-1]}))
        with self.assertRaises(ValueError):
            audit.evolution(before, dict(after, 新名="x"), events, decisions)

    def test_attempts(self):
        attempts = [dict(id=i, time="2026-12-26T00:00:00Z", version="v1" if i==1 else "v2",
                         input="私有输入", entry="私有入口", access="内部", result=r,
                         previous=i-1 if i>1 else None, detail="敏感字段")
                    for i,r in enumerate(["失败","修复","复验通过"],1)]
        out = audit.public_log(attempts)
        self.assertEqual(out[0]["result"], "失败")
        self.assertNotIn("私有", json.dumps(out, ensure_ascii=False))
        for bad in [[], attempts[1:], attempts[:2]+[dict(attempts[-1],input="其他")]]:
            with self.assertRaises(ValueError):
                audit.public_log(bad)

    def test_join(self):
        parts = [dict(writable=["a"], inputs={}, outputs={"path":"str"}),
                 dict(writable=["b"], inputs={"name":"str"}, outputs={})]
        self.assertEqual(audit.join(parts[:1], None), "not_applicable")
        self.assertEqual(audit.join(parts, None), "fail")
        parts[1]["inputs"] = {"path":"str"}
        self.assertEqual(audit.join(parts, None), "unknown")
        receipt = dict(parts=audit._digest(parts), entry="组合", passed=True)
        self.assertEqual(audit.join(parts, receipt), "pass")
        parts[1]["writable"] = ["a/nested"]
        self.assertEqual(audit.join(parts, receipt), "fail")

    def test_missing_history(self):
        with self.assertRaises(ValueError):
            audit.evolution({}, {}, [], {})
