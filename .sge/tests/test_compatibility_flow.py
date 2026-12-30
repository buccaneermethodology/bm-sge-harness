"""跨入口组合回归，全部使用临时测试仓，不依赖业务资料。"""
import json
import subprocess
import sys
import unittest
import test_lifecycle as fixture
import test_manual_continuation as manual
import test_update_transaction as tx
from tools import verification as v, adoption
from tools.common import encoded


class Mixed(unittest.TestCase):
    cli = fixture.Lifecycle.cli
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit
    capture = fixture.Lifecycle.capture

    def setUp(self):
        fixture.Lifecycle.setUp(self)
        self.cli("start",*self.scope)
        self.src.write_text("old")
        self.ev.write_text("保留两行")
        self.capture()
        self.cli("finish","--id","S-001")
        self.table = self.root/"Dashboard/Sessions.md"
        self.make_manual()
        config=self.root/".sge/project.json"
        config.write_bytes(encoded(dict(json.loads(config.read_bytes()),version="8.0.0")))

    def make_manual(self):
        self.original = self.ev.parents[1]/"Goal-S-002"
        self.original.mkdir()
        row = ["S-002","BI-001","核实第二份交付","doing",
               "[计划](Artifacts/Goal-S-002/README.md)","清单与原交付一致","核对内容","人工交接"]
        self.table.write_text(self.table.read_text()+"| "+" | ".join(row)+" |\n")
        (self.original/"README.md").write_text("原清单")
        (self.original/"receipt.txt").write_text("已收到清单")
        self.original_files=v.inventory(self.original)

    def test_C1_mixed_uncommitted_history_and_manual(self):
        oldfiles=v.inventory(self.ev.parent)
        task=("--id","S-002")
        cmd=("continue",*task,"--manual","--actor","operator")
        preview=self.cli(*cmd,"--preview")
        token=preview["preview_id"]
        self.assertIn("app.py",self.cli(*cmd,"--apply",token)["prior_unclaimed"])
        (self.original/"manual/new.log").write_text("复核第二份清单已完整")
        self.cli("record",*task,"--entry","清点","--input","清单二","--item","R1",
                 "--observed","完整","--outcome","passed","--evidence","new.log")
        self.assertEqual(self.cli("finish",*task)["candidate"],{})
        self.assertEqual(self.cli("resume","--id","S-001")["verification"]["history"],"recorded")
        self.cli("start",*self.scope)
        (self.root/"new.py").write_text("independent")
        (self.ev.parents[1]/"Goal-S-003/test.log").write_text("独立变更已验证")
        self.capture("S-003")
        result=self.cli("finish","--id","S-003")
        self.assertEqual(result["global_status"],"not_checked")
        self.assertFalse(result["global_verified"])
        report=self.cli("check",fail="untracked_work")
        self.assertIn(".sge/project.json", report["blockers"])
        self.assertNotIn("app.py", report["ownership"])
        self.assertEqual(report["verified_tasks"],["S-002","S-003"])
        self.assertIn("S-001",report["historical_not_reverified"])
        self.assertEqual(oldfiles,v.inventory(self.ev.parent))
        self.assertEqual(self.original_files,v.inventory(self.original,("manual",)))


