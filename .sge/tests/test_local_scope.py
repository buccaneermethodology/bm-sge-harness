"""仅用临时项目本地文件走完整命令，不注入宿主回执。"""
import shutil
import sys
import unittest

import test_lifecycle as fixture

sys.path.insert(0,str(fixture.ROOT/".sge"))
from tools.common import digest, encoded
from tools.verification import pin

ID = ("--id","S-001")
TIME = "2025-01-01T00:00:00Z"


def source(k,kind,path):
    return dict(id=k,kind=kind,issuer="委托方",at=TIME,ref=path.name,
                sha=digest(path.read_bytes()),parent_id=None if k=="goal" else "goal",
                locator="正文")


def segment(k,origin,ids):
    return dict(id=k,source_id=origin["id"],source_sha=origin["sha"],locator="第 "+k+" 段",
                disposition="required" if ids else "context",reason="逐段核过",assertion_ids=ids)


def assertion(k):
    return dict(id=k,parent_id="R1",segment_ids=["body"],scenario="操作 "+k,actor="操作员",
                precondition="已有记录",input_ref="输入 "+k,expected="保留 "+k,negative="漏项 "+k,
                methods_allowed=["local_runtime"],required_for=["local","task"],independence="none",
                depends_on=[],owner="执行者")


class LocalScope(unittest.TestCase):
    cli=fixture.Lifecycle.cli
    run_cmd=fixture.Lifecycle.run_cmd
    commit=fixture.Lifecycle.commit
    capture=fixture.Lifecycle.capture

    def setUp(self):
        fixture.Lifecycle.setUp(self)
        self.goal="按附件实现文档编辑功能"
        self.criteria="其他条件保持一致"
        self.batch=self.ev.parent
        self.table=self.root/"Dashboard/Sessions.md"
        self.spec=self.folder/"requirements.txt"
        self.spec.write_text("变更前确认。拒绝后保留原值。")
        self.prompt=self.folder/"request.txt"
        self.prompt.write_text(self.goal)
        self.args=["start","--goal",self.goal,"--work","implementation","--builder","author",
                   "--accept",self.criteria,"--counterexample","不能丢失记录"]

    def prepare(self,ids=("confirm","reject"),mode="full"):
        g=source("goal","user_goal",self.prompt)
        a=source("file","attachment",self.spec)
        self.doc=dict(task_id="S-001",revision=1,previous=None,source_ids=["goal","file"],
                      sources=[g,a],mode=mode,mode_basis="prompt",limits=["禁止外发"],
                      segments=[segment("prompt",g,[]),segment("body",a,list(ids))],
                      requirements=[assertion(i) for i in ids],owner="复验方")
        self.save()

    def observation(self,k,**overrides):
        data=dict(id=k,assertion_id=k,binding=self.b["bindings"][k],candidate_sha=self.b["candidate_sha"],
                  actor_id="author",role="操作员",method="local_runtime",entry="操作页",input_sha=pin("输入 "+k),
                  expected_sha=pin("保留 "+k),actual="输出 "+k,result="pass",evidence_ref=self.ev.name,
                  evidence_sha=digest(self.ev.read_bytes()),locator=k,at=TIME,retry_of=None)
        data.update(overrides)
        return data

    def save(self):
        (self.batch / "scope.json").write_bytes(encoded(self.doc))

    def begin(self, independent=False):
        self.cli(*self.args)
        self.src.write_text("print('updated')")
        self.ev.write_text("记录两个实际结果")
        self.assertIn("original_unknown", self.capture()["boundary"]["blockers"])
        self.cli("trace", *ID, "--sync", fail="scope_request_missing")
        self.prepare()
        for file in [self.prompt, self.spec]:
            shutil.copyfile(file, self.batch / file.name)
        if independent:
            self.doc["requirements"][0]["independence"]="required"
            self.save()
        self.b = self.cli("trace", *ID, "--sync")["boundary"]
        self.assertFalse(self.b["can_finish"])
        self.assertEqual(self.cli("trace", *ID, "--sync")["status"],"unchanged")

    def trace(self, *rows, kind="observations"):
        path = self.folder / "facts.json"
        path.write_bytes(encoded({kind:rows}))
        self.b = self.cli("trace", *ID, "--file",path)["boundary"]

    def test_local_and_omission(self):
        self.begin()
        self.trace(self.observation("confirm"))
        self.assertIn("reject", self.b["blockers"])
        self.trace(self.observation("reject"))
        self.assertTrue(self.b["can_finish"])
        self.assertFalse(self.b["may_publish"])
        self.cli("finish", *ID)
        self.cli("check")

    def test_original_open_questions(self):
        self.begin()
        self.doc["segments"][0]["disposition"]="unresolved"
        self.doc["mode"]="unknown"
        self.save()
        self.cli("trace", *ID, "--sync", fail="scope_revision_conflict")
        self.assertFalse(self.cli("resume", *ID)["boundary"]["can_finish"])

    def test_attachment_drift_and_unmapped(self):
        self.begin()
        (self.batch / self.spec.name).write_text("已变更")
        self.cli("trace", *ID, "--sync",fail="source_changed")
        self.assertFalse(self.cli("resume", *ID)["boundary"]["can_finish"])
        self.doc["segments"][1]["assertion_ids"].pop()
        self.save()
        self.cli("trace", *ID, "--sync",fail="segment_unmapped")

    def test_separate_review(self):
        self.begin(independent=True)
        self.trace(self.observation("confirm"),self.observation("reject"))
        review=dict(id="copy",kind="independent_acceptance",who="reader",role="独验方",
                    target_sha=self.b["review_target"],assertion_ids=["confirm"],verdict="accepted",
                    evidence_ref=self.ev.name,evidence_sha=digest(self.ev.read_bytes()),at=TIME,resolves=None)
        self.trace(review,kind="reviews")
        self.assertEqual(self.b["independent"],"pending")
        path=self.batch/"review.log"
        path.write_text("逐项复核了原始输入、确认结果和反例")
        review.update(evidence_ref=path.name,evidence_sha=digest(path.read_bytes()))
        self.trace(dict(review,id="self",who="author"),kind="reviews")
        self.assertFalse(self.b["can_finish"])
        self.trace(dict(review,id="peer"),kind="reviews")
        self.assertTrue(self.b["can_finish"])
        self.trace(dict(review,id="withdraw",resolves="peer",verdict="revoked"),kind="reviews")
        self.assertFalse(self.b["can_finish"])

    def test_decision_and_version(self):
        self.begin()
        old=pin(self.doc)
        path=self.batch/"decision.txt"
        path.write_text("委托方决定暂缓拒绝分支，下轮复验")
        origin=source("delay","decision",path)
        self.doc["sources"].append(origin)
        self.doc["source_ids"].append("delay")
        self.doc["segments"].append(segment("delay",origin,[]))
        self.doc["requirements"].pop()
        self.doc["segments"][1]["assertion_ids"].pop()
        self.doc.update(revision=2,previous=old,decision=dict(id="D1",action="defer",source_id="delay",
            affected_ids=["reject"],from_revision=1,reason="暂缓",loss="拒绝待验",owner="委托方",
            successor="下一轮",effective_at=TIME,supersedes=None))
        self.save()
        b=self.cli("trace",*ID,"--sync")["boundary"]
        self.assertIn("reject",b["deferred_ids"])
        self.assertFalse(b["can_finish"])
