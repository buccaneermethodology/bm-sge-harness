"""隔离宿主对照，回执均为测试数据，不能用于实际项目。"""
import json
import sys
import unittest
import test_lifecycle as fixture
sys.path.insert(0,str(fixture.ROOT/".sge"))
from tools import history, verification as v, changes
from tools.common import encoded, digest, load

ID = ("--id","S-001")
PEER = dict(actor="reviewer",independent=True,origin="fixture",evidence="fixture-check")


class Historical(unittest.TestCase):
    cli = fixture.Lifecycle.cli
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit
    capture = fixture.Lifecycle.capture

    def setUp(self):
        fixture.Lifecycle.setUp(self)
        self.config = self.root/".sge/project.json"
        self.cli("start",*self.scope)
        self.src.write_text("old")
        self.ev.write_text("保留两行")
        self.capture()
        self.cli("finish",*ID)
        self.cli("check")
        self.base = self.run_cmd("git","rev-parse","HEAD").decode().strip()
        self.table = self.root/changes.SESSION
        row = [s.strip() for s in self.table.read_text().splitlines()[-1].strip("|").split("|")]
        self.record = load(self.ev.parent/"start.json")
        self.candidate = load(self.ev.parent/"completion.json")["candidate"]
        snap = history.snapshot(self.root,"S-001",row)
        config = {n:digest((self.root/".sge"/n).read_bytes())
                  for n in ("project.json","skills.lock.json","routing.json")}
        old = load(self.config)
        self.arc = dict(**PEER,repo="sample",task="S-001",snapshot=snap,verified=True,base=self.base,
                        index=self.record["baseline"]["index"],tool=v.policy(self.root),version=old["version"],
                        candidate=self.candidate,rules=self.record["rules"],configuration=config)
        name=".sge/project.json"
        before=changes.identity(self.root,name)
        self.config.write_bytes(encoded(dict(old,version="8.0.0")))
        self.host=dict(version=1,repo="sample",tree=v.tree_id(self.root),anchor=self.base,generation="A",
                       history={"S-001":self.arc},current={})
        # 子进程的受信源码与临时项目是同一棵树。
        policy=v.policy(self.root)
        self.epoch=v.pin(["sample",self.host["tree"],self.base,"A",policy,policy])
        self.host["install"]=dict(**PEER,participants=["operator"],repo="sample",epoch=self.epoch,
            before_tool=self.arc["tool"],after_tool=policy,transaction="A",verified=True,
            before_version=old["version"],after_version="8.0.0",operation="upgrade",
            changes={name:[before,changes.identity(self.root,name)]})
        self.host["current"]["S-001"]=dict(**PEER,task="S-001",epoch=self.epoch,archive=v.pin(self.arc),
            candidate=v.pin(self.candidate),clear=True,missing=[],permissions="local",contracts="original",
            risk="known",acceptance="original",dependencies="checked")
        self.path=self.folder/"proof.json"
        self.env["SGE_COMPAT_LEDGER"]=str(self.path)
        self.save()

    def save(self):
        self.path.write_bytes(encoded(self.host))

    def test_B1_B2_B6_upgrade_and_new_work(self):
        self.assertTrue(self.cli("check")["global_verified"])
        self.assertEqual(self.cli("resume",*ID)["verification"]["history"],"verified")
        self.cli("start",*self.scope)
        (self.root/"second.py").write_text("new")
        (self.ev.parents[1]/"Goal-S-002/test.log").write_text("第二项通过")
        self.capture("S-002")
        self.cli("finish","--id","S-002")
        for layer in ("untracked","staged","committed","unstaged"):
            if layer=="staged":
                self.run_cmd("git","add","second.py")
            if layer=="committed":
                self.commit()
            if layer=="unstaged":
                (self.root/"second.py").write_text("untested")
                result=self.cli("check","--base",self.base,fail="candidate_drift")
            else:
                result=self.cli("check","--base",self.base)
                self.assertEqual(result["status"],"range_verified")
                self.assertFalse(result["global_verified"])
                self.assertEqual(result["ownership"]["second.py"],"S-002")
                self.assertTrue(self.cli("check")["global_verified"])
            self.assertIn("second.py",result["layers"][layer])
        (self.root/"second.py").write_text("new")
        self.assertTrue(self.cli("check","--ci","--base",self.base)["global_verified"])

    def test_B3_tamper(self):
        for path in (self.table,self.ev,self.ev.parent/"events/000001.json",self.ev.parent/"start.json",
                     self.ev.parent/"completion.json",self.src):
            with self.subTest(name=path.name):
                old=path.read_bytes()
                changed = old.replace(b"| S-001 |",b"|  S-001 |") if path == self.table else old+b" "
                path.write_bytes(changed)
                self.cli("check",fail="blocked")
                path.write_bytes(old)
        self.src.chmod(0o755)
        self.cli("check",fail="candidate_drift")
        self.src.chmod(0o644)
        renamed=self.src.with_suffix(".bak")
        self.src.rename(renamed)
        self.cli("check",fail="candidate_drift")
        self.src.symlink_to(renamed)
        self.cli("check",fail="candidate_drift")
        self.src.unlink()
        self.cli("check",fail="candidate_drift")
        renamed.rename(self.src)
        self.cli("check")

    def test_B4_B5_receipts(self):
        self.host["history"]={}
        self.save()
        self.cli("check",fail="missing_trusted_history")
        self.host["history"]["S-001"]=self.arc
        opinion=self.host["current"]["S-001"]
        opinion["missing"]=["authorization","contract"]
        for expected in ("authorization","contract"):
            self.save()
            result=self.cli("check",fail="current_risk_unresolved")
            self.assertEqual(result["per_task"]["S-001"]["history"],"verified")
            opinion["missing"].remove(expected)
        self.save()
        self.cli("check")
        self.arc["repo"]="other"
        self.save()
        self.cli("check",fail="history_snapshot_mismatch")
        self.arc["repo"]="sample"
        self.host["install"]["before_version"]="9.0.0"
        self.save()
        self.cli("check",fail="unauthorized_downgrade")
        self.host["tree"]="other"
        self.save()
        self.cli("check",fail="wrong_repository")

    def test_B7_interrupted_and_stale(self):
        lock=self.root/".sge-adoption/lock"
        lock.mkdir(parents=True)
        self.cli("check",fail="installation_incomplete")
        lock.rmdir()
        self.cli("check")
        self.host["generation"]="B"
        self.save()
        self.cli("check",fail="unverified_installation")
        self.host["generation"]="A"
        self.save()
        (self.root/".sge/project-rules.json").write_bytes((self.root/".sge/project-rules.json").read_bytes()+b" ")
        self.cli("check",fail="installed_tool_mismatch")

    def test_C1_independent_only(self):
        self.host["history"]={}
        self.save()
        self.cli("start",*self.scope)
        target=self.root/"other.py"
        target.write_text("unrelated")
        (self.ev.parents[1]/"Goal-S-002/test.log").write_text("独立交付")
        self.capture("S-002")
        finish=("finish","--id","S-002")
        self.cli(*finish,fail="related_history_unresolved")
        proof=dict(**PEER,epoch=self.epoch,participants=["developer"],task="S-002",other="S-001",
                   complete=True,shared_base_verified=True,local=["other.py"],remote=["app.py"],
                   candidate=v.pin({"other.py":changes.identity(self.root,"other.py")}),
                   local_dependencies=["shared"],remote_dependencies=["shared"])
        self.host["isolation"]={"S-002":{"S-001":proof}}
        self.save()
        self.cli(*finish,fail="related_history_unresolved")
        proof["remote_dependencies"]=["old"]
        self.save()
        answer=self.cli(*finish)
        self.assertEqual(answer["global_status"],"blocked")
        result=self.cli("check",fail="missing_trusted_history")
        self.assertEqual(result["verified_tasks"],["S-002"])
        self.assertFalse(result["global_verified"])
