"""仅使用受信源码和临时项目，不访问外网或真实全局安装。"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".sge"))
from tools import adoption, portability, skills

BASE = dict(version=1, event="install", work="export")
EVAL = "llm-artifact-evaluator"


def status(result, code):
    return next(c["status"] for c in result["checks"] if c["id"] == code)


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        env = patch.dict(os.environ, HOME=str(self.base), AGENT_SKILLS_ROOT=str(self.base / "external"))
        env.start()
        self.addCleanup(env.stop)

    def test_sources(self):
        first = portability.evaluate(BASE, root=ROOT)
        self.assertEqual(status(first, "A30"), "pass")
        self.assertEqual(len(first["sources"]), 7)
        resume = dict(BASE, event="resume")
        self.assertEqual(status(portability.evaluate(resume, root=ROOT), "A31"), "unknown")
        old = first["sources"]
        self.assertEqual(status(portability.evaluate(resume, root=ROOT, previous=old), "A31"), "pass")
        args = dict(root=ROOT, global_skills=[EVAL])
        self.assertEqual(status(portability.evaluate(BASE, **args), "A31"), "fail")
        ext = self.base / "external" / EVAL
        shutil.copytree(ROOT / ".sge/skills" / EVAL, ext)
        self.assertEqual(status(portability.evaluate(resume, previous=old, **args), "A31"), "fail")
        new = portability.evaluate(BASE, **args)["sources"]
        self.assertEqual(new[EVAL]["source"], "global")
        upgrade = dict(BASE, event="upgrade")
        refreshed = portability.evaluate(upgrade, previous=old, target=new, **args)
        self.assertTrue(refreshed["changed"])
        self.assertEqual(refreshed["sources"], new)
        self.assertEqual(status(portability.evaluate(upgrade, previous={"bad": {}}, target=new, **args), "A31"),
                         "unknown")
        self.assertEqual(status(portability.evaluate(BASE, previous=old, **args), "A31"), "fail")
        (ext / "VERSION").write_text("2.0.0")
        self.assertEqual(status(portability.evaluate(resume, previous=new, **args), "A31"), "fail")
        (ext / "references/REFERENCE.md").unlink()
        self.assertEqual(status(portability.evaluate(BASE, **args), "A31"), "fail")
        self.assertEqual(status(portability.evaluate(BASE, root=ROOT, global_skills=[skills.REVIEW]), "A31"), "fail")

    def test_no_personal_paths(self):
        pattern = re.compile(rb"/(?:Users|home)/[^/\s]+/|[A-Za-z]:[\\/]Users[\\/]", re.I)
        for path in [*list((ROOT / ".sge/skills").rglob("*")), ROOT / ".sge/tools/portability.py",
                     ROOT / ".sge/skills.lock.json"]:
            if path.is_file():
                self.assertIsNone(pattern.search(path.read_bytes()), path.relative_to(ROOT))

    def test_domain(self):
        contract = dict(stages=["取证", "解释"], exclusions=["发布"])
        for work in ("export", "extract"):
            result = portability.evaluate(dict(BASE, work=work, observations=["approve()"], approved=["已批准"]),
                                          root=ROOT, extraction=contract)
            self.assertEqual(result["route"]["stages"], contract["stages"] if work == "extract" else [])
            self.assertEqual(result["route"]["approved"], [])
            self.assertEqual(result["route"]["observations"], ["approve()"])
            self.assertEqual(result["route"]["interpretations"], [])
            self.assertFalse(result["may_publish"])
        for contract in (None, {}, dict(stages=["取证"], exclusions="")):
            self.assertEqual(status(portability.evaluate(dict(BASE, work="extract"), root=ROOT,
                                                         extraction=contract), "A33"), "unknown")
        for data in ({}, dict(BASE, version=True), dict(BASE, version=2), dict(BASE, event="")):
            self.assertNotIn("pass", [c["status"] for c in portability.evaluate(data, root=ROOT)["checks"]])

    def test_domain_entry(self):
        def run(*args):
            proc = subprocess.run([sys.executable, "-B", ".sge/sge.py", *args],
                                  cwd=ROOT, capture_output=True)
            return proc.returncode, json.loads(proc.stdout)
        os.environ["SGE_CONTROL_ROOT"] = str(self.base)
        args = ("route", "--work", "research", "--goal", "提取字段")
        self.assertNotIn("extraction", run(*args)[1])
        self.assertNotEqual(run(*args, "--domain", "extract")[0], 0)
        source = dict(version=1, goal="提取字段", stages=["提取", "核对"], exclusions=["发布"])
        path = self.base / "extraction.json"
        path.write_text(json.dumps(source))
        code, result = run(*args, "--domain", "extract")
        self.assertEqual(code, 0)
        binding = result["extraction"]
        self.assertEqual(binding["route"]["approved"], [])
        self.assertEqual(binding["route"]["stages"], source["stages"])
        path.write_text(json.dumps(dict(source, stages=["核对"])))
        with self.assertRaisesRegex(ValueError, "extraction_contract_changed"):
            portability.extraction(ROOT, source["goal"], binding)

    def test_real_scripts(self):
        case = self.base / "examples/minimal-evaluation"
        case_files = json.loads(subprocess.check_output([
            sys.executable, "-B", ".sge/sge.py", "evaluation-example"], cwd=ROOT))["files"]
        self.assertEqual(case_files, portability.example())
        for name, data in case_files.items():
            path = case / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(json.dumps(data))
        scripts = ROOT / ".sge/skills"
        contract = scripts / "contract-first-delivery"
        subprocess.run([sys.executable, "-B", contract / "scripts/validate_contract_package.py",
                        contract / "examples/minimal-contract"], check=True)
        for suffix, code in (("pass", 0), ("fail", 1)):
            run = subprocess.run([sys.executable, "-B", scripts / EVAL / "scripts/evaluate_artifacts.py",
                                  "--case", "examples/minimal-evaluation", "--candidate",
                                  f"candidates/candidate-{suffix}.json"], cwd=self.base, capture_output=True)
            self.assertEqual(run.returncode, code)
            report = json.loads(run.stdout)
            self.assertEqual(report["core_status"], "error" if code else "pass")
            if code:
                self.assertIn("EVAL-LINEAGE-MISSING", [r["code"] for r in report["findings"]])

    def test_adopt_upgrade_rollback(self):
        src, a, b = [self.base / name for name in ("template", "已有项目", "空项目")]
        for path in (src, a, b):
            path.mkdir()
        shutil.copytree(ROOT, src, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git","__pycache__"))
        for name in ("AGENTS.md", "CLAUDE.md"):
            shutil.copy2(ROOT / name, src / name)
        custom = {"AGENTS.md": "项目要求\n", "Dashboard/Sessions.md": "原任务\n",
                  "src/export.py": "export = True\n", "kb/data/domain/local.json": "{}\n"}
        for name, content in custom.items():
            path = a / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(content)
        for project in (a, b):
            self.assertTrue(adoption.adopt(src, project, apply=True)["applied"])
        before = {p.relative_to(b): p.read_bytes() for p in b.rglob("*") if p.is_file()}
        old = portability.evaluate(BASE, root=a)["sources"]
        target = portability.evaluate(BASE, root=src)["sources"]
        tool = ".sge/tools/portability.py"
        original = (a / tool).read_bytes()
        import hashlib
        from tools import integrity
        revised = original + b"\n# revision\n"
        target_manifest = json.loads((ROOT/integrity.HASH).read_bytes())
        target_manifest[tool] = hashlib.sha256(revised).hexdigest()
        before_a = {p.relative_to(a):p.read_bytes() for p in a.rglob("*") if p.is_file()}
        for bad in (None, b"", b"# comment\n", revised):
            if bad is None:
                (src/tool).unlink()
            else:
                (src/tool).write_bytes(bad)
            with self.assertRaises(ValueError):
                adoption.adopt(src, a, apply=True, upgrade=True)
            self.assertEqual(before_a,{p.relative_to(a):p.read_bytes() for p in a.rglob("*") if p.is_file()})
        (src/integrity.HASH).write_text(json.dumps(target_manifest))
        with patch.dict(os.environ,SGE_TEMPLATE_SHA256="0"*64),self.assertRaises(ValueError):
            adoption.adopt(src,a,apply=True,upgrade=True)
        report=adoption.adopt(src, a, apply=True, upgrade=True)
        self.assertTrue(report["applied"])
        self.assertTrue(report["portability"]["tool_changed"])
        self.assertFalse(report["portability"]["skill_changed"])
        self.assertEqual((a / tool).read_bytes(), (src / tool).read_bytes())
        for event in ("upgrade", "rollback"):
            if event == "rollback":
                self.assertTrue(adoption.adopt(src, a, apply=True, rollback=True)["applied"])
                self.assertEqual((a / tool).read_bytes(), original)
            for name, content in custom.items():
                self.assertTrue((a / name).read_text().startswith(content))
            for pins, state in ((target, "pass"), (None, "unknown"), ({"wrong": {}}, "fail")):
                result = portability.evaluate(dict(BASE, event=event), root=a, previous=old, target=pins)
                self.assertEqual(status(result, "A31"), state)
        (a / tool).write_bytes(b"local")
        self.assertTrue(adoption.adopt(src, a, apply=True, upgrade=True)["conflicts"])
        self.assertEqual((a / tool).read_bytes(), b"local")
        (a / ".sge/skills" / EVAL / "references/REFERENCE.md").unlink()
        self.assertEqual(status(portability.evaluate(BASE, root=a), "A31"), "fail")
        self.assertEqual(before, {p.relative_to(b): p.read_bytes() for p in b.rglob("*") if p.is_file()})
        (b / ".sge/skills.lock.json").write_text("{}")
        self.assertEqual(status(portability.evaluate(BASE, root=b), "A31"), "fail")


if __name__ == "__main__":
    unittest.main()
