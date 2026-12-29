"""原值复验的最小反例。"""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.replay_binding import inspect


class Replay(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.task = Path(d.name).resolve() / "Goal-S-001"
        (self.task/"events").mkdir(parents=True)
        self.save(1, ["htt:foo", "htt:foo", 1])

    def save(self, n, values, item="R1", entry="probe", task="S-001"):
        outcome = "failed" if n == 1 else "passed"
        raw = json.dumps(dict(schema="sge-replay-v1", task=task, item=item, entry=entry,
                              outcome=outcome, cases=[dict(input=v, outcome=outcome) for v in values])).encode()
        name = f"report{n}.json"
        (self.task/name).write_bytes(raw)
        (self.task/"events"/f"{n:06}.json").write_text(json.dumps(dict(
            kind="record", outcome=outcome, item=item, entry=entry, input="同一组",
            evidence=name, sha256=hashlib.sha256(raw).hexdigest())))

    def test_variants_and_later_repair(self):
        self.save(2, ["htt:example.com", "htt:foo", True])
        self.assertEqual(inspect(self.task)["comparisons"][0]["missing"], 2)
        self.save(3, [1, "htt:foo", "htt:foo", "more"])
        result = inspect(self.task)
        self.assertEqual([x["status"] for x in result["comparisons"]], ["missing_inputs", "inputs_preserved"])
        self.assertEqual(result["unresolved"], [])
        self.assertFalse(result["authority"])

    def test_wrong_item_and_changed_entry(self):
        self.save(2, [1], item="R2")
        self.assertEqual(inspect(self.task)["comparisons"], [])
        self.save(3, [1], entry="other")
        self.assertEqual(inspect(self.task)["comparisons"][0]["status"], "changed_declaration")

    def test_wrong_task_and_drift(self):
        self.save(2, [1], task="S-002")
        self.assertEqual(inspect(self.task)["comparisons"][0]["bindings"][1], "wrong_context")
        (self.task/"report1.json").write_text("{}")
        self.assertEqual(inspect(self.task)["comparisons"][0]["bindings"][0], "drift")
        self.assertTrue(inspect(self.task)["unresolved"])

    def test_unreadable(self):
        (self.task/"events"/"000002.json").write_text("not json")
        self.assertEqual(inspect(self.task)["visibility"], "partial")
