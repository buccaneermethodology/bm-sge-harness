"""固定样本来自 A17–19。预算以最小整数单位计。"""
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
from tools.experiment_budget import evaluate, fingerprint, metrics


def sample():
    plan = dict(candidate="v1", debug=["d"], holdout=["a"], controls=["A", "E"], baseline="v0",
                blind="fresh", cache="off", order="random", unknown="keep", stop="limit",
                fixed="snapshot", minimum=2)
    budget = dict(scope="task", limit=6, objects={"o": 6}, attempts=2, source="grant")
    ctx = dict(version=1, rules=budget, plan=plan, frozen=fingerprint(plan), candidate="v1",
               history=[], request=[dict(id="one", object="o", cap=6)], samples=[],
               replay=[dict(config="fixture", request="a", response="pdf", expected="pdf",
                            output="pdf", candidate="v1", ref="artifact")])
    ctx["replay_digest"] = fingerprint(ctx["replay"])
    seal(ctx)
    return ctx


def seal(c):
    c["head"] = fingerprint([c["rules"], c["history"]])


def reserve(c):
    c["history"].extend(evaluate(c)["reservations"])
    c["request"] = []
    seal(c)


def receipt(c, used=3):
    c["history"].append(dict(kind="receipt", id="one", scope="task", used=used, ref="log"))
    seal(c)


def run(group):
    return dict(case="a", group=group, context=group, fixed="snapshot", feedback=False,
                cache=False, status="pass", ref="r", candidate="v1")


