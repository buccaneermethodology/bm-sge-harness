"""历史回放、区间检查与状态决定。模拟旧台账仅作为无效输入对照。"""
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
        if getattr(self,"manual_case",False):
            self.make_manual()
        name=".sge/project.json"
        before=changes.identity(self.root,name)
        if not getattr(self,"manual_case",False):
            self.commit()
        self.config.write_bytes(encoded(dict(old,version="8.0.0")))
        if not getattr(self,"manual_case",False):
            self.commit()
            self.base = changes.head(self.root)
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

    def recorded(self):
        result = self.cli("check")
        self.assertEqual(result["historical_not_reverified"],["S-001"])
        self.assertFalse(result["global_verified"])
        self.assertNotIn("S-001",result["verified_tasks"])
        self.assertEqual(self.cli("resume",*ID)["verification"]["current"],"not_reverified")
        return result

    def second(self, name="second.py"):
        self.cli("start",*self.scope)
        (self.root/name).write_text("new")
        (self.ev.parents[1]/"Goal-S-002/test.log").write_text("第二项独立验证")
        self.capture("S-002")

    def test_B1_B2_B6_upgrade_and_new_work(self):
        self.recorded()
        self.second()
        self.cli("finish","--id","S-002")
        for layer in ("untracked","staged","committed","unstaged"):
            if layer=="staged":
                self.run_cmd("git","add","second.py")
            if layer=="committed":
                self.commit()
            if layer=="unstaged":
                (self.root/"second.py").write_text("untested")
                result=self.cli("check","--base",self.base,fail="untracked_work")
            else:
                result=self.cli("check","--base",self.base)
                self.assertEqual(result["status"],"range_verified")
                self.assertFalse(result["global_verified"])
                self.assertEqual(result["ownership"]["second.py"],"S-002")
                self.assertEqual(self.recorded()["verified_tasks"],["S-002"])
            self.assertIn("second.py",result["layers"][layer])
        (self.root/"second.py").write_text("new")
        self.assertFalse(self.cli("check","--ci","--base",self.base)["global_verified"])

    def test_B3_tamper(self):
        for path in (self.table,self.ev,self.ev.parent/"events/000001.json",self.ev.parent/"start.json",
                     self.ev.parent/"completion.json",self.src):
            with self.subTest(name=path.name):
                old=path.read_bytes()
                changed = old.replace(b"| S-001 |",b"|  S-001 |") if path == self.table else old+b" "
                path.write_bytes(changed)
                try:
                    self.cli("check",fail="blocked")
                finally:
                    path.write_bytes(old)
        self.src.chmod(0o755)
        self.cli("check",fail="untracked_work")
        self.src.chmod(0o644)
        renamed=self.src.with_suffix(".bak")
        self.src.rename(renamed)
        self.cli("check",fail="untracked_work")
        self.src.symlink_to(renamed)
        self.cli("check",fail="blocked")
        self.src.unlink()
        self.cli("check",fail="untracked_work")
        renamed.rename(self.src)
        self.recorded()

    def test_B4_B5_receipts(self):
        for key in ("history","current","install"):
            self.host[key]={}
            self.save()
            self.recorded()
        self.host.update(tree="other",repo="different")
        self.save()
        self.recorded()
        self.path.write_bytes(b"malformed")
        self.recorded()
        self.path.unlink()
        self.recorded()

    def test_B7_interrupted_and_stale(self):
        lock=self.root/".sge-adoption/lock"
        lock.mkdir(parents=True)
        self.cli("check",fail="installation_incomplete")
        lock.rmdir()
        self.host["generation"]="B"
        self.save()
        self.recorded()
        rules = self.root/".sge/project-rules.json"
        raw=rules.read_bytes()
        rules.write_bytes(raw+b" ")
        self.cli("check",fail="untracked_work")
        rules.write_bytes(raw)
        self.recorded()

    def test_C1_independent_only(self):
        self.host["history"]={}
        self.save()
        self.second("other.py")
        self.ev.write_text("旧证已变")
        answer=self.cli("finish","--id","S-002")
        self.assertEqual(answer["global_status"],"not_checked")
        self.assertEqual(answer["impact_owner"],"执行 Agent")
        result=self.cli("check",fail="evidence")
        self.assertEqual(result["verified_tasks"],["S-002"])
        self.assertFalse(result["global_verified"])
        self.ev.write_text("保留两行")
        self.recorded()

    def test_B3_legal_successor(self):
        self.second("app.py")
        self.cli("finish","--id","S-002")
        self.assertEqual(self.recorded()["ownership"]["app.py"],"S-002")
        self.src.write_text("untested")
        self.host["successors"]={"S-001":{"app.py":dict(**PEER,after=changes.identity(self.root,"app.py"))}}
        self.save()
        self.cli("check",fail="untracked_work")
        self.src.write_text("new")
        self.assertEqual(self.recorded()["ownership"]["app.py"],"S-002")

    def test_B7_inflight_needs_new_review(self):
        self.cli("start",*self.scope)
        (self.root/"new.py").write_text("new")
        (self.ev.parents[1]/"Goal-S-002/test.log").write_text("验证未继承旧结论")
        self.config.write_bytes(encoded(dict(load(self.config),version="8.0.1")))
        self.capture("S-002")
        self.host.pop("install")
        self.save()
        self.cli("check",fail="untracked_work")
        self.assertFalse(self.cli("resume","--id","S-002")["global_verified"])

    def test_B6_range_cannot_be_ci(self):
        self.ev.write_text("旧证在区间外发生改变")
        self.commit()
        ref=changes.head(self.root)
        self.second("independent.py")
        self.cli("finish","--id","S-002")
        self.commit()
        for opts in ((),("--ci",)):
            report=self.cli("check","--base",ref,*opts)
            self.assertEqual(report["status"],"range_verified")
            self.assertFalse(report["global_verified"])
            self.assertIn("S-001",report["global_blockers"])
        self.env["CI"]="true"
        self.assertFalse(self.cli("check","--base",ref)["global_verified"])
        self.cli("check","--base",self.base,fail="evidence")

    def test_B3_removed_uncommitted_history_is_still_required(self):
        import shutil
        self.table.write_text("\n".join(self.table.read_text().splitlines()[:-1])+"\n")
        self.cli("check",fail="orphan")
        shutil.rmtree(self.ev.parent)
        self.src.unlink()
        self.cli("check",fail="removed_registration")
        self.assertNotIn("S-001",self.cli("overview")["errors"])

    def test_B4_incomplete_installer_and_config(self):
        self.host["install"]["changes"].clear()
        self.arc["version"]="0.0.1"
        self.save()
        self.recorded()
        raw=self.config.read_bytes()
        self.config.write_bytes(encoded(dict(load(self.config),version="9.0.0")))
        self.cli("check",fail="untracked_work")
        self.config.write_bytes(raw)
        self.recorded()

    def test_B5_individual_risks(self):
        opinion=self.host["current"]["S-001"]
        for key in ("permissions","risk","acceptance","contracts","dependencies"):
            with self.subTest(key=key):
                opinion[key]=""
                self.save()
                self.assertFalse(self.recorded()["may_publish"])
        self.assertFalse(self.cli("resume",*ID)["may_publish"])

    def test_B6_partial_stage_recreated_and_nonancestor(self):
        self.src.write_text("staged")
        self.run_cmd("git","add","app.py")
        self.src.write_text("OLD")
        self.cli("check",fail="index_worktree_mismatch")
        self.src.write_text("old")
        self.run_cmd("git","restore","--staged","app.py")
        self.run_cmd("git","rm","app.py")
        self.src.write_text("old")
        self.cli("check",fail="index_worktree_mismatch")
        self.run_cmd("git","restore","--staged","app.py")
        self.cli("check","--ci","--base","HEAD",fail="ci_candidate_cannot_be_its_own_base")
        tree=self.run_cmd("git","rev-parse","HEAD^{tree}").decode().strip()
        other=self.run_cmd("git","-c","user.name=Tester","-c","user.email=test@example.invalid",
                           "commit-tree",tree,"-m","unrelated").decode().strip()
        self.cli("check","--base",other,fail="blocked")
        self.cli("check","--base",self.base)

    def test_B3_same_size_ignore_and_wrong_snapshot(self):
        self.src.write_text("OLD")
        self.cli("check",fail="untracked_work")
        self.src.write_text("old")
        (self.root/".git/info/exclude").write_text("app.py\n")
        self.src.write_text("OLD")
        self.cli("check",fail="untracked_work")
        self.src.write_text("old")
        (self.root/".git/info/exclude").write_text("")
        self.arc["snapshot"]["files"]["test.log"]="f:"+"0"*64
        self.save()
        self.recorded()
        self.ev.write_text("伪造结果")
        self.cli("check",fail="evidence")

    def test_B7_current_reassessment_is_operation_specific(self):
        self.second()
        self.host["reassessment"]={"fixture":dict(**PEER,task="S-002",operation="record",verified=True)}
        self.save()
        (self.root/"second.py").write_text("不同候选")
        self.cli("finish","--id","S-002",fail="candidate")
        (self.root/"second.py").write_text("new")
        self.cli("finish","--id","S-002")
        self.assertEqual(self.recorded()["verified_tasks"],["S-002"])


