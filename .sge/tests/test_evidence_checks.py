"""固定答案来自 A08–16、21 的反例。样本只代表本地观察记录。"""
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from copy import deepcopy
from tools.evidence_checks import evaluate, oracle_digest


def sample():
    candidate = dict(base="old", tree="isolated", path="copy", digest="new")
    case = dict(entry="copy/save/reopen", input="pdf:null:null", role="reader",
                environment="browser", substitute="none", layer="runtime")
    oracle = dict(source="业务约定", origin="contract", frozen=1, expected=["guard", "pdf"],
                  mode="set", bad=["pdf"], good=["pdf", "guard"], conflict="none")
    rule = dict(case=case, oracle=oracle, oracle_digest=oracle_digest(oracle), repair=dict(before="old", failure=["pdf"]),
                required=["answer", "neighbor", "integration"], stage="local")
    def record(digest, time, actual):
        return dict(id="copy", case=case.copy(), digest=digest, at=time, ref=str(time),
                    actual=actual, reached=True)
    first = record("old", 3, ["pdf"])
    current = record("new", 5, ["pdf", "guard"])
    current.update(stage="local", reports=dict(answer="pass", neighbor="pass",
                                              integration="pass"), advice={})
    return dict(version=1, sections=[], candidate=candidate, requirements=["copy"], rules={"copy": rule},
                evidence=[current], history=[first], facts={"fix": 4})


def scenarios():
    return dict(parents={"save": ["a", "b"]}, catalog={"save": ["a", "b"]},
                digest="new", runs=[dict(parent="save", passed=True, validator="save",
                                         ref="log", markers=["a", "b"])])