class Budget(unittest.TestCase):
    def setUp(self):
        self.c = sample()

    def test_parallel_resume(self):
        c = self.c
        c["request"].append(dict(id="two", object="o", cap=6))
        self.assertEqual(len(evaluate(c)["reservations"]), 1)
        reserve(c)
        c = json.loads(json.dumps(c))
        c["request"] = [dict(id="two", object="o", cap=3)]
        self.assertFalse(evaluate(c)["reservations"])
        receipt(c)
        self.assertEqual(evaluate(c)["remaining"], 3)
        self.assertEqual(len(evaluate(c)["reservations"]), 1)
        c["history"] = []
        self.assertFalse(evaluate(c)["reservations"])

    def test_overrun(self):
        reserve(self.c)
        receipt(self.c, 7)
        self.c["samples"] = [run("A"), run("E")]
        result = evaluate(self.c)
        self.assertFalse(result["ready"])
        self.assertEqual(result["remaining"], -1)
        self.assertEqual(result["checks"][-1]["status"], "pass")

    def test_bad_budget(self):
        for cap in (-1, True, 0, 7, 2.5):
            self.c["request"][0]["cap"] = cap
            self.assertFalse(evaluate(self.c)["reservations"])

    def test_minimum(self):
        self.c["request"] = []
        self.c["samples"] = [run("A"), run("E")]
        self.assertTrue(evaluate(self.c)["ready"])
        self.c["plan"]["minimum"] = 3
        self.assertFalse(evaluate(self.c)["ready"])
        self.c["frozen"] = fingerprint(self.c["plan"])
        self.assertFalse(evaluate(self.c)["ready"])

    def test_leak(self):
        self.c["request"] = []
        for change in (dict(feedback=True), dict(cache=True), dict(context="A"),
                       dict(case="d"), dict(status="unknown"), dict(fixed="other")):
            self.c["samples"] = [run("A"), dict(run("E"), **change)]
            self.assertFalse(evaluate(self.c)["ready"])

    def test_offline(self):
        for key in ("output", "response", "expected", "candidate"):
            c = sample()
            c["replay"][0][key] = "different"
            self.assertEqual(evaluate(c)["checks"][-1]["status"], "fail")
            self.assertFalse(evaluate(c)["may_publish"])

    def test_metrics(self):
        self.assertIsNone(metrics([])["timely"])
        self.assertEqual(metrics([dict(timely=[1, 2]), dict(timely=[1, 3])])["timely"], 0.4)

    def test_minimum_without_invented_limit(self):
        c = self.c
        del c["plan"]["minimum"]
        c["frozen"] = fingerprint(c["plan"])
        c.update(request=[], samples=[run("A"), run("E")])
        self.assertTrue(evaluate(c)["ready"])

    def test_retry(self):
        c = self.c
        reserve(c)
        receipt(c, 1)
        c["request"] = [dict(id="two", object="o", cap=1)]
        reserve(c)
        c["history"].append(dict(kind="receipt", id="two", scope="task", used=1, ref="r2"))
        seal(c)
        c["request"] = [dict(id="three", object="o", cap=1)]
        self.assertFalse(evaluate(c)["reservations"])

    def test_concurrent_compare_append(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        lock, barrier = threading.Lock(), threading.Barrier(2)
        c = self.c
        def writer(name):
            result = evaluate(dict(c, request=[dict(id=name, object="o", cap=6)]))
            barrier.wait(timeout=5)
            with lock:
                if c["head"] != result["head"]:
                    return False
                c["history"].extend(result["reservations"])
                seal(c)
                return True
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(writer, ["one", "two"])), 1)
        self.assertEqual(evaluate(c)["remaining"], 0)

    def test_repeated_trials(self):
        c = self.c
        c["plan"].update(repeats=2, minimum=4)
        c["frozen"] = fingerprint(c["plan"])
        c.update(request=[], samples=[dict(run(g), repeat=i, context=g+str(i))
                                      for g in ("A","E") for i in (1,2)])
        self.assertTrue(evaluate(c)["ready"])
        c["samples"][1]["repeat"] = 1
        self.assertFalse(evaluate(c)["ready"])

    def test_group_designs(self):
        for groups, cases in ((["M","M1","A","B","C","D","E"], ["a"]),
                              (["old","new"], ["same-report"]),
                              (["base","policy","routing","tool","manual"],
                               ["S-%03d" % n for n in range(1,7)])):
            c = sample()
            c["plan"].update(controls=groups, holdout=cases)
            c["frozen"] = fingerprint(c["plan"])
            c.update(request=[], samples=[dict(run(g), case=x, context=g+x)
                                          for x in cases for g in groups])
            self.assertTrue(evaluate(c)["ready"])
            c["samples"].pop()
            self.assertFalse(evaluate(c)["ready"])

    def test_object_and_drift(self):
        c = self.c
        c["rules"]["objects"] = {"o": 2, "b": 4}
        seal(c)
        self.assertFalse(evaluate(c)["reservations"])
        c["request"][0]["cap"] = 2
        self.assertEqual(len(evaluate(c)["reservations"]), 1)
        c["candidate"] = "other"
        self.assertFalse(evaluate(c)["reservations"])

    def test_replay_pin(self):
        c = self.c
        c["replay"][0].update(response="wrong", expected="wrong", output="wrong")
        self.assertNotEqual(evaluate(c)["checks"][-1]["status"], "pass")

    def test_no_external(self):
        from unittest.mock import patch
        with patch("socket.socket", side_effect=AssertionError("意外联网")):
            self.assertEqual(evaluate(self.c)["checks"][-1]["status"], "pass")

    def test_unknown_budget(self):
        c = self.c
        for field in ("head","history","rules","plan","frozen"):
            broken = c.copy()
            del broken[field]
            self.assertFalse(evaluate(broken)["reservations"])
        c["history"] = [dict(kind="receipt", id="missing", scope="task", ref="log", used=0)]
        seal(c)
        self.assertFalse(evaluate(c)["reservations"])

    def test_three_below_minimum(self):
        c = self.c
        c["plan"].update(controls=["A","B","E"], minimum=4)
        c["frozen"] = fingerprint(c["plan"])
        c.update(request=[], samples=[run(g) for g in ("A","B","E")])
        self.assertFalse(evaluate(c)["ready"])
