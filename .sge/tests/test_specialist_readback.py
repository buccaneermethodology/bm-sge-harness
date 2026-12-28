"""专项接手只读说明与同次读回一致性，所有写入限无远端临时项目。"""
import hashlib
import json
import subprocess
import sys
import unittest

import test_lifecycle as fixture

ID = ("--id", "S-001")
MODEL = "llm-artifact-evaluator"


class Handoff(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    cli = fixture.Lifecycle.cli
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit

    def begin(self, *signals):
        self.cli("start", "--work", "research", "--builder", "reviewer", "--goal", "按表格统计",
                 "--accept", "列总数", "--counterexample", "不可遗漏", *signals)

    def submit(self, key):
        name = key + ".txt"
        (self.ev.parent / name).write_text("临时演练记录 " + key)
        return self.cli("record", *ID, "--item", key, "--outcome", "passed", "--entry", "演练",
                        "--input", "三条", "--observed", "核对三条", "--evidence", name)

    def files(self):
        return {p:p.read_bytes() for p in (self.root/"Dashboard").rglob("*") if p.is_file()}

    def empty(self, *keys):
        files = self.files()
        d = self.cli("handoff", *ID, fail="no_pending_requirements")
        self.assertEqual(files, self.files())
        self.assertFalse(d["may_publish"])
        self.assertNotIn("packet", d)
        self.assertNotIn("sha256", d)
        self.assertIn("未生成交接包", d["handoff_note"])
        self.assertIn("resume --id S-001", d["handoff_note"])
        info = d["handoff_details"]
        resume = self.cli("resume", *ID)
        self.assertEqual(info, resume["handoff_details"])
        self.assertEqual({r["item"] for r in info["specialists"]},set(keys))
        for r in info["specialists"]:
            self.assertTrue(r["origins"] and r["next"] and r["source"])
            self.assertEqual(r["owner"], "reviewer")
            self.assertEqual(r["status"], "pending")
        if keys:
            self.assertFalse(resume["boundary"]["can_finish"])
        return info

    def test_finding(self):
        self.begin("--finding")
        self.submit("R1")
        self.assertEqual(self.empty("pdi")["specialists"][0]["origins"][0]["kind"], "start")

    def test_model(self):
        self.begin("--generated-artifact")
        self.submit("R1")
        self.empty(MODEL)

    def test_mixed_and_split(self):
        self.begin()
        for part in ("保留原样","逐条核实"):
            self.cli("amend",*ID,"--original","请核对模型生成的错误清单。","--source","第4轮",
                     "--because","留原稿","--counterexample","不重复计","--accept",part)
        transfer = self.cli("handoff",*ID)
        packet = transfer["packet"]
        self.assertEqual(set(packet["pending"]), {"R1","R2","R3"})
        self.assertNotIn("handoff_details",packet)
        raw = (json.dumps(packet,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
        self.assertEqual(hashlib.sha256(raw).hexdigest(),transfer["sha256"])
        original = self.folder/"packet.json"
        original.write_text(json.dumps(transfer))
        args = ["start","--work","research","--builder","other","--goal","换区对照",
                "--accept","保留旧约","--counterexample","不许漏项","--from-handoff",
                str(original),"--high","--handoff-sha256"]
        self.cli(*args,"0"*64,fail="handoff_digest_mismatch")
        (self.root/"other.txt").write_text("另一区间")
        self.cli(*args,transfer["sha256"],fail="clean_handoff_base_required")
        (self.root/"other.txt").unlink()
        for key in ["R1","R2","R3"]:
            self.submit(key)
        self.cli("note",*ID,"--owner","next-reader","--next","保留原号接手说明")
        info = self.empty("pdi",MODEL)
        self.assertEqual(info["note_owner"],"next-reader")
        for r in info["specialists"]:
            self.assertEqual([e["items"] for e in r["origins"]],[["R2"],["R3"]])
        self.submit("pdi")
        self.empty(MODEL)
        self.submit(MODEL)
        self.empty()

    def test_busy_after_read(self):
        self.begin("--finding")
        self.submit("R1")
        code = """
import sys,runpy,pathlib
sys.path.insert(0,'.sge')
from tools import journal
original = journal.packet
def race(*args):
    pathlib.Path('Dashboard/.session-lock').mkdir()
    return original(*args)
journal.packet = race
runpy.run_path('.sge/sge.py',run_name='__main__')
"""
        p = subprocess.run([sys.executable,"-I","-B","-c",code,"handoff",*ID],
                           cwd=self.root,env=self.env,capture_output=True)
        self.assertEqual(p.returncode,1)
        d = json.loads(p.stdout)
        self.assertEqual(d["error"],"registry_changed")
        self.assertNotIn("handoff_details",d)
        self.assertNotIn("handoff_note",d)
        self.assertNotIn("current_scope",d)
        self.cli("handoff",*ID,fail="registry_busy")

    def test_finished_and_drift(self):
        self.begin()
        self.submit("R1")
        self.empty()
        self.cli("finish",*ID)
        self.cli("handoff",*ID,fail="inactive_task")
        (self.ev.parent/"R1.txt").write_text("改写演练证据")
        d = self.cli("handoff",*ID,fail="evidence_drift")
        self.assertNotIn("handoff_details",d)

    def test_both_limits(self):
        from test_fact_review import Facts
        a, b = "S-001", "S-002"
        for n in (1,2):
            self.cli("start","--work","research","--builder","reviewer","--source","同一本台账",
                     "--goal","台账核实第%d组" % n,"--accept","核对台账","--counterexample","不得漏记",
                     *(["--finding","--generated-artifact"] if n == 2 else []))
        old = dict(field="41/日期",version="初版",basis="台账初版相同字段")
        head = Facts.save(self,a,"原件",old)["head"]
        Facts.save(self,b,"原件",old)
        bad = Facts.save(self,a,"已核错误",dict(old,change=dict(prior=head,to="改正")), "failed")["head"]
        Facts.save(self,a,"已核正",dict(old,version="改正",retests=[bad]))
        def details():
            return self.cli("handoff","--id",b,fail="no_pending_requirements")["handoff_details"]
        info = details()
        self.assertEqual(info["fact_waiting"],[b+"/R1"])
        self.assertEqual({s["item"] for s in info["specialists"]},{"pdi",MODEL})
        Facts.save(self,b,"查因证据",None,item="pdi")
        self.assertEqual(details()["fact_waiting"],[b+"/R1"])
        failed = Facts.save(self,b,"旧证失效",dict(old,respond=[bad]),"failed")["head"]
        Facts.save(self,b,"重新复验",dict(old,version="改正",retests=[failed]))
        info = details()
        self.assertFalse(info["fact_waiting"])
        self.assertEqual([x["item"] for x in info["specialists"]],[MODEL])
        self.cli("finish","--id",b,fail="unresolved_requirements")
        Facts.save(self,b,"评价记录",None,item=MODEL)
        self.cli("gate","--id",b,"--phase","acceptance")
        self.cli("finish","--id",b)
        self.cli("finish","--id",a)
        self.cli("check")
