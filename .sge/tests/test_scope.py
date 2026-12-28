"""受信宿主和接收者分离的真实命令行回放。示例角色、原件和回执仅用于临时仓库。"""
import copy
import json
import shutil
import subprocess
import sys
import unittest

import test_lifecycle as fixture

sys.path.insert(0,str(fixture.ROOT/".sge"))
from tools.common import digest, encoded, load
from tools.verification import pin, tree_id

ID = ("--id","S-001")
TIME = "2025-01-01T00:00:00Z"


def source(k,kind,path):
    return dict(id=k,kind=kind,issuer="委托方",thread="case",turn="1",at=TIME,ref=path.name,
                sha=digest(path.read_bytes()),parent_id=None if k=="goal" else "goal",
                locator="正文",verified_by="接收者",verification_ref="委托记录")


def segment(k,origin,ids):
    return dict(id=k,source_id=origin["id"],source_sha=origin["sha"],locator="第 "+k+" 段",
                disposition="required" if ids else "context",reason="逐段核过",assertion_ids=ids)


def assertion(k):
    return dict(id=k,parent_id="R1",segment_ids=["body"],scenario="操作 "+k,actor="操作员",
                precondition="已有记录",input_ref="输入 "+k,expected="保留 "+k,negative="漏项 "+k,
                methods_allowed=["local_runtime"],required_for=["local","task"],independence="none",
                depends_on=[],owner="执行者")