class Interval(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    cli = fixture.Lifecycle.cli
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit
    capture = fixture.Lifecycle.capture

    def test_other_failure_and_current_change(self):
        self.cli("start",*self.scope)
        self.ev.write_text("首轮失败")
        self.cli("record","--id","S-001","--item","R1","--outcome","failed","--entry","run",
                 "--input","A","--observed","漏项","--evidence","test.log")
        self.commit()
        self.cli("start","--work","research","--goal","独立验证","--builder","reader",
                 "--accept","对照","--counterexample","不能遗漏")
        (self.ev.parent.parent/"Goal-S-002/test.log").write_text("本地对照")
        self.capture("S-002")
        self.assertEqual(self.cli("finish","--id","S-002")["status"],"done")
        self.commit()
        for extra in ([], ["--ci"]):
            report=self.cli("check",*extra,"--base","HEAD^")
            self.assertEqual(report["status"],"range_verified")
            self.assertFalse(report["global_verified"])
            self.assertIn("unresolved_failures",report["global_blockers"]["S-001"])
            self.assertNotIn("S-001",report["blockers"])
        named=self.root/"S-001"
        named.write_text("未认领的同名文件")
        report=self.cli("check","--ci","--base","HEAD^",fail="untracked_work")
        self.assertIn("untracked_work",str(report["blockers"]))
        self.assertIn("unresolved_failures",str(report["global_blockers"]))
        named.unlink()
        self.ev.write_text("替换刚才的失败证据")
        report=self.cli("check","--ci","--base","HEAD^",fail="evidence_drift")
        self.assertIn("S-001",report["blockers"])


class Recovery(unittest.TestCase):
    setUp = manual.Manual.setUp
    cli = manual.Manual.cli
    run_cmd = manual.Manual.run_cmd
    commit = manual.Manual.commit
    approve = manual.Manual.approve
    save = manual.Manual.save

    def test_A4_each_persistence_boundary(self):
        for point in ("intent.json","accession.json","Sessions.md","committed"):
            with self.subTest(point=point):
                apply=self.approve()
                injection="""import runpy,sys
sys.path.insert(0,'.sge')
from tools import manual_continuation as op
put=op._put
def cut(path,value):
    put(path,value)
    if path.name==%r:
        raise OSError('stop-after-write')
op._put=cut
runpy.run_path('.sge/sge.py',run_name='__main__')
""" % point
                p=subprocess.run([sys.executable,"-B","-c",injection,*apply],cwd=self.root,
                                 env=self.env,capture_output=True)
                self.assertNotEqual(p.returncode,0)
                self.assertIn(b"stop-after-write",p.stdout)
                self.cli("check",fail="manual_recovery_required")
                intent=self.root/"Dashboard/.manual-transaction/intent.json"
                token=v.pin(json.loads(intent.read_bytes()))
                before = self.table.read_bytes()
                self.table.write_bytes(before+b"concurrent")
                self.cli(*manual.MANUAL,"--recover",token,fail="manual_recovery_conflict")
                self.assertEqual(self.table.read_bytes(),before+b"concurrent")
                self.table.write_bytes(before)
                reply = self.cli(*manual.MANUAL,"--recover",token)
                self.assertEqual((self.folder1/"manual/accession.json").exists(),point=="committed")
                self.assertEqual(self.cli("resume",*manual.SID)["state"],"doing")
                if point=="committed":
                    self.assertFalse(reply["archive_pending"])
                    self.ev=self.folder1/"manual/test.log"
                    self.ev.write_text("恢复后按原条件复验")
                    manual.fixture.Lifecycle.capture(self)
                    self.assertEqual(self.cli("finish",*manual.SID)["candidate"],{})
                    (self.root/reply["archive"]/"committed").write_text("changed")
                    self.cli("resume",*manual.SID,fail="manual_recovery_archive_drift")

    def test_C2_change_at_preview_and_at_write(self):
        policy=self.root/".sge/project-rules.json"
        original=policy.read_bytes()
        for rule,change in ((True,False),(False,True),(True,True)):
            for stale_input in ("none","handoff"):
                with self.subTest(rule=rule,candidate=change,additional_change=stale_input):
                    apply=self.approve()
                    original_handoff=self.folder1/"handoff.txt"
                    original_bytes=original_handoff.read_bytes()
                    if rule:
                        policy.write_bytes(original+b" ")
                    if change:
                        self.src.write_text("新候选")
                    if stale_input=="handoff":
                        original_handoff.write_text("新的交接要求")
                    self.cli(*apply,fail="manual_preview_changed")
                    self.assertFalse((self.folder1/"manual").exists())
                    policy.write_bytes(original)
                    original_handoff.write_bytes(original_bytes)
                    if change:
                        self.src.unlink()
        self.cli(*self.approve())


class Upgrades(unittest.TestCase):
    setUp = tx.UpdateTransaction.setUp
    update = tx.UpdateTransaction.update

    def test_C3_generation(self):
        before=tx.snapshot(self.app)
        marker=self.app/adoption.STORE/"generation"
        self.assertTrue(self.update()["applied"])
        first=marker.read_bytes()
        self.assertTrue(adoption.adopt(self.new,self.app,rollback=True,apply=True)["applied"])
        second=marker.read_bytes()
        self.assertEqual(before,tx.snapshot(self.app))
        self.assertTrue(self.update()["applied"])
        self.assertEqual(len({first,second,marker.read_bytes()}),3)


class RecoveryIntegrity(Recovery):
    # 复用夹具，避免重复运行父类测试。
    test_A4_each_persistence_boundary = None
    test_C2_change_at_preview_and_at_write = None

    def interrupted(self, cleanup=None, args=None):
        args = args or self.approve()
        injection = """import pathlib,runpy,sys
sys.path.insert(0,'.sge')
from tools import manual_continuation as op
put=op._put
unlink=pathlib.Path.unlink
point=%r
def cut(path,value):
    put(path,value)
    if point is None and path.name=='committed':
        raise OSError('injected-stop')
def remove(path,*args,**kwargs):
    result=unlink(path,*args,**kwargs)
    if path.parent.name=='.manual-transaction' and path.name==point:
        raise OSError('injected-stop')
    return result
op._put=cut
pathlib.Path.unlink=remove
runpy.run_path('.sge/sge.py',run_name='__main__')
""" % cleanup
        p = subprocess.run([sys.executable,"-B","-c",injection,*args],cwd=self.root,
                           env=self.env,capture_output=True)
        self.assertIn(b"injected-stop",p.stdout)
        tx = self.root/"Dashboard/.manual-transaction"
        intent = tx/"intent.json" if cleanup is None else tx.with_suffix(".committed")
        token = v.pin(json.loads(intent.read_bytes()))
        self.cli("resume",*manual.SID,fail="manual_recovery_required")
        result=self.cli(*manual.MANUAL,"--recover",token)
        self.cli("resume",*manual.SID)
        return self.root/result["archive"]

    def test_missing_archive_or_marker_blocks_all(self):
        archive=self.interrupted()
        for path in (archive/"committed",archive,archive.parent/"recovery.json"):
            with self.subTest(path=path.name):
                hold=self.folder/"hold"
                path.rename(hold)
                for cmd in (("resume",*manual.SID),("finish",*manual.SID),("check",),("overview",)):
                    self.cli(*cmd,fail="manual_recovery_")
                hold.rename(path)
                self.cli("resume",*manual.SID)
        self.ev=archive.parent/"test.log"
        self.ev.write_text("实际逐项核验完成")
        manual.fixture.Lifecycle.capture(self)
        self.cli("finish",*manual.SID)
        self.cli("check")

    def test_cleanup_interrupted_twice(self):
        self.interrupted("intent.json")
        self.interrupted("committed",("note",*manual.SID,"--owner","worker","--next","确认清单"))
        self.assertEqual(len(list((self.folder1/"manual").glob(".recovered-*"))),2)
