"""真实 Harness CLI、项目锁与上游核验器，不调用外部服务。"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
RH = "review-heuristics"


class ReviewCards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for name in (".sge", "Dashboard", "kb"):
            shutil.copytree(ROOT / name, self.root / name)
        subprocess.run(["git", "init", "-q", "--template="], cwd=self.root, check=True)
        self.package = self.root / ".sge/skills" / RH
        self.batch = self.root / "Dashboard/Artifacts/Goal-S-001"

    def cli(self, *args, fail=False, external=False):
        tool = [ROOT / ".sge/sge.py", "--project", self.root] if external else [".sge/sge.py"]
        result = subprocess.run([sys.executable, "-I", "-B", *tool, *args],
                                cwd=self.root, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, int(fail), (args, result.stdout, result.stderr))
        return json.loads(result.stdout)

    def start(self, *args, fail=False):
        return self.cli("start", "--work", "repair", "--builder", "developer",
                        "--goal", "保存后重开仍保留用户操作结果", "--accept", "对照保存前后",
                        *args, fail=fail)

    def test_route_signals_and_exclusions(self):
        for work in ("consult", "copy"):
            r = self.cli("route", "--work", work, "--goal", "解释用户操作")
            self.assertNotIn(RH, r["skills"])
        self.cli("route", "--work", "consult", "--heuristics", "required", fail=True)
        self.cli("route", "--work", "repair", "--review-target", "result",
                 "--global-skill", RH, fail=True)
        for goal, target in (("用户操作", "behavior"), ("状态变化", "state"), ("结果有效性", "result")):
            r = self.cli("route", "--work", "implementation", "--goal", goal)
            self.assertEqual(r["review_heuristics"]["targets"], [target])
            self.assertEqual(r["skills"].count(RH), 1)

    def test_receive_resume_and_recheck_each_role(self):
        result = self.start("--heuristics", "required", "--review-target", "result")
        cards = result["review_cards"]
        self.assertEqual(set(cards), {"semantic", "design", "validation"})
        self.assertEqual(self.cli("resume", "--id", "S-001")["review_cards"], cards)
        for role, sha in cards.items():
            args = ("review-card", "--id", "S-001", "--role", role, "--expected-sha256")
            card = self.cli(*args, sha)
            self.assertEqual(card["role"], role)
            package = card["review_heuristics"]["selection"]
            self.assertEqual(package["source"], "project")
            self.assertEqual(package["contract_version"], "v1")
            self.assertEqual((self.root / package["entry"]), self.package / "SKILL.md")
            self.assertEqual(package["tree_sha256"], result["route"]["skill_sources"][RH]["tree_sha256"])
            raw = (self.batch / "review-cards" / (role + ".json")).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
            self.assertNotIn(str(self.root), raw.decode())
            self.cli(*args, "0" * 64, fail=True)
            self.assertEqual(self.cli(*args, sha), card)
        self.cli("review-card", "--id", "S-001", "--role", "design",
                 "--expected-sha256", cards["semantic"], fail=True)
        (self.batch / "review-cards/semantic.json").write_text("{}")
        self.cli("resume", "--id", "S-001", fail=True)

    def test_drift_removal_and_lock(self):
        result = self.start()
        entry = self.package / "SKILL.md"
        raw = entry.read_bytes()
        entry.write_bytes(raw + b"\n")
        self.cli("resume", "--id", "S-001", fail=True)
        entry.write_bytes(raw)
        saved = self.root / "saved"
        self.package.rename(saved)
        self.cli("resume", "--id", "S-001", fail=True)
        self.cli("review-card", "--id", "S-001", "--role", "design",
                 "--expected-sha256", result["review_cards"]["design"], fail=True)
        saved.rename(self.package)
        self.cli("resume", "--id", "S-001")
        lock = self.root / ".sge/skills.lock.json"
        data = json.loads(lock.read_bytes())
        data["skills"][RH]["tag"] = "v999.0.0"
        lock.write_text(json.dumps(data))
        self.cli("resume", "--id", "S-001", fail=True)

    def test_external_receiver_checks_target_not_just_trusted_tool(self):
        digest = self.start("--heuristics", "required")["review_cards"]["semantic"]
        fetch = ("review-card", "--id", "S-001", "--role", "semantic", "--expected-sha256", digest)
        self.cli(*fetch, external=True)
        self.package.rename(self.root / "absent")
        for args in (fetch, ("resume", "--id", "S-001"), ("route", "--work", "repair",
                                                           "--review-target", "state")):
            self.cli(*args, external=True, fail=True)
        (self.root / "absent").rename(self.package)
        (self.root / ".sge/skills.lock.json").write_text("{}")
        self.cli(*fetch, external=True, fail=True)

    def test_signed_recovery_rejects_stripped_cards(self):
        self.start("--heuristics", "required")
        path = self.batch / "start.json"
        doc = json.loads(path.read_bytes())
        del doc["review_cards"], doc["route"]["review_heuristics"], doc["route"]["skill_sources"][RH]
        doc["route"]["skills"].remove(RH)
        path.write_text(json.dumps(doc))
        (self.batch / "start.json.sig").write_text("invalid")
        shutil.rmtree(self.batch / "review-cards")
        self.cli("resume", "--id", "S-001", fail=True)

    def test_optional_absence_is_not_drift(self):
        self.package.rename(self.root / "absent")
        self.cli("doctor", "--offline", fail=True)
        self.start("--heuristics", "required", fail=True)
        self.assertFalse(self.batch.exists())
        res = self.start()
        self.assertEqual(res["route"]["optional_unavailable"], [RH])
        (self.root / "absent").rename(self.package)
        old = self.cli("resume", "--id", "S-001")
        self.assertEqual(old["route"]["review_heuristics"]["state"], "optional_unavailable")
        self.assertNotIn(RH, old["entries"])
        (self.package / "identity.json").unlink()
        self.cli("route", "--work", "repair", "--review-target", "behavior", fail=True)