class Scope(unittest.TestCase):
    cli=fixture.Lifecycle.cli
    run_cmd=fixture.Lifecycle.run_cmd
    commit=fixture.Lifecycle.commit
    capture=fixture.Lifecycle.capture

    def setUp(self):
        fixture.Lifecycle.setUp(self)
        self.env.pop("SGE_SCOPE_LEDGER",None)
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
        self.ledger=dict(scope=self.doc,request=pin(["S-001",self.goal,[self.criteria],"首次任务要求"]),
                         receipt="测试原意回执",status="verified",attestations={})
        self.save()

    def save(self):
        file=self.folder/"authority.json"
        file.write_bytes(encoded(dict(version=2,tree=tree_id(self.root),tasks={"S-001":self.ledger})))
        self.env["SGE_SCOPE_LEDGER"]=str(file)

    def begin(self):
        self.cli(*self.args)
        self.src.write_text("print('updated')")
        self.ev.write_text("两项回放均已运行，逐项结论见日志")
        self.b=self.capture()["boundary"]
        return self.b

    def observation(self,k,**overrides):
        data=dict(id=k,assertion_id=k,binding=self.b["bindings"][k],candidate_sha=self.b["candidate_sha"],
                  actor_id="author",role="操作员",method="local_runtime",entry="操作页",input_sha=pin("输入 "+k),
                  expected_sha=pin("保留 "+k),actual="输出 "+k,result="pass",evidence_ref=self.ev.name,
                  evidence_sha=digest(self.ev.read_bytes()),locator=k,at=TIME,retry_of=None)
        data.update(overrides)
        return data

    def trace(self,*rows,kind="observations",trust=True,fail=None):
        path=self.folder/"facts.json"
        path.write_bytes(encoded({kind:rows}))
        if trust:
            for r in rows:
                self.ledger["attestations"][pin(r)]=dict(actor=r.get("who",r.get("actor_id")),
                    role=r["role"],receipt="测试方核过原始定位",status="verified")
            self.save()
        data=self.cli("trace",*ID,"--file",path,fail=fail)
        if not fail:
            self.b=data["boundary"]
        return data

    def blocked(self):
        result=self.cli("finish",*ID,fail="scope_pending")
        self.assertFalse(result["boundary"]["can_finish"])
        self.assertFalse((self.batch/"completion.json").exists())
        return result["boundary"]

    def test_default_source_and_display_context(self):
        from tools.scope import signal
        for name in ("docs/规则.pdf", "表格.XLSX", "flow.docx", "说明．ＰＤＦ"):
            for sep in ("", " ", "：", "，", "。"):
                self.assertTrue(signal("实现"+name+sep+"中规定的行为"))
        for goal in ("按“规则.pdf”调整标题", "请参照上传的文件执行",
                     "对照需求.md实现相关约束", "Implement the uploaded brief.",
                     "无须参考旧附件，按新文件.docx执行", "不得忽略附件要求",
                     "访客看不见原文，也无法分享", "读者不可修改或删除",
                     "Guests cannot open or share files.", "Users must verify and save."):
            with self.subTest(goal=goal):
                self.assertTrue(signal(goal))
        for goal in ("把“附件列表”改成“资料”", "修正‘附件’按钮的错字",
                     "示例.pdf 仅作举例。调整页面边距", "无需阅读附件，只修正按钮标题",
                     "只改标题", "访客无法编辑", "Guests cannot print.",
                     "Change the label from 'Attachment' to 'Files'."):
            with self.subTest(goal=goal):
                self.assertFalse(signal(goal))
                self.assertTrue(signal(goal,"另按附件执行"))

    def test_output_path_and_input_reference(self):
        from tools.scope import signal
        for path in ("docs/报告.md", "out/log.txt", "list.csv"):
            for check in ("正文 "+path+" 可读", "将结果保存为"+path, "请修订 "+path+" 中的错字"):
                self.assertFalse(signal(check), check)
                self.assertTrue(signal(check+"并依据材料.pdf执行"))
                self.assertTrue(signal(check, "按"+path+"实施"))
            self.assertTrue(signal("保存"+path+"中规定的数据"))
            self.assertTrue(signal("输出到"+path+"并遵循另一份说明.md"))
            self.assertTrue(signal("依据"+path+"调整标点"))

    def test_display_with_independent_action(self):
        from tools.scope import signal
        for old, new in (("附件入口", "入口"), ("入口", "附件入口")):
            for change in ("将按钮标题由"+old+"调整为"+new, "把“"+old+"”改成“"+new+"”"):
                self.assertFalse(signal(change), change)
                self.assertTrue(signal(change+"并清空缓存"))
                self.assertTrue(signal("记录日志并"+change))
                for sep in ("并", "，并", "。", "; ", "、", "\n"):
                    for action in ("禁用分享", "隐藏原文", "禁止打印", "调整字号"):
                        self.assertTrue(signal(change+sep+action))
                        self.assertTrue(signal(action+sep+change))
                    self.assertTrue(signal("访客禁止打印"+sep+"禁用分享"))
        self.assertFalse(signal("把提示文字改为“保存并显示”"))

    def test_full_text_guidance(self):
        goal="修改标题"
        self.assertIn("全文", self.cli("route","--work","implementation","--goal",goal)["intent_check"])
        reply=self.cli("start","--goal",goal,"--builder","author","--work","implementation")
        self.assertIn("独立行为", reply["intent_check"])
        self.assertIn("原意", self.cli("resume",*ID)["intent_check"])
        self.src.write_text("title='new'")
        self.ev.write_text("标题已修改")
        self.capture()
        self.assertIn("完整原话",self.cli("finish",*ID)["intent_check"])

    def test_default_attached_name(self):
        self.args=["start","--goal","实现规则.pdf中规定的要求","--builder","author","--work","implementation"]
        self.begin()
        self.assertEqual(self.blocked()["mode"],"unknown")
        self.assertTrue(self.cli("handoff",*ID)["packet"]["trace_required"])

    def test_default_compound_restriction(self):
        self.args=["start","--goal","匿名成员看不到金额，也无法修改记录","--builder","author",
                   "--work","implementation","--counterexample","只禁写入"]
        self.begin()
        self.assertEqual(self.blocked()["mode"],"unknown")

    def test_default_quoted_label(self):
        self.args=["start","--goal","把“附件列表”改为“资料”","--builder","author","--work","implementation"]
        self.begin()
        self.assertEqual(self.cli("finish",*ID)["status"],"done")

    def test_reference_survives_edits(self):
        from itertools import product
        from tools.scope import signal
        for noun, verb, path in product(("流程", "按钮标题", "“说明”"),
                                        ("改为", "调整为", "换成", "替换为"),
                                        ("docs/原则.pdf", "规则.docx", "流程.md", "“上传表.xlsx”")):
            reference = path+"中规定的操作"
            with self.subTest(noun=noun, verb=verb, path=path):
                self.assertTrue(signal("将"+noun+verb+reference))
                self.assertTrue(signal("将"+noun+verb+"“"+reference+"”"))
                self.assertTrue(signal("按"+reference+"修改"+noun))
        for field, operation in product(("按钮文字","标签","标题"),("改为","调整为","换成")):
            change = "将"+field+"由查看附件"+operation+"查看"
            self.assertFalse(signal(change))
            self.assertTrue(signal(change+"，另按附件执行"))
            self.assertTrue(signal(change+"并遵循原件.pdf中的条款"))
            self.assertTrue(signal(change,"禁止阅读，修改，删除内容"))

    def test_action_separators(self):
        from tools.scope import signal
        for sep in ("，",", ","、",";","；","或","和"):
            self.assertTrue(signal("访客禁止查阅"+sep+"编辑"+sep+"打印资料"))
            self.assertTrue(signal("浏览者隐藏原文"+sep+"禁用导出"))
            self.assertTrue(signal("匿名用户隐藏记录"+sep+"不得分享"))
        for goal in ("隐藏详情", "禁用导出", "访客不能打印", "只读成员不可显示详情"):
            self.assertFalse(signal(goal))

    def test_default_edit_with_reference(self):
        self.args=["start","--goal","将校验过程改为规则.pdf中规定的操作",
                   "--builder","author","--work","implementation"]
        self.begin()
        self.assertEqual(self.blocked()["mode"],"unknown")
        self.assertTrue(self.cli("handoff",*ID)["packet"]["trace_required"])

    def test_default_label_from_registration(self):
        goal="将按钮标题由查看附件调整为查看"
        self.cli("register","--goal",goal,"--source","直接委托","--accept","标题为查看",
                 "--track","BI-001","--deliverable","按钮","--boundary",goal,
                 "--depends","独立修改","--first","核对旧值")
        self.args=["start",*ID,"--goal",goal,"--builder","author","--work","implementation"]
        self.begin()
        self.assertEqual(self.cli("finish",*ID)["status"],"done")

    def test_T01_T02_no_trace_options(self):
        self.begin()
        b=self.blocked()
        self.assertEqual(b["mode"],"unknown")
        packet=self.cli("handoff",*ID)["packet"]
        self.assertEqual(packet["version"],2)
        self.assertEqual(packet["boundary"]["decision_sha"],b["decision_sha"])
        self.assertIn("业务未验",self.table.read_text())
        self.assertIn("独验未核",self.table.read_text())
        self.assertIn("原意待核",self.table.read_text())
        self.cli("note",*ID,"--next","只按本地交付")
        self.blocked()
        self.prepare()
        self.cli("trace",*ID,"--sync")
        self.assertEqual(self.blocked()["blockers"],["confirm","reject"])

    def test_T03_long_single(self):
        self.args[2]="历史背景。"*140+"将标签改为保存"
        self.begin()
        self.cli("finish",*ID)
        self.assertFalse((self.batch/"Goal.md").exists())
        self.assertIn("业务未验",self.table.read_text())

    def test_T04_T05_T10_shared_and_local(self):
        self.prompt.write_text("只验证本地编辑的确认和拒绝")
        self.prepare(mode="local_only")
        self.begin()
        a,b=self.observation("confirm"),self.observation("reject")
        self.trace(a,dict(b,locator="confirm"))
        self.assertEqual(self.blocked()["blockers"],["reject"])
        fixed=dict(b,id="new")
        first=self.trace(fixed)
        self.assertEqual(self.trace(fixed)["head"],first["head"])
        self.trace(dict(fixed,locator="other"),fail="duplicate_trace_id")
        done=self.cli("finish",*ID)["boundary"]
        self.assertTrue(done["can_finish"])
        self.assertEqual(done["business_test"],"unknown")
        self.assertFalse(done["may_publish"])
        for v in (self.cli("resume",*ID),self.cli("overview")["tracks"]["BI-001"]["未分阶段"][0],
                  self.cli("check")["per_task"]["S-001"],load(self.batch/"completion.json")):
            self.assertEqual(v["boundary"]["decision_sha"],done["decision_sha"])
        self.cli("handoff",*ID,fail="inactive_task")
        for p in (self.table,self.batch/"Progress.md",self.batch/"Closeout.md",self.batch/"completion.json"):
            original=p.read_bytes()
            p.write_bytes(original.replace("业务未验".encode(),"业务已验".encode()) if p.suffix==".md"
                          else original.replace(b"local_only",b"full"))
            self.cli("check",fail="blocked")
            p.write_bytes(original)
        self.ledger["status"]="revoked"
        self.save()
        self.cli("check",fail="current_scope_invalid")

    def test_T06_T09_mapping_and_version(self):
        self.prepare()
        self.doc["segments"][1]["assertion_ids"].remove("reject")
        self.save()
        self.cli(*self.args,fail="segment_unmapped")
        self.prepare()
        self.doc["requirements"][0]["depends_on"]=["confirm"]
        self.save()
        self.cli(*self.args,fail="scope_dependency")
        self.prepare()
        self.doc["segments"].append(dict(segment("page",self.doc["sources"][1],[]),disposition="unresolved"))
        self.save()
        self.begin()
        self.trace(self.observation("confirm"),self.observation("reject"))
        self.assertEqual(self.blocked()["blockers"],["page"])
        self.spec.write_text("同名替换原文")
        self.assertIn("source_changed:file",self.blocked()["blockers"])

    def test_T07_wrong_method_and_identity(self):
        self.prepare()
        self.begin()
        self.trace(self.observation("confirm",method="mock"),self.observation("reject",role="替身"))
        self.assertEqual(self.blocked()["local_passed"],0)
        self.trace(self.observation("reject",id="self"),trust=False)
        self.blocked()
        other=self.folder/"peer"
        shutil.copytree(self.root,other)
        self.root=other
        self.cli("finish",*ID,fail="scope_wrong_tree")

    def test_failure_after_commit_and_evidence_mode(self):
        self.prepare()
        self.begin()
        log = self.batch/"trace.log"
        log.write_text("confirmation failed")
        self.trace(self.observation("confirm",result="fail",evidence_ref=log.name,
                                    evidence_sha=digest(log.read_bytes())), self.observation("reject"))
        self.blocked()
        self.commit()
        for args in [(),("--ci","--base","HEAD^")]:
            check = self.cli("check",*args,fail="unresolved_scope_failures")
            self.assertFalse(check["global_verified"])
            self.assertIn("confirm",check["blockers"]["S-001"])
        check = self.cli("check","--base","HEAD")
        self.assertFalse(check["global_verified"])
        self.assertIn("confirm",check["global_blockers"]["S-001"])
        log.chmod(0o755)
        self.cli("resume",*ID,fail="trace_evidence_drift: mode")
        log.chmod(0o644)
        self.env.pop("SGE_SCOPE_LEDGER")
        self.cli("start","--goal","Other task",*self.scope[2:])
        (self.root/"other.py").write_text("tested")
        (self.batch.parent/"Goal-S-002/test.log").write_text("other result")
        self.capture("S-002")
        finish = ("finish","--id","S-002")
        self.cli(*finish,fail="unresolved_scope_failures")
        from tools import changes, verification
        anchor = changes.head(self.root)
        host = dict(version=1,repo="example",tree=tree_id(self.root),generation="one",anchor=anchor)
        local = "other.py"
        proof = dict(actor="peer",origin="test",independent=True,participants=["developer","author"],
                     epoch=verification.epoch(self.root,host),task="S-002",other="S-001",
                     complete=True,shared_base_verified=True,local=[local],remote=["app.py"],
                     candidate=pin({local:changes.identity(self.root,local)}),evidence="paths",
                     local_dependencies=["other"],remote_dependencies=["app"],
                     failed_candidates={},other_head=self.b["head"])
        path = self.folder/"proof.json"
        self.env["SGE_COMPAT_LEDGER"] = str(path)
        host["isolation"] = {"S-002":{"S-001":proof}}
        path.write_bytes(encoded(host))
        self.cli(*finish,fail="unresolved_scope_failures")
        proof["failed_candidates"][self.b["candidate_sha"]]={"app.py":changes.identity(self.root,"app.py")}
        path.write_bytes(encoded(host))
        self.assertEqual(self.cli(*finish)["global_status"],"blocked")
        self.assertFalse(self.cli("check",fail="unresolved_scope_failures")["global_verified"])

    def test_T08_failure_retest_and_review(self):
        self.prepare()
        self.doc["requirements"][0]["independence"]="required"
        self.save()
        self.begin()
        self.trace(self.observation("confirm",result="fail"),self.observation("reject"))
        self.trace(self.observation("confirm",id="diff",input_sha=pin("other")))
        self.assertEqual(self.blocked()["results"]["confirm"]["status"],"unresolved_failure")
        retry=self.observation("confirm",id="retry",retry_of="confirm",repair="修复原例")
        self.trace(retry,fail="unmatched_scope_retest")
        (self.batch/"retry.log").write_text("修后原例通过")
        self.trace(dict(retry,evidence_ref="retry.log",evidence_sha=digest("修后原例通过".encode())))
        r=dict(id="self",kind="independent_acceptance",who="author",role="独验方",
               target_sha=self.b["review_target"],assertion_ids=["confirm"],verdict="accepted",
               evidence_ref="retry.log",evidence_sha=digest("修后原例通过".encode()),
               at=TIME,resolves=None)
        self.trace(r,kind="reviews")
        self.assertEqual(self.blocked()["independent"],"pending")
        r.update(id="peer",who="reader")
        self.trace(r,kind="reviews")
        self.assertTrue(self.b["can_finish"])
        self.trace(dict(r,id="revoke",verdict="revoked",resolves="peer"),kind="reviews")
        self.assertFalse(self.blocked()["can_finish"])

    def test_T10_version_and_truncation(self):
        self.args[self.args.index("--accept")+1]="背景"*75+"不得确认业务通过"
        self.begin()
        self.assertIn("完整条件及限制",self.table.read_text())
        record=load(self.batch/"start.json")
        del record["scope_version"]
        (self.batch/"start.json").write_bytes(encoded(record))
        self.cli("resume",*ID,fail="scope_version_required")

    def test_T11_authorized_change_and_restore(self):
        self.prepare()
        self.begin()
        self.trace(self.observation("confirm"),self.observation("reject"))
        self.assertTrue(self.b["can_finish"])
        before=copy.deepcopy(self.doc)
        path=self.folder/"decision.txt"
        path.write_text("暂缓拒绝分支，验收时恢复")
        d=source("delay","decision",path)
        self.doc["sources"].append(d)
        self.doc["source_ids"].append("delay")
        self.doc["segments"].append(segment("delay",d,[]))
        change=dict(id="D1",action="defer",source_id="delay",affected_ids=["reject"],from_revision=1,
                    reason="暂缓",loss="拒绝待验",owner="委托方",successor="下一阶段",authority_ref="原件",
                    effective_at=TIME,supersedes=None)
        self.doc.update(previous=pin(before),revision=2,decision=change)
        self.doc["requirements"].pop()
        self.doc["segments"][1]["assertion_ids"].pop()
        self.save()
        self.assertEqual(self.cli("trace",*ID,"--sync")["boundary"]["deferred_ids"],["reject"])
        self.assertEqual(self.cli("trace",*ID,"--sync")["status"],"unchanged")
        old=pin(self.doc)
        self.doc["requirements"]=before["requirements"]
        self.doc["segments"][1]=before["segments"][1]
        self.doc.update(revision=3,previous=old,decision=dict(change,id="D2",action="restore",
                        supersedes="D1",from_revision=2))
        self.save()
        b=self.cli("trace",*ID,"--sync")["boundary"]
        self.assertEqual(b["blockers"],["reject"])
        restored = self.cli("resume", *ID)["current_scope"]
        self.assertEqual(restored["waiting"], ["reject"])
        self.assertFalse(restored["deferred_items"])
        self.assertNotIn("延期未交付", self.table.read_text())
        self.blocked()

    def test_ordinary_interruption(self):
        self.prepare()
        self.begin()
        before=self.table.read_bytes()
        code="""import sys,runpy
sys.path.insert(0,'.sge')
from tools import scope_transaction as tx
put=tx._put
def fault(path,data):
    put(path,data)
    if path.name=='Progress.md': raise ValueError('interrupted')
tx._put=fault
runpy.run_path('.sge/sge.py',run_name='__main__')"""
        r=subprocess.run([sys.executable,"-B","-c",code,"note",*ID,"--next","恢复原例"],
                         cwd=self.root,env=self.env,capture_output=True)
        self.assertIn(b"interrupted",r.stdout)
        self.cli("resume",*ID,fail="scope_recovery_required")
        tx=load(self.root/"Dashboard/.scope-transaction/intent.json")
        self.ledger["receipt"]="批准已变"
        self.save()
        self.cli("recover-scope","--transaction",pin(tx),fail="scope_recovery_changed")
        self.ledger["receipt"]="测试原意回执"
        self.save()
        self.cli("recover-scope","--transaction",pin(tx))
        self.assertEqual(before,self.table.read_bytes())
        self.cli("resume",*ID)

    def test_T02_T09_original_over_observer(self):
        self.args[2]="访客不能查看、导出或变更"
        self.args=self.args[:self.args.index("--accept")]+self.args[self.args.index("--accept")+2:]
        self.assertEqual(self.begin()["mode"],"unknown")
        self.blocked()

    def test_T09_separate_read_and_write(self):
        self.prepare(("read","export","write"))
        self.begin()
        self.cli("note",*ID,"--owner","观察者","--next","原判断允许查看")
        self.cli("note",*ID,"--owner","观察者","--next","按原文更正，禁止查看文档内容")
        self.trace(self.observation("read",result="fail"),self.observation("export"),self.observation("write"))
        self.assertEqual(self.blocked()["blockers"],["read"])
        text=(self.batch/"Execution.md").read_text()
        self.assertIn("原判断允许查看",text)
        self.assertIn("按原文更正",text)

    def test_missing_source_does_not_grant_authority(self):
        self.prepare()
        self.begin()
        self.trace(self.observation("confirm"),self.observation("reject"))
        for issue in ("conflict","revoked"):
            self.ledger["status"]=issue
            self.save()
            self.blocked()
        self.ledger.update(status="verified",valid_until=TIME)
        self.save()
        self.assertIn("original_expired",self.blocked()["blockers"])
        del self.env["SGE_SCOPE_LEDGER"]
        self.blocked()

    def test_T06_updated_source_needs_explicit_carry(self):
        self.prepare()
        self.begin()
        first=self.observation("confirm")
        self.trace(first,self.observation("reject"))
        self.assertTrue(self.b["can_finish"])
        prev=pin(self.doc)
        self.spec.write_text("确认保持不变，拒绝后需提示")
        self.doc["sources"][1]=source("file","attachment",self.spec)
        self.doc["segments"][1]["source_sha"]=self.doc["sources"][1]["sha"]
        change=self.folder/"change.txt"
        change.write_text("同意按第二版要求核验")
        d=source("change","decision",change)
        self.doc["sources"].append(d)
        self.doc["source_ids"].append("change")
        self.doc["segments"].append(segment("change",d,[]))
        self.doc.update(previous=prev,revision=2,decision=dict(id="D",source_id="change",
            action="replace",affected_ids=["confirm","reject"],from_revision=1,reason="原文更新",
            loss="原观察待核",authority_ref="原件",effective_at=TIME))
        self.save()
        b=self.cli("trace",*ID,"--sync")["boundary"]
        self.assertEqual(len(b["blockers"]),2)
        carry=dict(id="carry",assertion_id="confirm",original_id="confirm",binding=b["bindings"]["confirm"],
                   previous_binding=first["binding"],who="peer",role="复核者",reason="确认段不变",
                   diff_ref="第二版逐段比对",candidate_sha=b["candidate_sha"],at=TIME,
                   evidence_ref="test.log",evidence_sha=first["evidence_sha"])
        self.trace(carry,kind="carry")
        self.assertEqual(self.blocked()["blockers"],["reject"])

    def test_committed_cleanup_and_install_lock(self):
        self.prepare()
        self.begin()
        code="""import sys,runpy
from pathlib import Path
sys.path.insert(0,'.sge')
unlink=Path.unlink
def fault(path,*a,**kw):
    if path.name=='.scope-transaction.committed': raise ValueError('cleanup_interrupted')
    return unlink(path,*a,**kw)
Path.unlink=fault
runpy.run_path('.sge/sge.py',run_name='__main__')"""
        r=subprocess.run([sys.executable,"-B","-c",code,"note",*ID,"--next","按原号复查"],
                         cwd=self.root,env=self.env,capture_output=True)
        self.assertIn(b"cleanup_interrupted",r.stdout)
        self.cli("resume",*ID,fail="scope_recovery_required")
        marker=self.root/"Dashboard/.scope-transaction.committed"
        self.assertTrue(marker.is_file())
        token=pin(load(marker))
        from tools import adoption
        with self.assertRaisesRegex(ValueError,"恢复尚未完成"):
            adoption._commit(self.root,None,None,{},[],False)
        raw=self.table.read_bytes()
        self.table.write_bytes(raw+b"concurrent\n")
        self.cli("recover-scope","--transaction",token,fail="scope_recovery_conflict")
        self.table.write_bytes(raw)
        result=self.cli("recover-scope","--transaction",token)
        self.assertFalse(result["archive_pending"])
        self.assertIn("按原号复查",self.cli("resume",*ID)["next"])

    def test_change_after_split_and_late_intake(self):
        # 提供者仅为临时测试角色。先走缺件路径，随后由仓外测试索引提供原版和变更版。
        self.begin()
        start = (self.batch / "start.json").read_bytes()
        choice = self.batch / "decision.md"
        choice.write_text("执行者自写的理由不能替代原委托")
        change = ["amend", *ID, "--replaces", "R1", "--source", "变更请求",
                  "--because", "更换确认方式", "--accept", "另行确认", "--counterexample", "不可漏核"]
        self.cli(*change, fail="原委托尚未同步")
        self.cli(*change, "--decision", choice.name, fail="受信宿主")
        self.cli("trace", *ID, "--sync", fail="SGE_SCOPE_LEDGER")
        self.assertEqual(self.cli("resume", *ID)["boundary"]["head"], self.b["head"])

        self.prepare()
        self.b = self.cli("trace", *ID, "--sync")["boundary"]
        self.trace(self.observation("confirm"), self.observation("reject"))
        self.assertTrue(self.b["can_finish"])
        self.cli(*change, "--decision", choice.name, fail="提供第 2 版")
        self.cli("amend", *ID, "--original", "请核对模型生成的错误清单并改正",
                 "--source", "追加", "--because", "保留记录", "--accept", "另存原稿",
                 "--counterexample", "不能覆盖")
        head = self.cli("resume", *ID)["boundary"]["head"]
        previous = pin(self.doc)
        path = self.folder / "change.txt"
        path.write_text("测试委托方决定改为另行确认，并保留原稿")
        d = source("change", "decision", path)
        self.doc["sources"].append(d)
        self.doc["source_ids"].append("change")
        self.doc["segments"].append(segment("change", d, ["confirm", "copy"]))
        self.doc["requirements"][0].update(expected="另行确认", segment_ids=["body", "change"])
        self.doc["requirements"].append(dict(assertion("copy"), parent_id="R2", segment_ids=["change"]))
        self.doc.update(previous=previous, revision=2, decision=dict(
            id="D", source_id="change", action="replace", affected_ids=["confirm", "copy"],
            from_revision=1, reason="步骤改变", loss="原确认作废", authority_ref="测试回执", effective_at=TIME))
        for field, bad, reason in [("request", "wrong", "scope_request_mismatch"),
                                   ("status", "revoked", "撤回"), ("receipt", "", "缺回执")]:
            value = self.ledger[field]
            self.ledger[field] = bad
            self.save()
            self.cli("trace", *ID, "--sync", fail=reason)
            self.ledger[field] = value
        self.doc["previous"] = "0"*64
        self.save()
        self.cli("trace", *ID, "--sync", fail="scope_revision_conflict")
        self.doc["previous"] = previous
        self.save()
        original = path.read_bytes()
        path.write_text("未经核对的另一个版本")
        self.cli("trace", *ID, "--sync", fail="source_changed")
        path.write_bytes(original)
        self.assertEqual(self.cli("resume", *ID)["boundary"]["head"], head)
        fresh = self.cli("trace", *ID, "--sync")["boundary"]
        self.assertEqual(self.cli("trace", *ID, "--sync")["status"], "unchanged")
        state = self.cli("resume", *ID)
        self.assertEqual(state["boundary"]["decision_sha"], fresh["decision_sha"])
        self.assertEqual(fresh["results"]["confirm"]["status"], "stale")
        self.assertEqual(fresh["results"]["confirm"]["expected"], "另行确认")
        self.assertEqual(fresh["results"]["reject"]["status"], "passed")
        self.assertEqual(set(state["pending"]), {"R2", "pdi", "llm-artifact-evaluator"})
        self.assertFalse(fresh["can_finish"])
        self.assertIn("提供第 3 版", state["scope_change"])
        self.assertEqual((self.batch / "start.json").read_bytes(), start)
        self.b = fresh
        self.trace(self.observation("confirm", id="new-confirm", expected_sha=pin("另行确认"),
                                    actual="已另行确认", locator="第二版确认"), self.observation("copy"))
        self.assertEqual(set(self.b["blockers"]), {"R2", "pdi", "llm-artifact-evaluator"})

    def test_goal_question_and_correction(self):
        goal = "把标题改为六月库存"
        self.cli("start", "--work", "implementation", "--builder", "author", "--goal", goal)
        first = self.cli("resume", *ID)
        self.assertEqual(first["accept"], goal)
        self.assertIn("内联", first["scope_change"])
        before = self.table.read_bytes()
        self.cli("route", "--work", "consult", "--goal", "为何取这个月份？")
        self.assertEqual(self.table.read_bytes(), before)
        self.assertEqual(self.cli("resume", *ID)["boundary"]["head"], first["boundary"]["head"])
        self.cli("note", *ID, "--owner", "维护人", "--next", "输入表更正，保留旧表并复算")
        after = self.cli("resume", *ID)
        self.assertEqual(after["requirements"], first["requirements"])
        self.assertEqual(after["additions"], [])
        self.assertEqual(after["boundary"]["scope_root"], first["boundary"]["scope_root"])
        self.cli("amend", *ID, "--replaces", "R1", "--source", "第三轮",
                 "--because", "更改月份", "--accept", "改为七月库存", "--counterexample", "年份不变",
                 fail="文件本身不证明授权")

    def test_verified_request_and_sync(self):
        # 目标无附件，先按普通原话开工。测试索引是隔离夹具，不代表真实授权。
        self.goal = self.criteria = self.args[2] = self.args[8] = "统计月总数"
        self.prompt.write_text(self.goal)
        self.cli(*self.args)
        self.prepare(("total",))
        self.doc["sources"] = self.doc["sources"][:1]
        self.doc["source_ids"] = ["goal"]
        self.doc["segments"] = [segment("prompt", self.doc["sources"][0], ["total"])]
        self.doc["requirements"][0].update(segment_ids=["prompt"], expected=self.goal)
        self.save()
        first = self.cli("trace", *ID, "--sync")["boundary"]
        original = (self.batch / "start.json").read_bytes()
        path = self.folder / "decision.txt"
        path.write_text("测试决定，改为周总数")
        local = self.batch / "decision.txt"
        local.write_bytes(path.read_bytes())
        d = source("change", "decision", path)
        self.doc["sources"].append(d)
        self.doc["source_ids"].append("change")
        self.doc["segments"].append(segment("change", d, ["total"]))
        self.doc["requirements"][0].update(segment_ids=["prompt", "change"], expected="统计周总数")
        self.doc.update(previous=first["scope_root"], revision=2, decision=dict(
            id="D1", source_id="change", action="replace", affected_ids=["total"],
            from_revision=1, reason="按周", loss="不再按月", authority_ref="测试回执", effective_at=TIME))
        self.save()
        base = ["amend", *ID, "--source", "第二轮", "--because", "按周", "--decision", local.name]
        replace = ["--replaces", "R1", "--accept", "统计周总数", "--counterexample", "漏项 total"]
        before = self.table.read_bytes()
        for bad in (["--defer", "R1"], ["--replaces", "R2", *replace[2:]],
                    [*replace[:-1], "另一反例"], [*replace, "--loss", "没有影响"]):
            self.cli(*base, *bad, fail="scope_decision_required")
        local.write_text("负责人批准")
        self.cli(*base, *replace, fail="scope_decision_required")
        local.write_bytes(path.read_bytes())
        compared = self.cli(*base, *replace)
        self.assertEqual(compared["status"], "compared_only")
        self.assertFalse(compared["applied"] or compared["may_publish"])
        self.assertEqual(compared["head"], first["head"])
        self.ledger["status"] = "revoked"
        self.save()
        self.cli(*base, *replace, fail="scope_decision_required")
        self.cli("trace", *ID, "--sync", fail="撤回")
        self.assertEqual(self.table.read_bytes(), before)
        self.ledger["status"] = "verified"
        self.save()
        second = self.cli("trace", *ID, "--sync")["boundary"]
        self.assertEqual(second["results"]["total"]["expected"], "统计周总数")
        self.assertEqual(self.cli("trace", *ID, "--sync")["status"], "unchanged")
        handover = self.cli("resume", *ID)
        self.assertEqual(handover["boundary"]["decision_sha"], second["decision_sha"])
        view = handover["current_scope"]
        self.assertEqual(view["assertions"]["total"],
                         dict(parent="R1", expected="统计周总数", status="missing", depends_on=[]))
        self.assertEqual(view["decision"]["loss"], "不再按月")
        self.assertEqual(handover["requirements"]["R1"]["expected"], "统计月总数")
        self.assertEqual(self.cli("handoff", *ID)["packet"]["boundary"]["head"], second["head"])
        self.assertEqual((self.batch / "start.json").read_bytes(), original)
        self.assertFalse(second["can_finish"])
        self.src.write_text("def weekly(rows):\n    return sum(rows)\n")
        actual = self.run_cmd(sys.executable, "-B", "-c", "from app import weekly; print(weekly([2,3]))")
        self.assertEqual(actual.strip(), b"5")
        self.ev.write_text("测试周总数 2 + 3 = " + actual.decode())
        self.b = self.cli("resume", *ID)["boundary"]
        self.cli("record", *ID, "--item", "R1", "--entry", "weekly", "--input", "[2,3]",
                 "--outcome", "passed", "--observed", "周总数为 5", "--evidence", self.ev.name)
        self.trace(self.observation("total", expected_sha=pin("统计周总数"), entry="weekly",
                                    input_sha=pin([2, 3]), actual="周总数为 5"))
        self.assertTrue(self.b["can_finish"])
        gate = self.cli("gate", *ID, "--phase", "acceptance")
        self.assertEqual(gate["assessment"]["boundary"]["head"], self.b["head"])
        done = self.cli("finish", *ID)["boundary"]
        self.assertEqual(self.cli("check")["per_task"]["S-001"]["boundary"]["decision_sha"],
                         done["decision_sha"])

    def test_verified_deferral_request(self):
        self.prepare(("total",))
        self.cli(*self.args)
        first = self.cli("resume", *ID)["boundary"]
        path = self.folder / "delay.txt"
        path.write_text("隔离试验决定，等下月资料到达再核对")
        local = self.batch / path.name
        local.write_bytes(path.read_bytes())
        d = source("delay", "decision", path)
        self.doc["sources"].append(d)
        self.doc["source_ids"].append("delay")
        self.doc["segments"].append(segment("delay", d, []))
        self.doc["requirements"].clear()
        self.doc["segments"][1] = segment("body", self.doc["sources"][1], [])
        self.doc.update(previous=first["scope_root"], revision=2, decision=dict(
            id="D1", source_id="delay", action="defer", affected_ids=["total"], owner="负责人",
            successor="下月资料到达", from_revision=1, reason="缺资料", loss="暂不交付",
            authority_ref="隔离测试", effective_at=TIME))
        self.save()
        args = ["amend", *ID, "--source", "第二轮", "--because", "缺资料", "--decision", path.name]
        self.cli(*args, "--replaces", "R1", "--accept", "改交周报", fail="scope_decision_required")
        self.cli(*args, "--defer", "R1", fail="责任人")
        result = self.cli(*args, "--defer", "R1", "--owner", "负责人", "--successor", "下月资料到达")
        self.assertFalse(result["applied"])
        fresh = self.cli("trace", *ID, "--sync")["boundary"]
        self.assertFalse(fresh["can_finish"])
        self.assertIn("no_active_scope", fresh["blockers"])
        self.assertEqual(fresh["deferred_ids"], ["total"])
        resumed = self.cli("resume", *ID)
        self.assertEqual(resumed["current_scope"]["deferred"], ["total"])
        self.assertIn("R1", resumed["pending"])

    def test_revised_display_preserves_parent_and_rejects_drift(self):
        self.criteria = self.args[8] = "按月分别列出"
        self.prepare()
        self.begin()
        previous = self.b["scope_root"]
        path = self.folder / "decision.txt"
        path.write_text("改单项，保留另一项")
        d = source("change", "decision", path)
        self.doc["sources"].append(d)
        self.doc["source_ids"].append("change")
        self.doc["segments"].append(segment("change", d, ["confirm"]))
        self.doc["requirements"][0].update(expected="按周合计", segment_ids=["body", "change"])
        self.doc.update(previous=previous, revision=2, decision=dict(
            id="D1", source_id="change", action="replace", affected_ids=["confirm"],
            from_revision=1, reason="更换周期", loss="不再逐月列出", authority_ref="隔离测试", effective_at=TIME))
        self.save()
        view = self.cli("trace", *ID, "--sync")["current_scope"]
        self.assertFalse(view["pending_items"])
        self.assertEqual(set(view["waiting"]), {"confirm", "reject"})
        self.assertEqual(view["parent_reports"][0]["revision"], 1)
        self.assertFalse(view["can_finish"])
        self.assertIn("按周合计", self.table.read_text())
        self.assertNotIn(self.criteria, self.table.read_text())
        for name in ("Progress", "Goal", "Execution", "Closeout"):
            page = (self.batch / (name + ".md")).read_text()
            current = page.split("## 当前要求")[1].split("\n## ")[0]
            for word in ("按周合计", "保留 reject", "缺证待验"):
                self.assertIn(word, current)
            self.assertNotIn("报告通过", current)
            self.assertNotIn(self.criteria, current)
            self.assertIn("报告通过", page)
        for other in (self.cli("resume", *ID), self.cli("handoff", *ID),
                      self.cli("gate", *ID, "--phase", "acceptance", fail="scope_pending"),
                      self.cli("finish", *ID, fail="scope_pending"),
                      self.cli("overview")["tracks"]["BI-001"]["未分阶段"][0],
                      self.cli("check", fail="blocked")["per_task"]["S-001"]):
            self.assertEqual(other["current_scope"], view)
        for path, text, error in ((self.table, "现行分项", "registry_binding_mismatch"),
                                  (self.table, "按周合计", "event_pointer_mismatch"),
                                  (self.batch / "Progress.md", "缺证待验", "task_page_drift")):
            before = path.read_text()
            path.write_text(before.replace(text, "自行改写"))
            self.cli("resume", *ID, fail=error)
            path.write_text(before)
        self.assertEqual(self.cli("resume", *ID)["current_scope"], view)

    def partial_delay(self):
        self.prepare()
        self.begin()
        self.trace(self.observation("confirm"), self.observation("reject"))
        path = self.folder / "decision.txt"
        path.write_text("延期复核拒绝分支")
        d = source("delay", "decision", path)
        self.doc["sources"].append(d)
        self.doc["source_ids"].append("delay")
        self.doc["segments"].append(segment("delay", d, []))
        self.doc.update(previous=self.b["scope_root"], revision=2, decision=dict(
            id="D1", source_id="delay", action="defer", affected_ids=["reject"], owner="资料员",
            successor="补齐日表", from_revision=1, reason="缺资料", loss="拒绝待验",
            authority_ref="隔离测试", effective_at=TIME))
        self.doc["requirements"].pop()
        self.doc["segments"][1]["assertion_ids"].pop()
        self.save()
        return self.cli("trace", *ID, "--sync")

    def test_review_precedes_closeout_hint(self):
        self.goal = self.args[2] = "这套指引供多个项目沿用"
        self.prompt.write_text(self.goal)
        result = self.partial_delay()
        resume = self.cli("resume", *ID)
        self.assertTrue(resume["boundary"]["can_finish"])
        self.assertEqual(resume["assessment"]["review"]["status"], "pending")
        for value in (result["next"], resume["next"]):
            self.assertIn("独立审查待办", value)
            self.assertNotIn("finish", value)
        overview = self.cli("overview")["tracks"]["BI-001"]["未分阶段"][0]
        for value in (overview["next"], self.table.read_text(), (self.batch / "Progress.md").read_text(),
                      (self.batch / "Closeout.md").read_text()):
            self.assertIn("先送审", value)
            self.assertNotIn("执行 finish", value)
        self.assertEqual(self.cli("handoff", *ID)["packet"]["head"], result["head"])
        self.cli("gate", *ID, "--phase", "acceptance", fail="review_pending")
        self.cli("finish", *ID, fail="review_pending")
        self.assertFalse((self.batch / "completion.json").exists())
        self.cli("note", *ID, "--owner", "资料员", "--next", "暂缓处理，等待指令")
        self.assertIn("暂缓处理，等待指令", self.cli("resume", *ID)["next"])

    def test_partial_delay_survives_closeout(self):
        result = self.partial_delay()
        view = result["current_scope"]
        self.assertEqual(view["deferred"], ["reject"])
        self.assertIn("局部收尾", result["next"])
        self.assertIn("局部收尾", self.cli("resume", *ID)["next"])
        before = self.table.read_bytes()
        declined = self.cli("handoff", *ID, fail="no_pending_requirements")
        self.assertEqual(declined["current_scope"], view)
        self.assertNotIn("packet", declined)
        self.assertNotIn("sha256", declined)
        for phrase in ("延期未交付", "资料员", "补齐日表", "resume --id S-001", "重新核验"):
            self.assertIn(phrase, declined["handoff_note"])
        self.assertEqual(self.table.read_bytes(), before)
        self.assertEqual(view["assertions"]["confirm"]["status"], "passed")
        self.assertTrue(view["can_finish"])
        for other in (self.cli("gate", *ID, "--phase", "acceptance"), self.cli("finish", *ID),
                      self.cli("resume", *ID), self.cli("check")["per_task"]["S-001"]):
            self.assertEqual(other["current_scope"], view)
        for path in [self.table, *(self.batch / (name + ".md")
                                 for name in ("Progress", "Goal", "Execution", "Closeout"))]:
            for word in ("延期未交付", "保留 reject", "资料员", "补齐日表", "拒绝待验"):
                self.assertIn(word, path.read_text())