class CurrentEvidence(unittest.TestCase):
    """独立验收退件。提交边界、旧工具来源和证据执行位。"""
    setUp = fixture.Lifecycle.setUp
    cli = fixture.Lifecycle.cli
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit
    capture = fixture.Lifecycle.capture

    def fail_case(self, outcome="failed"):
        self.cli("start", *self.scope)
        self.ev.write_text("red case")
        self.cli("record", *ID, "--item", "R1", "--outcome", outcome,
                 "--entry", "job", "--input", "2", "--observed", "1", "--evidence", "test.log")
        self.cli("check", fail="unresolved_failures")
        self.commit()
        self.cli("check", fail="unresolved_failures")
        self.cli("check", "--base", "HEAD^", fail="unresolved_failures")

    def test_B6_failure_until_same_case_passes(self):
        self.fail_case()
        self.run_cmd("git", "-c", "user.name=Tester", "-c", "user.email=test@example.invalid",
                     "commit", "--allow-empty", "-qm", "neutral")
        self.assertIn("S-001", self.cli("check", "--ci", "--base", "HEAD^")["global_blockers"])
        report = self.cli("check", "--base", "HEAD^")
        self.assertEqual(report["status"], "range_verified")
        self.assertIn("S-001", report["global_blockers"])
        self.assertFalse(report["global_verified"])
        self.src.write_text("rows = [1, 2]")
        (self.ev.parent/"fixed.log").write_text("two matching rows")
        args = ("record", *ID, "--item", "R1", "--outcome", "passed", "--entry", "job",
                "--observed", "2", "--evidence", "fixed.log", "--before", "only 1 row")
        self.cli(*args, "--input", "3", fail="unmatched_retest")
        self.cli(*args, "--input", "2")
        self.cli("finish", *ID)
        self.commit()
        self.assertFalse(self.cli("check", "--ci", "--base", "HEAD^")["global_verified"])

    def test_B2_local_isolation_binds_unresolved_case(self):
        self.fail_case("blocked")
        self.cli("start", "--goal", "Preserve separate counts", *self.scope[2:])
        name = "independent.py"
        (self.root/name).write_text("new")
        (self.ev.parents[1]/"Goal-S-002/test.log").write_text("independent change verified")
        self.capture("S-002")
        finish = ("finish", "--id", "S-002")
        result=self.cli(*finish)
        self.assertFalse(result["global_verified"])
        self.assertEqual(result["global_status"],"not_checked")
        report = self.cli("check", fail="unresolved_failures")
        self.assertIn("S-002", report["verified_tasks"])
        self.assertFalse(report["global_verified"])

    def test_B3_evidence_mode_is_not_git_dependent(self):
        self.cli("start", *self.scope)
        self.src.write_text("tested")
        self.ev.write_text("two rows retained")
        self.capture()
        self.run_cmd("git","config","core.filemode","false")
        self.ev.chmod(0o755)
        self.cli("finish", *ID, fail="evidence_drift")
        self.ev.chmod(0o644)
        self.cli("finish", *ID)
        self.commit()
        for path in (self.ev, self.ev.parent/"events/000001.json"):
            mode = path.stat().st_mode
            path.chmod(0o755)
            self.cli("check", fail="evidence")
            self.cli("resume", *ID, fail="evidence")
            path.chmod(mode)
            self.cli("check")

    def test_B4_verifier_change_requires_new_opinion(self):
        self.cli("start", *self.scope)
        self.src.write_text("tested")
        self.ev.write_text("two rows retained")
        self.capture()
        self.cli("finish", *ID)
        self.commit()
        tool = self.root/".sge/tools/history.py"
        raw = tool.read_bytes()
        tool.write_bytes(raw+b"\n")
        self.commit()
        self.assertEqual(self.cli("check")["historical_not_reverified"],["S-001"])
        self.assertEqual(self.cli("resume",*ID)["verification"]["current"],"not_reverified")
        tool.write_bytes(raw)
        self.commit()
        self.cli("check")

    def test_B1_same_installed_runtime_external_check(self):
        import subprocess
        from tools import adoption
        installed = self.folder/"installed"
        installed.mkdir()
        self.root = installed
        self.run_cmd("git","init","-q")
        self.assertTrue(adoption.adopt(fixture.ROOT, installed, apply=True)["applied"])
        self.commit()
        self.cli("start", *self.scope)
        (installed/"app.py").write_text("tested")
        (installed/"Dashboard/Artifacts/Goal-S-001/test.log").write_text("two rows retained")
        self.capture()
        self.cli("finish", *ID)
        self.commit()
        args = [sys.executable, "-IB", str(fixture.ROOT/".sge/sge.py"),
                "--project", str(installed), "check", "--ci", "--base", "HEAD^"]
        report = subprocess.run(args, env=self.env, capture_output=True)
        self.assertEqual(report.returncode, 0, report.stdout)
        self.assertFalse(json.loads(report.stdout)["global_verified"])
        self.assertEqual(json.loads(report.stdout)["status"],"range_verified")

    def test_S007_failure_does_not_close_or_block_S051(self):
        # 两行人工待办只用来保留原示例编号，不挪用任何业务文件。
        table=self.root/changes.SESSION
        def plan(sid):
            d=self.root/changes.BATCH/("Goal-"+sid)
            d.mkdir(parents=True)
            (d/"README.md").write_text("待办保留")
            with table.open("a") as f:
                f.write(f"| {sid} | BI-001 | 待办{sid} | todo | [计划](Artifacts/Goal-{sid}/README.md) | 复核 | 核对 | 等待 |\n")
        plan("S-006")
        self.assertEqual(self.cli("start",*self.scope)["id"],"S-007")
        original=self.ev.parents[1]/"Goal-S-007"
        (original/"failed.log").write_text("旧任务缺失一行")
        self.cli("record","--id","S-007","--item","R1","--outcome","failed",
                 "--entry","old","--input","two","--observed","one","--evidence","failed.log")
        frozen=v.inventory(original)
        plan("S-050")
        self.commit()
        self.cli("check",fail="unresolved_failures")
        self.assertEqual(self.cli("start","--goal","核对另一份清单",*self.scope[2:])["id"],"S-051")
        self.src.write_text("items = [1, 2]")
        (self.ev.parents[1]/"Goal-S-051/test.log").write_text("新任务两条记录")
        self.capture("S-051")
        result=self.cli("finish","--id","S-051")
        self.assertEqual(result["status"],"done")
        self.assertFalse(result["global_verified"])
        self.assertEqual(v.inventory(original),frozen)
        self.assertEqual(self.cli("resume","--id","S-007")["pending"]["R1"]["status"],"failed")
        self.assertEqual(self.cli("check",fail="unresolved_failures")["verified_tasks"],["S-051"])
        self.commit()
        for args in [(),("--ci",)]:
            report=self.cli("check","--base","HEAD^",*args)
            self.assertEqual(report["status"],"range_verified")
            self.assertIn("S-007",report["global_blockers"])
            self.assertFalse(report["global_verified"])


