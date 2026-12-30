"""隔离项目内的范围复核。测试回执不代表实际独验。"""
import json
from pathlib import Path
import shutil
import sys
import unittest
import test_lifecycle as fixture

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.common import encoded, digest
from tools import successor


class Successor(unittest.TestCase):
    setUp = fixture.Lifecycle.setUp
    commit = fixture.Lifecycle.commit
    cli = fixture.Lifecycle.cli
    run_cmd = fixture.Lifecycle.run_cmd

    def test_receipt_and_drift(self):
        self.env.pop("SGE_TEMPLATE_SHA256",None)
        base = self.run_cmd("git","rev-parse","HEAD").decode().strip()
        path = self.root/"README.md"
        path.write_text(path.read_text()+"\n范围测试\n")
        index = self.root/".sge/template-sha256.json"
        hashes = json.loads(index.read_bytes())
        hashes["README.md"] = digest(path.read_bytes())
        index.write_bytes(encoded(hashes))
        self.commit()
        dist = self.folder/"dist"
        shutil.copytree(self.root,dist,ignore=shutil.ignore_patterns(".git"))
        self.cli("start","--work","research","--high","--goal","复核历史文件","--builder","author",
                 "--accept","对照文件变化","--counterexample","不能遗漏文件")
        check = ("successor","--base",base,"--id","S-001","--distribution",str(dist))
        preview = self.cli(*check,fail="pending_independent_review")
        m = preview["manifest"]
        self.assertEqual(m["open"],["S-001"])
        self.assertEqual(sorted(m["distribution"]),[".sge/template-sha256.json","README.md"])
        report = self.ev.parent/"successor-review.json"
        ledger = self.folder/"ledger.json"
        self.env["SGE_REVIEW_LEDGER"] = str(ledger)
        verify = (*check,"--receipt",str(report))
        def put(actor="examiner", **kw):
            data = dict(version=1,actor=actor,origin="fixture",binding=preview["binding"],task="S-001",
                        head=m["head"],base=base,distribution=sorted(m["distribution"]),
                        local=sorted(m["local"]),open=m["open"],verdict="verified",
                        evidence="fixture.log",limitations="仅测试")
            data.update(kw)
            report.write_bytes(encoded(data))
            ledger.write_bytes(b"invalid")
        put("AUTHOR")
        self.cli(*verify,fail="independent_origin_unverified")
        put(distribution=["README.md"])
        self.cli(*verify,fail="review_scope_mismatch")
        put(head=base)
        self.cli(*verify,fail="review_candidate_mismatch")
        put()
        result = self.cli(*verify)
        self.assertFalse(result["may_publish"] or result["tasks_closed"] or result["identity_verified"])
        ledger.unlink()
        self.assertEqual(result["receipt"],self.cli(*verify)["receipt"])
        outside = self.folder/"review.json"
        report.rename(outside)
        self.assertEqual(result["receipt"],self.cli(*check,"--receipt",str(outside))["receipt"])
        outside.rename(report)
        put(origin="")
        self.cli(*verify,fail="independent_origin_unverified")
        put(evidence="")
        self.cli(*verify,fail="incomplete_review")
        put()
        self.assertFalse(result["global_verified"])
        self.ev.write_text("新增原始记录")
        self.cli(*verify,fail="review_candidate_mismatch")
        self.cli("start","--work","research","--goal","旁支任务","--builder","examiner",
                 "--accept","检查本地文件","--counterexample","不可漏项")
        (self.ev.parent.parent/"Goal-S-002/start.json").write_bytes(b"damaged")
        follow = self.cli(*check,fail="pending_independent_review")["manifest"]
        self.assertEqual(follow["sessions"]["S-002"]["observation"],"unknown")
        self.assertEqual(follow["participants"],["author"])
        self.assertEqual(follow["open"],["S-001","S-002"])
        (dist/"README.md").write_text("变更")
        self.cli(*verify,fail="distribution_drift")

    def test_missing_history(self):
        result=successor.history(self.root, {"one":"new"}, {"S-001":{"one":"old"}}, {})
        self.assertEqual(result,[dict(path="one", task="S-001", prior="old", now="new",
                                      matching_baselines=[], observation="missing_prior_snapshot")])
