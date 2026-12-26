"""独立的临时仓与模拟宿主。不会生成实际复核凭据。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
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
        report = self.folder/"received.json"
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
            ledger.write_bytes(encoded({digest(report.read_bytes()):dict(actor=actor,origin="fixture",independent=True)}))
        put("AUTHOR")
        self.cli(*verify,fail="independent_origin_unverified")
        put(distribution=["README.md"])
        self.cli(*verify,fail="review_scope_mismatch")
        put(head=base)
        self.cli(*verify,fail="review_candidate_mismatch")
        put()
        result = self.cli(*verify)
        self.assertFalse(result["may_publish"] or result["tasks_closed"])
        self.cli("check",fail="pending_tasks")
        self.ev.write_text("新增原始记录")
        self.cli(*verify,fail="review_candidate_mismatch")
        (dist/"README.md").write_text("变更")
        self.cli(*verify,fail="distribution_drift")

    def test_missing_history(self):
        with self.assertRaisesRegex(ValueError,"missing_prior_snapshot"):
            successor.history(self.root, {"one":"new"}, {"S-001":{"one":"old"}}, {})