class LegacyDecision(unittest.TestCase):
    def test_direction(self):
        from tools import task_status
        row=["S-001","BI-001","主题","doing","入口","条件","待核","证据"]
        event=dict(original=row,state="closed",reason="用户同意结束，技术结果未验证")
        changed=task_status.project_row(event)
        self.assertEqual(changed[3],"closed")
        self.assertIn("未新增技术验收",changed[7])
        self.assertEqual(row[3],"doing")

    def test_dependencies(self):
        for reference in ("取自 S-018", "按 S-019 的行数计算","提醒 S-021"):
            state=dict(items={"R1":{"status":"pending","expected":reference}},events=[])
            self.assertEqual(history.unresolved(state),[])
            state["items"]["R1"]["status"]="failed"
            self.assertIn("R1",history.unresolved(state))

    def test_known_versions_only(self):
        record = dict(id="S-001", rules=next(iter(history.RELEASES)))
        self.assertTrue(history.previous(record, {}))
        self.assertFalse(history.previous(record, {"history":{"S-001":{}}}))
        self.assertFalse(history.previous(dict(record,rules="unknown"), {}))


class UntrackedHistory(unittest.TestCase):
    def setUp(self):
        self.layers = dict(committed=[], staged=[], unstaged=[], intermediate_protected=[], untracked=["a", "b"])
        self.candidates = {"S-010":{"a":"f:new"}, "S-009":{"a":"f:old","b":"x:copy"}}

    def test_latest_receipt_is_not_ownership(self):
        notes, conflicts = history.untracked_history(self.candidates, self.layers, {"a":"f:new","b":"x:copy","c":"f:new"})
        self.assertIn("S-009",conflicts)
        notes, conflicts = history.untracked_history(self.candidates,self.layers,{"a":"f:new","b":"x:copy"},{"S-010":{"a":"f:old"}})
        self.assertEqual(conflicts, {})
        self.assertEqual(set(notes), {"a","b"})
        self.assertEqual(notes["a"],dict(matched="S-010",history=["S-009","S-010"],identity="f:new"))

    def test_ambiguous_order(self):
        for pairs in (("AC","AB","BA"),("AC","BA","DA")):
            receipts = {f"S-{i:03d}":{"a":"f:"+pair[1]} for i,pair in enumerate(pairs,1)}
            starts = {f"S-{i:03d}":{"a":"f:"+pair[0]} for i,pair in enumerate(pairs,1)}
            notes, conflicts = history.untracked_history(receipts,self.layers,{"a":"f:C"},starts)
            self.assertFalse(notes)
            self.assertEqual(set(conflicts),set(receipts))

    def test_old_value_new_value_and_mode_drift(self):
        for value in ("f:old","f:changed","x:new",None):
            with self.subTest(value=value):
                notes, conflicts = history.untracked_history(self.candidates,self.layers,{"a":value})
                self.assertFalse(notes)
                self.assertEqual(conflicts,{"S-009":["a"],"S-010":["a"]})

    def test_other_layers_are_not_untracked(self):
        for layer in ("committed","staged","unstaged","intermediate_protected"):
            with self.subTest(layer=layer):
                notes, conflicts = history.untracked_history(self.candidates,{**self.layers,layer:["a"]},{"a":"f:new"})
                self.assertFalse(notes)
                self.assertIn("S-010",conflicts)

    def test_control_files_and_links_never_waived(self):
        values = {"AGENTS.md":"f:file","link":"link:target"}
        notes, conflicts = history.untracked_history({"S-001":values},dict(self.layers,untracked=list(values)),values)
        self.assertFalse(notes)
        self.assertEqual(conflicts["S-001"],sorted(values))
