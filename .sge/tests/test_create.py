"""用精简的解压目录、真实本地 Git 和替身验证创建器，绝不调用远端。"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

CREATOR = Path(__file__).resolve().parents[2] / "create.py"
MANIFEST = ".sge/template-files.json"
REFRESH = """
import hashlib, json
from pathlib import Path
def refresh(stage):
    assert stage == Path.cwd() and not (stage / '.git').exists()
    (stage / '.sge/skills.lock.json').write_text('new')
    manifest = stage / '.sge/template-files.json'
    new = '.sge/skills/dashboard-governance/new.md'
    (stage / new).write_text('new')
    manifest.write_text(json.dumps(json.loads(manifest.read_text()) + [new]))
    hashes = '.sge/template-sha256.json'
    (stage / hashes).write_text(json.dumps({
        n: hashlib.sha256((stage / n).read_bytes()).hexdigest()
        for n in json.loads(manifest.read_bytes()) if n != hashes
    }))
    return {p.name: "v1" for p in (stage / ".sge/skills").iterdir()}
"""
SGE = """
import json, sys
from pathlib import Path
assert Path('.sge/skills.lock.json').read_text() == 'new'
assert sys.argv[1:] in (['doctor', '--offline'], ['route', '--work', 'repair'])
skills = {p.name: str(p.resolve()) for p in Path('.sge/skills').iterdir()}
print(json.dumps(dict(ready=True, register=True, skills=skills,
                      entries={k: v+'/SKILL.md' for k,v in skills.items()})))
