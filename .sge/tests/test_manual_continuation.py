"""只在独立临时仓中提供受信宿主和人工登记的对照。"""
import json
import subprocess
import sys
import unittest
import test_lifecycle as fixture

sys.path.insert(0, str(fixture.ROOT/".sge"))
from tools import verification as v
from tools.common import digest, encoded

SID = ("--id","S-001")
MANUAL = ("continue",*SID,"--manual","--actor","worker")


class Manual(unittest.TestCase):
    run_cmd = fixture.Lifecycle.run_cmd
    cli = fixture.Lifecycle.cli
    commit = fixture.Lifecycle.commit

    def setUp(self):
        fixture.Lifecycle.setUp(self)
        self.table = self.root/"Dashboard/Sessions.md"
        self.folder1 = self.ev.parent
        self.folder1.mkdir(parents=True)
        self.row = ["S-001","BI-001","核对清单","doing","[原件](Artifacts/Goal-S-001/README.md)",
                    "数量与内容符合","等待核对","前次未核完"]
        self.table.write_text(self.table.read_text()+"| "+" | ".join(self.row)+" |\n")
        self.page = self.folder1/"README.md"
        self.page.write_text("最初登记，清单核对")
        (self.folder1/"handoff.txt").write_text("已移交核对者")
        refs = {p.relative_to(self.root).as_posix():digest(p.read_bytes()) for p in
                (self.page,self.folder1/"handoff.txt")}
        first = self.row.copy()
        first[3] = "todo"
        doc = dict(independent=True, actor="peer", origin="原保管人", goal=self.row[2], repo="sample",
                   task="S-001", references=refs, files=v.inventory(self.folder1),
                   criteria=[self.row[5]],handoff="交接单",subject="清单第七版", counterexample="遗漏末项",
                   versions=[dict(row=r,source=k,sha256=refs[k]) for r,k in zip((first,self.row),refs)])
        self.host = dict(version=1, tree=v.tree_id(self.root), repo="sample", generation="first",
                         anchor=self.run_cmd("git","rev-parse","HEAD").decode().strip(),manual={"S-001":doc})
        self.path = self.folder/"trusted.json"
        self.env["SGE_COMPAT_LEDGER"] = str(self.path)
        self.save()

    def save(self):
        self.path.write_bytes(encoded(self.host))

    def approve(self):
        before = v.inventory(self.root/"Dashboard")
        token = self.cli(*MANUAL,"--preview")["preview_id"]
        self.assertEqual(before,v.inventory(self.root/"Dashboard"))
        self.host["approvals"] = {token:dict(actor="peer",independent=True,origin="本次核准",
                                      receiver="worker",approved=True,operation="continue")}
        self.save()
        return (*MANUAL,"--apply",token)

    def test_A1_A5_A6_same_number(self):
        content = self.page.read_bytes()
        self.cli("finish",*SID,fail="no_machine_start")
        result = self.cli(*self.approve())
        self.assertIsNone(result["historical_start"])
        self.assertFalse(list(self.folder1.rglob("start.json")))
        self.assertEqual(content,self.page.read_bytes())
        self.cli("finish",*SID,fail="unresolved_requirements")
        self.ev = self.folder1/"manual/test.log"
        self.ev.write_text("实测十项完整相符")
        fixture.Lifecycle.capture(self)
        self.cli("finish",*SID,fail="manual_acceptance_required")
        key = self.cli("resume",*SID)["continuation"]["review_id"]
        self.host["acceptance"] = {key:dict(actor="independent",origin="独立复核",independent=True,
                                   verified=True,subject="清单第七版",items=["R1"],unresolved=[],evidence="逐行比对")}
        self.save()
        self.assertEqual("done",self.cli("finish",*SID)["status"])
        self.assertEqual(self.cli("resume",*SID)["state"],"done")
        self.cli("overview")
        self.cli("check")
        self.cli("check","--base","HEAD")
        self.ev.write_text("内容已有变化")
        for args in [("resume",*SID),("check",),("check","--base","HEAD")]:
            self.cli(*args,fail="evidence_drift")
        self.assertIn("S-001",self.cli("overview",fail="errors")["errors"])

    def test_A2_reject_self_report(self):
        before = self.path.read_bytes()
        for key,value in [("repo","wrong"),("goal","其他"),("criteria",[]),("actor","worker"),("references",{})]:
            with self.subTest(key=key):
                self.host=json.loads(before)
                self.host["manual"]["S-001"][key]=value
                self.save()
                self.cli(*MANUAL,"--preview",fail="blocked")
        self.path.unlink()
        self.cli(*MANUAL,"--preview",fail="trusted_ledger_required")

    def test_A4_C2_stale_preview(self):
        apply = self.approve()
        self.src.write_text("变更")
        self.cli(*apply,fail="manual_preview_changed")
        self.src.unlink()
        self.host["generation"]="second"
        self.save()
        self.cli(*apply,fail="manual_preview_changed")
        self.page.write_text("替换原件")
        self.cli(*apply,fail="manual_reference_drift")

    def test_A4_race(self):
        args=self.approve()
        jobs=[subprocess.Popen([sys.executable,".sge/sge.py",*args], cwd=self.root,env=self.env,
                               stdout=subprocess.PIPE) for _ in range(2)]
        outcomes=[json.loads(p.communicate()[0])["status"] for p in jobs]
        self.assertEqual(sorted(outcomes),["blocked","continued"])
        self.assertEqual(len(list(self.folder1.rglob("accession.json"))),1)

    def test_A5_no_import(self):
        self.src.write_text("旧差异")
        self.assertIn("app.py",self.cli(*self.approve())["prior_unclaimed"])
        self.src.write_text("未授权变化")
        self.cli("finish",*SID,fail="manual_candidate_drift")

    def test_A4_interrupt_recovery(self):
        args = self.approve()
        before = v.inventory(self.root/"Dashboard")
        injected = """import runpy,sys
sys.path.insert(0,'.sge')
from tools import manual_continuation as op
put = op._put
def cut(path,value):
    if path.name=='Sessions.md':
        raise OSError('interrupted')
    put(path,value)
op._put=cut
runpy.run_path('.sge/sge.py',run_name='__main__')
"""
        result = subprocess.run([sys.executable,"-B","-c",injected,*args],
                                env=self.env,cwd=self.root,capture_output=True)
        self.assertIn(b"interrupted", result.stdout)
        self.cli("resume",*SID,fail="manual_recovery_required")
        intent = self.root/"Dashboard/.manual-transaction/intent.json"
        token = v.pin(json.loads(intent.read_bytes()))
        self.cli(*MANUAL,"--recover",token,fail="recovery_not_authorized")
        self.host["recover"]={token:"worker"}
        self.save()
        acc = self.folder1/"manual/accession.json"
        raw=acc.read_bytes()
        acc.write_text("第三方更新")
        self.cli(*MANUAL,"--recover",token,fail="manual_recovery_conflict")
        self.assertEqual(acc.read_text(),"第三方更新")
        acc.write_bytes(raw)
        self.cli(*MANUAL,"--recover",token)
        self.assertEqual(before,v.inventory(self.root/"Dashboard",(".recovered-"+token,)))
        self.assertEqual(self.cli("resume",*SID)["state"],"doing")
