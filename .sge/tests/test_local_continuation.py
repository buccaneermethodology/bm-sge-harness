"""对照本地原件、接续事务及可恢复清理，不使用仓外授权。"""
import json
import subprocess
import sys
import unittest
import test_manual_continuation as fixture
import test_lifecycle as lifecycle
from tools import changes, cleanup_classification as cleanup, verification
from tools.common import encoded


class LocalContinuation(unittest.TestCase):
    run_cmd = fixture.Manual.run_cmd
    cli = fixture.Manual.cli
    commit = fixture.Manual.commit
    save = fixture.Manual.save

    def setUp(self):
        fixture.Manual.setUp(self)
        self.path.write_bytes(b"invalid")
        self.args = fixture.MANUAL

    def test_local_only(self):
        token = self.cli(*self.args, "--preview")["preview_id"]
        self.path.unlink()
        self.cli(*self.args, "--apply", token)
        self.cli("finish", *fixture.SID, fail="unresolved_requirements")
        self.ev = self.folder1/"manual/test.log"
        self.ev.write_text("清单十项逐项核对，末项存在")
        lifecycle.Lifecycle.capture(self)
        self.assertEqual(self.cli("finish", *fixture.SID)["status"], "done")
        self.assertEqual(self.cli("resume", *fixture.SID)["state"], "done")
        self.ev.write_text("修改")
        self.cli("resume", *fixture.SID, fail="evidence_drift")

    def test_failure_carried(self):
        case = dict(parent=self.row[5], source=self.page.relative_to(self.root).as_posix(),
                    entry="核对", input="十项", expected="末项存在")
        (self.folder1/"handoff.json").write_bytes(encoded(dict(failures=[case])))
        token = self.cli(*self.args, "--preview")["preview_id"]
        self.assertIn("F1", self.cli(*self.args,"--apply",token)["pending"])
        self.page.write_text("替换")
        self.cli("resume", *fixture.SID, fail="manual_original_drift")

    def test_cleanup_backup(self):
        self.src.write_bytes(b"unsaved")
        start = changes.baseline(self.root)
        record = dict(id="S-001", builder="worker", scope_version=2, scope=[],
                      route=dict(work=["implementation"],high=False,external=False,
                                 classification="implementation",intake={"mode":"ordinary"}),
                      intent={"inline":True},baseline=start,plan={"level":"local"})
        config = dict(high_risk_paths=[],knowledge_required_paths=[])
        state = dict(events=[], head="0"*64)
        backup = self.folder1/"cleanup-originals/app.py"
        backup.parent.mkdir()
        backup.write_bytes(self.src.read_bytes())
        self.src.unlink()
        delta = changes.delta(self.root, start)
        event = cleanup.prepare(self.root,config,record,state,delta)
        self.assertEqual(event["files"],1)
        state["events"].append(dict(event,kind=cleanup.KIND,previous=state["head"]))
        cleanup.checked(self.root,config,record,state,delta)
        backup.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError,"cleanup_archive_drift"):
            cleanup.checked(self.root,config,record,state,delta)
        backup.unlink()
        with self.assertRaisesRegex(ValueError,"cleanup_original_missing"):
            cleanup.checked(self.root,config,record,state,delta)

    def test_interrupted_without_external_approval(self):
        token = self.cli(*self.args, "--preview")["preview_id"]
        program = """import runpy,sys
sys.path.insert(0,'.sge')
from tools import manual_continuation as op
put = op._put
def stop(path,value):
    if path.name == 'Sessions.md':
        raise OSError('interrupted')
    put(path,value)
op._put=stop
runpy.run_path('.sge/sge.py',run_name='__main__')
"""
        run = subprocess.run([sys.executable, "-B", "-c", program, *self.args, "--apply", token],
                             env=self.env, cwd=self.root, capture_output=True)
        self.assertIn(b"interrupted",run.stdout)
        intent = self.root/"Dashboard/.manual-transaction/intent.json"
        code = verification.pin(json.loads(intent.read_bytes()))
        self.cli(*self.args, "--recover", "a"*64, fail="manual_recovery_mismatch")
        acc = self.folder1/"manual/accession.json"
        raw = acc.read_bytes()
        acc.write_text("第三方变更")
        self.cli(*self.args, "--recover", code, fail="manual_recovery_conflict")
        self.assertEqual(acc.read_text(), "第三方变更")
        acc.write_bytes(raw)
        self.assertEqual(self.cli(*self.args, "--recover", code)["status"], "recovered")
        self.assertEqual(self.cli("resume", *fixture.SID)["state"], "doing")
