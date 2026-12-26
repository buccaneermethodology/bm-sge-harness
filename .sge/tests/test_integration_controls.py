"""真实 CLI、隔离的受信原件、跨进程预算。无外部调用。"""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest
import test_lifecycle as fixture

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools import candidate_audit, evidence_checks, experiment_budget, reader_checks
from tools.common import encoded, digest

ID = ("--id","S-001")


class Integrated(unittest.TestCase):
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit
    cli = fixture.Lifecycle.cli

    def setUp(self):
        fixture.Lifecycle.setUp(self)
        self.host = self.folder/"host"
        self.host.mkdir()
        self.env["SGE_CONTROL_ROOT"] = str(self.host)
        self.base = self.run_cmd("git","rev-parse","HEAD").decode().strip()
        self.rev = digest(encoded({}))

    def put(self,name,data):
        (self.host/name).write_bytes(encoded(data))

    def start(self,**modules):
        self.spec = dict(version=1, session="S-001", goal="检查原始条件", criteria=["保持预期"],
                         base=self.base, modules=modules)
        self.put("contract.json",self.spec)
        return self.cli("start","--goal",self.spec["goal"],"--accept","保持预期","--controls",
                        "--work","research","--builder","builder","--counterexample","换例复验")

    def record(self):
        self.ev.write_text("原例的实际输出")
        self.cli("record",*ID,"--item","R1","--entry","run","--input","a",
                 "--observed","原例已执行","--evidence","test.log","--outcome","passed")

    def test_external_observation(self):
        oracle = dict(frozen=1,source="independent",origin="contract",expected=2,good=2,bad=1,
                      mode="exact",conflict="none")
        case = dict(entry="run",role="reader",substitute="none",environment="local",input="a",layer="runtime")
        rule = dict(case=case,oracle=oracle,oracle_digest=evidence_checks.oracle_digest(oracle),
                    required=["answer"],stage="local")
        current=self.start(behavior=dict(path="a",sections=[],requirements=["R1"],rules={"R1":rule}))["assessment"]["candidate"]
        self.record()
        self.cli("finish",*ID,fail="required_check_pending")
        row=dict(id="R1",case=case,ref="first",digest=current["revision"],reached=True,at=2,
                 stage="local",actual=2,reports={"answer":"pass"},advice={})
        self.put("observations.json",dict(candidate=current,history=[],evidence=[row]))
        self.assertEqual(self.cli("audit",*ID)["records"],[dict(id=1,result="通过",previous=None)])
        self.assertEqual(len(list(self.host.glob("audit-*.json"))),1)
        self.cli("gate",*ID,"--phase","acceptance")
        self.spec["modules"]["behavior"]["rules"]["R1"]["oracle"]["expected"]=9
        self.put("contract.json",self.spec)
        self.cli("gate",*ID,"--phase","acceptance",fail="review_pending")
        oracle["expected"]=2
        self.put("contract.json",self.spec)
        self.cli("finish",*ID)
        self.cli("check")

    def test_receive(self):
        req = {"R1":["AGENTS.md"]}
        self.start(handoff=dict(requirements=req,entry="AGENTS.md",goal="检查原始条件",
            receiver="receiver",builder="builder",reviewer="third",authority="local",dependencies="base",
            expected={"R1":"保持预期"},failures=[],untested=[],evidence="read",
            writable=["Dashboard/Sessions.md"]))
        # 冻结合同不随收件扩大，额外文件应明确拒收。
        packet=candidate_audit.capture(self.root,self.base,req)
        self.put("packet.json",packet)
        self.cli("receive",*ID,"--actor","receiver",fail="handoff_failed")
        self.commit()
        self.put("packet.json",candidate_audit.capture(self.root,self.base,req))
        self.assertTrue(self.cli("receive",*ID,"--actor","receiver")["received"])
        self.assertFalse(self.cli("resume",*ID)["assessment"]["required_checks_pending"])
        self.src.write_text("new")
        self.assertTrue(self.cli("resume",*ID)["assessment"]["required_checks_pending"])

    def test_reader(self):
        folder=self.root/"docs"
        (folder/"源").mkdir(parents=True)
        section=dict(heading="场景",explanation="实测条件",status="待定",example="一",unknown="未测",
                     evidence="说明.txt",line=1)
        (folder/"说明.txt").write_text("样例")
        (folder/"源/项目.json").write_bytes(encoded(dict(title="项目",version="1",sections=[section])))
        policy=dict(version=1,directory="docs",generator="reader-v1",language="zh",
                    requirements={"项目":dict(version="1",scenarios=["场景"])},
                    impact=[dict(kind="仅任务",owner="me",reason="复验")])
        for name,raw in reader_checks.render(folder,policy).items():
            (folder/name).write_bytes(raw)
        self.start(reader=policy)
        self.assertFalse(self.cli("resume",*ID)["assessment"]["required_checks_pending"])
        (folder/"项目.html").unlink()
        self.assertTrue(self.cli("resume",*ID)["assessment"]["required_checks_pending"])

    def budget(self,msg):
        return subprocess.run([sys.executable,".sge/sge.py","budget",*ID],cwd=self.root,
             env=self.env,capture_output=True,input=encoded(msg))

    def test_budget(self):
        fp=experiment_budget.fingerprint
        plan=dict(candidate=self.rev,debug=[],holdout=["x"],controls=["a","b"],baseline="old",
                  blind="fresh",cache="off",order="random",unknown="keep",stop="limit",fixed="fixed")
        rules=dict(scope="one",source="approval",limit=6,attempts=2,objects={"local":6})
        action=dict(project="demo",operation="sample",target="local",data="fixture",currency="unit")
        replay=[dict(config="c",request="a",expected=1,response=1,output=1,ref="fixture",candidate=self.rev)]
        self.start(trial=dict(rules=rules,plan=plan,frozen=fp(plan),action=action,replay=replay,replay_digest=fp(replay)))
        self.put("samples.json",[dict(case="x",group=g,context=g,fixed="fixed",feedback=False,
            cache=False,status="pass",ref=g,candidate=self.rev) for g in ["a","b"]])
        head=json.loads(self.budget(dict(kind="init")).stdout)["head"]
        msg=dict(kind="reserve",head=head,object="local",cap=6,id="a")
        self.assertNotEqual(self.budget(msg).returncode,0)
        self.put("grant.json",dict(action,source="approval",scope="one",verified=True,revoked=False,
                 remaining=6,start="2020-01-01T00:00:00+00:00",expires="2099-01-01T00:00:00+00:00",recovery="stop"))
        jobs=[]
        for k in ["a","b"]:
            p=subprocess.Popen([sys.executable,".sge/sge.py","budget",*ID],cwd=self.root,
                env=self.env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            p.stdin.write(encoded(dict(msg,id=k)));p.stdin.close();p.stdin=None
            jobs.append(p)
        result=[json.loads(p.communicate()[0]) for p in jobs]
        win,=[r for r in result if "pending" in r]
        self.assertEqual(win["remaining"],0)
        self.assertNotEqual(self.budget(dict(msg,head=win["head"],id="c")).returncode,0)
        # 真实进程在事务提交前退出。新连接必须读到原来的预留。
        db=self.host/"ledger/budget.db"
        child=subprocess.run([sys.executable,"-c",
            "import os,sqlite3,sys; db=sqlite3.connect(sys.argv[1]); db.execute('DELETE FROM events');os._exit(23)",str(db)])
        self.assertEqual(child.returncode,23)
        self.assertTrue(self.cli("resume",*ID)["assessment"]["required_checks_pending"])
        self.put("receipt.json",dict(kind="receipt",head=win["head"],id=win["pending"][0],
                 scope="one",used=4,ref="paid"))
        receipt=dict(kind="receipt",head=win["head"],id=win["pending"][0])
        self.assertEqual(json.loads(self.budget(receipt).stdout)["remaining"],2)
        self.assertNotEqual(self.budget(receipt).returncode,0)
        self.assertFalse(self.cli("resume",*ID)["assessment"]["required_checks_pending"])
        with sqlite3.connect(db) as con: con.execute("DELETE FROM events")
        self.assertTrue(self.cli("resume",*ID)["assessment"]["required_checks_pending"])
        self.assertNotEqual(self.budget(dict(kind="init")).returncode,0)