"""


class CreatorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="测试 parent ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.src = self.base / "模板 ZIP"
        self.dst = self.base / "demo"
        self.log = self.base / "gh.log"
        files = {
            "create.py": CREATOR.read_text(encoding="utf-8"),
            ".sge/tools/__init__.py": "",
            ".sge/tools/latest.py": REFRESH,
            ".sge/sge.py": SGE,
            ".sge/skills.lock.json": "old",
            ".gitignore": "*.md\n",
            "THIRD_PARTY_NOTICES.md": "notice",
            "Dashboard/Sessions.md": "# 任务登记\n",
        }
        for skill in (
            "dashboard-governance",
            "contract-first-delivery",
            "doc-system-kb-builder",
            "sge-governed-checkpoints",
        ):
            files[f".sge/skills/{skill}/SKILL.md"] = skill
        files[MANIFEST] = json.dumps([*files, MANIFEST])
        for name, data in files.items():
            path = self.src / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data, encoding="utf-8")
        self.seal()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GH_"))}
        self.env.update(HOME=str(self.base), GIT_CONFIG_NOSYSTEM="1")
        if os.name == "posix":
            # 只提供测试替身和 git，即使替身意外缺失也找不到真实 gh。
            (self.base / "git").symlink_to(shutil.which("git"))
            self.env["PATH"] = str(self.base)
            stub = self.base / "gh"
            stub.write_text('#!/bin/sh\necho "$PWD|$*" >> "$HOME/gh.log"\nexit "${FAIL:-0}"\n')
            stub.chmod(0o755)

    def cli(self, *args, ok=False, answer="", **env):
        result = subprocess.run(
            [sys.executable, "create.py", *args],
            cwd=self.src,
            env={**self.env, **env},
            text=True,
            input=answer,
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result

    def git(self, root, *args):
        return subprocess.check_output(["git", *args], cwd=root, env=self.env, text=True).strip()

    def test_zip_local_isolated_commit_and_no_overwrite(self):
        hook = self.base / "pre-commit"
        hook.write_text('#!/bin/sh\necho hook > "$HOME/hook.log"\nexit 1\n')
        hook.chmod(0o755)
        config = self.base / ".gitconfig"
        config.write_text(
            '[core]\n hooksPath = "'
            + str(self.base)
            + '"\n[commit]\n gpgSign = true\n[user]\n name = Personal\n'
        )
        trap = str(self.base / "trap")
        self.cli(
            "demo",
            ok=True,
            GIT_DIR=trap,
            GIT_WORK_TREE=trap,
            GIT_INDEX_FILE=trap,
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0="core.hooksPath",
            GIT_CONFIG_VALUE_0=str(self.base),
            GIT_AUTHOR_NAME="Personal",
        )
        self.assertFalse(Path(trap).exists() or (self.base / "hook.log").exists())
        self.assertFalse(self.log.exists())
        self.assertEqual((self.src / ".sge/skills.lock.json").read_text(), "old")
        self.assertEqual(self.git(self.dst, "rev-list", "--count", "HEAD"), "1")
        self.assertEqual(self.git(self.dst, "branch", "--show-current"), "main")
        self.assertNotIn("Personal", self.git(self.dst, "log", "--format=full"))
        self.assertFalse(self.git(self.dst, "remote"))
        self.assertEqual(
            set(self.git(self.dst, "ls-files").splitlines()),
            set(json.loads((self.dst / MANIFEST).read_text())),
        )
        self.assertNotIn(str(self.base), (self.dst / ".git/config").read_text())
        (self.dst / "keep").write_text("mine")
        self.cli("demo")
        self.assertEqual((self.dst / "keep").read_text(), "mine")

    def test_clean_clone_then_dirty_tracked_file(self):
        self.git(self.src, "init", "-q", "--template=")
        self.git(self.src, "add", "-f", ".")
        self.git(
            self.src,
            "-c",
            "user.name=T",
            "-c",
            "user.email=t@example.invalid",
            "commit",
            "-qm",
            "template",
        )
        self.git(self.src, "remote", "add", "origin", "https://example.invalid/template")
        self.cli(ok=True, answer="demo\n\n")
        self.assertFalse(self.git(self.dst, "remote"))
        (self.src / "THIRD_PARTY_NOTICES.md").write_text("personal")
        self.seal()
        self.cli("other")
        self.assertFalse((self.base / "other").exists())

    def test_bad_input_and_unsafe_source(self):
        for args in [
            ("../demo",),
            ("--pub", "demo"),
            ("demo", "--private", "--public"),
            ("-x",),
            ("a/b",),
            ("a.git",),
        ]:
            self.cli(*args)
        extra = self.src / ".env"
        extra.write_text("private")
        self.cli("demo")
        extra.unlink()
        manifest = self.src / MANIFEST
        names = json.loads(manifest.read_text())
        for addition in ["../secret", ".git/config", "create.py", 42]:
            manifest.write_text(json.dumps(names + [addition]))
            self.cli("demo")
        manifest.write_text(json.dumps(names))
        if os.name == "posix":
            path = self.src / "THIRD_PARTY_NOTICES.md"
            path.unlink()
            path.symlink_to(manifest)
            self.cli("demo")
        self.assertFalse(self.dst.exists() or self.log.exists())

    def seal(self):
        manifest = self.src / MANIFEST
        hashes = ".sge/template-sha256.json"
        names = [n for n in json.loads(manifest.read_bytes()) if n != hashes]
        manifest.write_text(json.dumps(names + [hashes]))
        (self.src / hashes).write_text(
            json.dumps({n: hashlib.sha256((self.src / n).read_bytes()).hexdigest() for n in names})
        )

    def test_zip_digest_rejects_personal_edits(self):
        self.cli("clean", ok=True)
        (self.src / "THIRD_PARTY_NOTICES.md").write_text("personal")
        self.cli("demo")
        self.assertFalse(self.dst.exists())

    def test_missing_digests_never_downgrade_zip(self):
        hashes = ".sge/template-sha256.json"
        (self.src / hashes).unlink()
        self.cli("demo")
        manifest = self.src / MANIFEST
        manifest.write_text(
            json.dumps([n for n in json.loads(manifest.read_bytes()) if n != hashes])
        )
        self.cli("demo")
        self.assertFalse(self.dst.exists())

    def test_refresh_and_checks_fail_closed(self):
        refresh = self.src / ".sge/tools/latest.py"
        refresh.write_text(
            REFRESH.split("    return")[0] + "    raise ValueError('lookup failed')\n"
        )
        self.seal()
        self.cli("demo")
        refresh.write_text(
            REFRESH.replace("    return", "    (stage / '.env').touch()\n    return")
        )
        self.seal()
        self.cli("demo")
        refresh.write_text(REFRESH)
        for bad in ("ready", "register"):
            (self.src / ".sge/sge.py").write_text(SGE.replace(bad + "=True", bad + "=False"))
            self.seal()
            self.cli("demo")
        self.assertFalse(self.dst.exists() or self.log.exists())

    @unittest.skipUnless(os.name == "posix", "POSIX gh stub")
    def test_explicit_remote_and_collision_preserves_local(self):
        self.cli("demo", "--private", FAIL="1")
        self.assertEqual(self.git(self.dst, "rev-list", "--count", "HEAD"), "1")
        self.assertFalse(self.git(self.dst, "remote"))
        self.cli(ok=True, answer="second\n3\n")
        self.assertEqual(
            self.log.read_text().splitlines(),
            [
                f"{self.dst}|repo create demo --private --source=. --remote=origin --push",
                f"{self.base / 'second'}|repo create second --public --source=. --remote=origin --push",
            ],
        )
