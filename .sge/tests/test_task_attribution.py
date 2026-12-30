"""同仓交错开工。通过真实命令生成任务材料，不依靠目录白名单。"""
import sys
import unittest
from unittest.mock import patch
import test_lifecycle as fixture
sys.path.insert(0, str(fixture.ROOT / ".sge"))
from tools import changes
from tools.common import load


class Attribution(unittest.TestCase):
    run_cmd = fixture.Lifecycle.run_cmd
    commit = fixture.Lifecycle.commit
    cli = fixture.Lifecycle.cli
    capture = fixture.Lifecycle.capture

    def setUp(self):
        fixture.Lifecycle.setUp(self)
        self.cli("start", *self.scope)
        self.record = load(self.ev.parent/"start.json")
        self.src.write_text("first")
        self.ev.write_text("first case")
        self.capture()
        self.cli("start", "--goal", "修复另外一个模块", *self.scope[2:])
        self.other = self.root/"other.py"
        self.other.write_text("second")
        self.peer = self.ev.parents[1]/"Goal-S-002"/"test.log"
        self.peer.write_text("second case")
        self.capture("S-002")

    def delta(self, **overrides):
        return changes.task_delta(self.root, dict(self.record, **overrides))

    def test_independent(self):
        self.assertIn("other.py", self.delta())
        self.cli("finish","--id","S-002")
        self.assertEqual(set(self.delta()), {"app.py"})
        with patch("tools.scope.inline_review_required", return_value=True):
            self.assertIn("other.py", self.delta())
        self.assertIn("other.py", self.delta(scope=["other.py"]))
        self.assertIn("other.py", self.delta(verification={}, legacy_start="archived",
                                              scope=["other.py"]))
        self.assertEqual(set(self.delta(verification={}, legacy_start="archived")), {"app.py"})
        self.other.chmod(0o755)
        self.assertIn("other.py", self.delta())
        self.other.chmod(0o644)
        self.peer.write_text("altered evidence")
        self.assertIn("other.py", self.delta())
        self.peer.write_text("second case")
        self.commit()
        self.assertEqual(set(self.delta()), {"app.py"})
        self.other.write_text("third")
        self.assertIn("other.py", self.delta())
        self.other.write_text("second")
        self.cli("note","--id","S-001","--owner","developer","--next","复核提交与本项交付")
        self.cli("finish","--id","S-001")
        self.assertEqual(set(load(self.ev.parent/"completion.json")["candidate"]), {"app.py"})

    def test_overlap_and_unknown(self):
        self.src.write_text("modified in second task")
        self.capture("S-002")
        self.cli("finish","--id","S-002")
        self.assertIn("app.py", self.delta())
        self.assertIn("app.py", self.delta(verification={}, legacy_start="archived"))
        path = self.root/".sge"/"unknown.py"
        path.write_text("unknown")
        self.commit()
        self.assertIn(".sge/unknown.py", self.delta(legacy_start="archived",
                      upgrade_head=changes.head(self.root)))
        self.cli("finish","--id","S-001",fail="protected_paths")
