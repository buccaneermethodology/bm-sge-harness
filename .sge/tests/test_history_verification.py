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
        if getattr(self,"manual_case",False):
            self.make_manual()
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

    def test_B3_legal_successor(self):
        self.cli("start",*self.scope)
        self.src.write_text("new")
        second = self.ev.parents[1]/"Goal-S-002"
        (second/"test.log").write_text("逐项复验新版")
        self.capture("S-002")
        finish=("finish","--id","S-002")
        self.cli(*finish,fail="successor_authorization_required")
        edge=dict(**PEER,owner="S-002",epoch=self.epoch,before=self.candidate["app.py"],
                  after=changes.identity(self.root,"app.py"))
        self.host["successors"]={"S-001":{"app.py":edge}}
        self.save()
        self.cli(*finish)
        self.cli("check",fail="blocked")
        edge["completion"]=v.pin(load(second/"completion.json"))
        self.save()
        self.assertEqual(self.cli("check")["ownership"]["app.py"],"S-002")
        edge["before"]=edge["after"]
        self.save()
        self.cli("check",fail="candidate_drift")

    def test_B7_inflight_needs_new_review(self):
        self.cli("start",*self.scope)
        (self.root/"new.py").write_text("new")
        (self.ev.parents[1]/"Goal-S-002/test.log").write_text("验证未继承旧结论")
        self.config.write_bytes(encoded(dict(load(self.config),version="8.0.1")))
        self.capture("S-002",fail="installed_tool_mismatch")
        self.host.pop("install")
        self.save()
        self.capture("S-002",fail="current_review_required")

    def test_B6_range_cannot_be_ci(self):
        self.commit()
        self.cli("start",*self.scope)
        self.src.with_name("independent.py").write_text("new")
        (self.ev.parents[1]/"Goal-S-002/test.log").write_text("独立核验")
        self.capture("S-002")
        self.cli("finish","--id","S-002")
        self.commit()
        self.host["history"]={}
        self.save()
        ref=self.run_cmd("git","rev-parse","HEAD^").decode().strip()
        paths=changes.paths(self.root,ref)
        proof=dict(**PEER,participants=["developer"],task="range",other="S-001",epoch=self.epoch,
            complete=True,shared_base_verified=True,local=sorted(paths),remote=["app.py"],
            candidate=v.pin({p:changes.identity(self.root,p) for p in paths}),
            local_dependencies=["new"],remote_dependencies=["old"])
        self.host["isolation"]={"range":{"S-001":proof}}
        self.save()
        result=self.cli("check","--base",ref)
        self.assertEqual(result["status"],"range_verified")
        self.assertEqual(result["global_status"],"blocked")
        self.cli("check","--ci","--base",ref,fail="missing_trusted_history")
        self.env["CI"]="true"
        self.cli("check","--base",ref,fail="missing_trusted_history")

    def test_B3_removed_uncommitted_history_is_still_required(self):
        import shutil
        self.table.write_text("\n".join(self.table.read_text().splitlines()[:-1])+"\n")
        shutil.rmtree(self.ev.parent)
        self.src.unlink()
        self.cli("check",fail="missing_historical_task")
        self.cli("overview",fail="missing_historical_task")

    def test_B4_incomplete_installer_and_config(self):
        install=self.host["install"]
        name=".sge/project.json"
        pair=install["changes"].pop(name)
        self.save()
        self.cli("check",fail="unrecorded_config_transition")
        install["changes"][name]=pair
        self.arc["version"]="0.0.1"
        self.host["current"]["S-001"]["archive"]=v.pin(self.arc)
        self.save()
        self.cli("check",fail="historical_tool_mismatch")

    def test_B5_individual_risks(self):
        opinion=self.host["current"]["S-001"]
        for key in ("permissions","risk","acceptance","contracts","dependencies"):
            with self.subTest(key=key):
                original=opinion[key]
                opinion[key]=""
                self.save()
                self.cli("check",fail="current_risk_unresolved")
                self.cli("resume",*ID,fail="current_risk_unresolved")
                opinion[key]=original
        self.save()
        self.cli("check")

    def test_B6_partial_stage_recreated_and_nonancestor(self):
        self.run_cmd("git","add","app.py")
        self.src.write_text("OLD")
        self.cli("check",fail="index_worktree_mismatch")
        self.src.write_text("old")
        self.commit()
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
        self.cli("check",fail="candidate_drift")
        self.src.write_text("old")
        (self.root/".git/info/exclude").write_text("app.py\n")
        self.cli("check",fail="candidate_drift")
        (self.root/".git/info/exclude").write_text("")
        self.cli("check")
        self.arc["snapshot"]["files"]["test.log"]="f:"+"0"*64
        self.save()
        self.cli("check",fail="history_snapshot_mismatch")

    def test_B7_current_reassessment_is_operation_specific(self):
        self.cli("start",*self.scope)
        (self.root/"second.py").write_text("new")
        (self.ev.parents[1]/"Goal-S-002/test.log").write_text("升级后再次验证")
        self.config.write_bytes(encoded(dict(load(self.config),version="8.0.1")))
        self.host.pop("install")
        self.save()
        denial=self.capture("S-002",fail="current_review_required")
        token=denial["error"].split(": ")[-1]
        self.host["reassessment"]={token:dict(**PEER,task="S-002",operation="record",
                                               verified=True,missing=[])}
        self.save()
        self.capture("S-002")
        self.cli("finish","--id","S-002",fail="current_review_required")
        self.host["generation"]="next"
        self.save()
        self.capture("S-002",fail="current_review_required")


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
        self.cli("check", "--ci", "--base", "HEAD^", fail="unresolved_failures")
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
        self.assertTrue(self.cli("check", "--ci", "--base", "HEAD^")["global_verified"])

    def test_B2_local_isolation_binds_unresolved_case(self):
        self.fail_case("blocked")
        self.cli("start", "--goal", "Preserve separate counts", *self.scope[2:])
        name = "independent.py"
        (self.root/name).write_text("new")
        (self.ev.parents[1]/"Goal-S-002/test.log").write_text("independent change verified")
        self.capture("S-002")
        finish = ("finish", "--id", "S-002")
        self.cli(*finish, fail="unresolved_failures")
        host = dict(version=1, repo="example", tree=v.tree_id(self.root), generation="A",
                    anchor=changes.head(self.root))
        tool = v.policy(self.root)
        epoch = v.pin(["example",host["tree"],host["anchor"],"A",tool,tool])
        proof = dict(**PEER, epoch=epoch, participants=["developer"], task="S-002", other="S-001",
                     complete=True, shared_base_verified=True, local=[name], remote=[],
                     candidate=v.pin({name:changes.identity(self.root,name)}),
                     local_dependencies=["separate"], remote_dependencies=["old"],
                     failed_candidates={v.pin({}):{}}, other_head="wrong")
        path = self.folder/"simulation.json"
        self.env["SGE_COMPAT_LEDGER"] = str(path)
        host["isolation"] = {"S-002":{"S-001":proof}}
        path.write_bytes(encoded(host))
        self.cli(*finish, fail="unresolved_failures")
        proof["other_head"] = digest((self.ev.parent/"events/000001.json").read_bytes())
        path.write_bytes(encoded(host))
        self.assertEqual(self.cli(*finish)["global_status"], "blocked")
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
        self.cli("check", fail="missing_trusted_history")
        self.cli("resume", *ID, fail="missing_trusted_history")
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
        self.assertTrue(json.loads(report.stdout)["global_verified"])

class LegacyDecision(unittest.TestCase):
    def test_direction(self):
        for text in ('用户明确不同意此次例外', '待确认', '用户同意吗？', '用户同意后又撤回', ''):
            self.assertFalse(history.agreed(text))
        self.assertTrue(history.agreed('用户已口头同意本次草案例外'))

    def test_dependencies(self):
        doc = dict(goal="列出条目", intent={"original": "取自 S-018"})
        events = [dict(kind="amend", accept="按 S-019 的行数计算"),
                  dict(kind="trace", revision={"source":"S-020"}),
                  dict(kind="note", next="提醒 S-021")]
        text = history.dependency_text(doc, events)
        for sid in ("S-018", "S-019", "S-020"):
            self.assertIn(sid, text)
        self.assertNotIn("S-021", text)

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