class Checks(unittest.TestCase):
    def setUp(self):
        self.c = sample()
        self.r = self.c["rules"]["copy"]
        self.e = self.c["evidence"][0]

    def status(self):
        result = evaluate(self.c)
        self.assertFalse(result["may_publish"])
        return result["checks"][0]["status"]

    def test_same_case(self):
        self.assertEqual(self.status(), "pass")
        self.r["oracle"]["conflict"] = "fixture_locator"
        self.assertEqual(self.status(), "pass")
        self.e["case"]["input"] = "pdf:{}"
        self.assertNotEqual(self.status(), "pass")

    def test_copy_or_relax(self):
        self.r["oracle"].update(origin="candidate", source="renamed")
        self.assertEqual(self.status(), "fail")
        self.r["oracle"].update(origin="contract", conflict="business")
        self.assertEqual(self.status(), "unknown")
        self.r["oracle"].update(conflict="none", frozen=3)
        self.assertNotEqual(self.status(), "pass")

    def test_import_error(self):
        self.c["history"][0]["reached"] = False
        self.assertNotEqual(self.status(), "pass")

    def test_wrong_first(self):
        self.c["history"].insert(0, dict(self.c["history"][0], at=2, actual=["error"]))
        self.assertNotEqual(self.status(), "pass")

    def test_bad_control(self):
        self.r["oracle"]["bad"] = ["pdf", "guard"]
        self.r["oracle_digest"] = oracle_digest(self.r["oracle"])
        self.assertEqual(self.status(), "fail")

    def test_lost_guard(self):
        self.e["actual"] = ["pdf"]
        self.assertEqual(self.status(), "fail")

    def test_gate(self):
        self.e["advice"] = {"style": "不影响结果"}
        self.assertEqual(self.status(), "pass")
        self.e["reports"]["answer"] = "not_run"
        self.assertEqual(self.status(), "unknown")

    def test_limits(self):
        for layer in ("index", "commit", "component", "image"):
            self.e["case"]["layer"] = layer
            self.assertEqual(self.status(), "unknown")

    def test_replay(self):
        for key in ("component", "reader_ui", "reader_response", "editor2", "template",
                    "prewrite", "async", "image", "direct", "runtime", "novice"):
            rule = deepcopy(self.r)
            del rule["repair"]
            rule["case"]["layer"] = key
            self.c["rules"][key] = rule
            self.c["requirements"].append(key)
            if key in ("component", "image", "reader_ui", "reader_response"):
                self.c["evidence"].append(dict(self.e, id=key, case=rule["case"]))
        self.e["actual"] = ["pdf"]
        states = {v["id"]: v["status"] for v in evaluate(self.c)["checks"]}
        self.assertEqual(states.pop("copy"), "fail")
        for key in ("component", "image", "reader_ui", "reader_response"):
            self.assertEqual(states.pop(key), "pass")
        self.assertEqual(set(states.values()), {"unknown"})

    def test_catalog(self):
        self.c["scenarios"] = s = scenarios()
        self.assertTrue(evaluate(self.c)["ready"])
        s["catalog"]["save"] = ["a", "fake"]
        out = evaluate(self.c)
        self.assertFalse(out["ready"])
        self.assertEqual(out["coverage"]["missing"], [["save", "b"]])
        self.assertEqual(out["coverage"]["extra"], [["save", "fake"]])

    def test_no_child_markers(self):
        self.c["scenarios"] = s = scenarios()
        s["runs"][0]["markers"] = []
        self.assertEqual(evaluate(self.c)["coverage"]["children"], [0, 2])
        s["runs"][0].update(markers=["a", "b"], passed=False)
        self.assertFalse(evaluate(self.c)["ready"])

    def test_alias(self):
        self.c["manual"] = m = dict(command="new", documented="old", args="--check",
                                    version="2", policy="local", example="demo",
                                    scope="local", tested=["new"])
        self.assertFalse(evaluate(self.c)["ready"])
        spec = {k: m[k] for k in ("args", "version", "policy", "example", "scope")}
        m.update(alias="old", tested=["old", "new"], observed={"new": spec, "old": spec})
        self.assertTrue(evaluate(self.c)["ready"])

    def test_adopt(self):
        self.c["target"] = dict(name="main", scope="knowledge")
        self.assertFalse(evaluate(self.c)["ready"])
        self.c["decision"] = d = dict(candidate=self.c["candidate"], target=self.c["target"],
                                      actor="owner", ref="decision", verified=True, blocks=[])
        self.assertTrue(evaluate(self.c)["ready"])
        d["candidate"] = dict(d["candidate"], digest="old")
        self.assertFalse(evaluate(self.c)["ready"])

    def test_unknown(self):
        for c in (None, {}, dict(self.c, version=2), dict(self.c, rules={})):
            self.assertFalse(evaluate(c)["ready"])

    def test_changed_oracle(self):
        self.r["oracle"].update(expected=["pdf"], good=["pdf"], bad=["guard"],
                                conflict="fixture_locator")
        self.r["repair"]["failure"] = ["guard"]
        self.c["history"][0]["actual"] = ["guard"]
        self.e["actual"] = ["pdf"]
        self.assertNotEqual(self.status(), "pass")

    def test_substitute(self):
        self.r["case"]["substitute"] = self.e["case"]["substitute"] = "mock"
        self.c["history"][0]["case"]["substitute"] = "mock"
        self.assertNotEqual(self.status(), "pass")

    def test_missing_mandatory_sections(self):
        self.c["sections"] = ["manual", "scenarios", "target"]
        self.assertFalse(evaluate(self.c)["ready"])

    def test_real_local_repair(self):
        # 本地真实文件往返，错误函数只写首行，修正后完整写回。
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "rows.txt"
            def write_read(rows):
                path.write_text("\n".join(rows), encoding="utf-8")
                return path.read_text(encoding="utf-8").splitlines()
            rows = ["甲", "乙"]
            self.r["oracle"].update(expected=["甲", "乙"], good=["甲", "乙"], bad=["甲"], mode="exact")
            self.r["oracle_digest"] = oracle_digest(self.r["oracle"])
            self.r["case"].update(entry="write_read", environment="local", role="writer", input="甲乙")
            self.r["repair"]["failure"] = ["甲"]
            first = self.c["history"][0]
            first.update(case=self.r["case"], actual=write_read(rows[:1]))
            self.e.update(case=self.r["case"], actual=write_read(rows[:1]))
            self.e["reports"]["neighbor"] = "pass" if write_read([]) == [] else "fail"
            self.e["reports"]["integration"] = "pass" if write_read(["甲","甲"]) == ["甲","甲"] else "fail"
            self.assertEqual(self.status(), "fail")
            self.e["actual"] = write_read(rows)
            self.assertEqual(self.status(), "pass")

    def test_first_tie(self):
        self.c["history"].append(dict(self.c["history"][0], actual=["other"]))
        self.assertNotEqual(self.status(), "pass")

    def test_undeclared_warning(self):
        self.e["reports"]["style"] = "warning"
        self.assertNotEqual(self.status(), "pass")
        self.e["advice"]["style"] = "只改样式"
        self.assertEqual(self.status(), "pass")

    def test_bad_stage(self):
        self.e["stage"] = "preview"
        self.assertEqual(self.status(), "unknown")

    def test_alias_arguments(self):
        self.c["manual"] = dict(command="new", documented="old", args="--check",
                                version="2", policy="local", example="demo", scope="local",
                                alias="old", tested=["new", "old"],
                                observed={"old": {"args":"--wrong"}, "new":{}})
        self.assertFalse(evaluate(self.c)["ready"])

    def test_unknown_parent(self):
        self.c["scenarios"] = s = scenarios()
        s["runs"][0].update(validator="pageVisible")
        self.assertFalse(evaluate(self.c)["ready"])

    def test_permission_layers(self):
        self.e["case"]["role"] = "admin"
        self.assertEqual(self.status(), "unknown")
        self.e["case"]["role"] = "reader"
        self.assertEqual(self.status(), "pass")

    def test_catalog_unenumerated(self):
        self.c["scenarios"] = dict(parents={"save": None}, catalog={}, digest="new", runs=[])
        self.assertFalse(evaluate(self.c)["ready"])
