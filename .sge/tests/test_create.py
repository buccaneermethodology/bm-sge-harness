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
assert sys.argv[1:] == ['doctor', '--offline'] or sys.argv[1:3] == ['route', '--work']
skills = {p.name: str(p.resolve()) for p in Path('.sge/skills').iterdir()}
used = set(skills) - {"pdi", "llm-artifact-evaluator", "review-heuristics"}
if sys.argv[3:] in (["pdi"], ["evaluation"]):
    used = {"sge-governed-checkpoints", "dashboard-governance"}
if sys.argv[-1] in ("pdi", "evaluation"):
    used.add("pdi" if sys.argv[-1] == "pdi" else "llm-artifact-evaluator")
if sys.argv[1:] == ["route", "--work", "repair", "--review-target", "behavior"]:
    used.add("review-heuristics")
print(json.dumps(dict(ready=True, register=True, skills=skills,
                      effective_rules=dict(revision=None, authority=False, guidance={"authority": {}}),
                      entries={k: v+'/SKILL.md' for k,v in skills.items() if k in used})))
"""


GH = r"""
echo "gh $*" >> "$HOME/gh.log"
case "$1 $2" in
    "api --include")
        [ "$FAIL" = login ] && exit 1
        echo 'HTTP/2 200 OK'
        [ "$FAIL" = unknown ] || echo "X-Oauth-Scopes: ${SCOPES-repo, workflow}"
        echo
        if [ "$FAIL" = switch ] && [ -d .git ]; then
            echo '{"login":"Other"}'
        else
            echo '{"login":"Test"}'
        fi ;;
    "config get") echo "${PROTOCOL-https}" ;;
    "repo create")
        [ "$FAIL" != create ] || { echo 'repository already exists' >&2; exit 1; }
        echo "https://github.com/$3" ;;
    "repo view")
        vis=PUBLIC; empty=true; id=R_test; name=$3
        [ "$PRIVATE" = yes ] && vis=PRIVATE
        [ "$FAIL" = visibility ] && vis=PUBLIC
        [ "$FAIL" = owner ] && name="Other/demo"
        [ "$FAIL" = nonempty ] && empty=false
        if [ -f "$HOME/pushed" ]; then
            empty=false
            [ "$FAIL" = replaced ] && id=R_other
            [ "$FAIL" = read ] && exit 1
        fi
        echo "{\"nameWithOwner\":\"$name\",\"id\":\"$id\",\"isEmpty\":$empty,\"visibility\":\"$vis\",\"viewerPermission\":\"ADMIN\"}" ;;
    *) exit 73 ;;
esac
"""

SSH = r"""
echo "ssh $*" >> "$HOME/gh.log"
[ "$FAIL" = host ] && exit 255
echo "Hi ${SSH_USER-Test}! You've successfully authenticated, but GitHub does not provide shell access." >&2
exit 1
"""

GIT = r"""
case " $* " in
    *" push "*)
        echo "git $*" >> "$HOME/gh.log"
        if [ -n "$ERROR" ]; then echo "$ERROR" >&2; exit 1; fi
        : > "$HOME/pushed" ;;
    *" ls-remote "*)
        echo "git $*" >> "$HOME/gh.log"
        [ -f "$HOME/pushed" ] || exit 0
        sha=$("$REAL_GIT" rev-parse HEAD)
        case "$FAIL" in
            missing) exit 2 ;;
            wrong) sha=1111111111111111111111111111111111111111 ;;
            prefix) sha=$("$REAL_GIT" rev-parse --short HEAD) ;;
        esac
        printf '%s\trefs/heads/main\n' "$sha" ;;
    *" remote get-url "*)
        if [ "$FAIL" = origin ]; then echo "https://example.invalid/demo.git"; exit 0; fi
        exec "$REAL_GIT" "$@" ;;
    *) exec "$REAL_GIT" "$@" ;;
esac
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
            "AGENTS.md": "rules",
            "CLAUDE.md": "@AGENTS.md",
            ".sge/PROJECT.md": "customize",
            ".sge/project-rules.json": "{}",
            ".sge/tools/customization.py": "",
            ".sge/tools/ownership.py": "",
            "create.py": CREATOR.read_text(encoding="utf-8"),
            "Update.command": "#!/bin/sh\n",
            ".sge/update.py": "",
            ".sge/tools/releases.py": "",
            ".sge/tools/update_transaction.py": "",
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
            "pdi",
            "llm-artifact-evaluator",
            "review-heuristics",
        ):
            files[f".sge/skills/{skill}/SKILL.md"] = skill
        files[MANIFEST] = json.dumps([*files, MANIFEST])
        for name, data in files.items():
            path = self.src / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data, encoding="utf-8")
        (self.src / "Update.command").chmod(0o755)
        self.seal()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GH_"))}
        self.env.update(HOME=str(self.base), XDG_CONFIG_HOME=str(self.base / "config"),
                        GIT_CONFIG_NOSYSTEM="1")
        if os.name == "posix":
            # 真实本地 Git。所有会接触网络的子命令都在替身内终止。
            self.env["REAL_GIT"] = shutil.which("git")
            self.env["PATH"] = str(self.base)
            for command, script in (("gh", GH), ("ssh", SSH), ("git", GIT)):
                stub = self.base / command
                stub.write_text("#!/bin/sh\n" + script)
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
        if os.name == "posix":
            self.assertTrue((self.dst / "Update.command").stat().st_mode & 0o100)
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

    def test_never_seed_business_rules(self):
        (self.src / ".sge/sge.py").write_text(SGE.replace("revision=None", "revision='existing'"))
        self.seal()
        self.assertIn("业务项目差异", self.cli("demo").stderr)
        self.assertFalse(self.dst.exists())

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

    def test_no_creation_without_seventh_version_or_review_route(self):
        for current, snippet, replacement in (
            ("tools/latest.py", "in (stage / \".sge/skills\").iterdir()",
             "in (stage / \".sge/skills\").iterdir() if p.name != 'review-heuristics'"),
            ("sge.py", 'used.add("review-heuristics")', "pass"),
        ):
            with self.subTest(current=current):
                path = self.src / ".sge" / current
                original = path.read_text(encoding="utf-8")
                self.assertIn(snippet, original)
                path.write_text(original.replace(snippet, replacement), encoding="utf-8")
                self.seal()
                self.cli("demo")
                self.assertFalse(self.dst.exists() or self.log.exists())
                path.write_text(original, encoding="utf-8")

    def calls(self, prefix):
        return [s for s in self.log.read_text().splitlines() if s.startswith(prefix)]

    @unittest.skipUnless(os.name == "posix", "POSIX command stubs")
    def test_preflight_stops_before_creation(self):
        for i, (args, env) in enumerate([
            ([], {"SCOPES": "repo"}),
            ([], {"SCOPES": ""}),
            ([], {"FAIL": "unknown"}),
            ([], {"FAIL": "login"}),
            ([], {"SCOPES": "repo, workflow unknown"}),
            (["--ssh"], {"SCOPES": "gist"}),
            (["--ssh"], {"SSH_USER": "Other"}),
            (["--ssh"], {"FAIL": "host"}),
        ]):
            name = f"demo{i}"
            result = self.cli(name, "--public", *args, **env)
            self.assertFalse((self.base / name).exists())
            self.assertNotIn("正在查询七项", result.stdout)
            if i == 0:
                self.assertIn("workflow", result.stderr)
        self.cli("demo", "--private", SCOPES="public_repo, workflow")
        self.cli("demo", "--ssh")
        self.assertFalse(self.dst.exists())
        self.assertFalse(self.calls("gh repo") or self.calls("git "))
        self.cli(answer="demo\n3\n1\n", SCOPES="repo", ok=True)
        self.assertFalse(self.git(self.dst, "remote"))
        self.assertFalse(self.calls("gh repo"))

    @unittest.skipUnless(os.name == "posix", "POSIX command stubs")
    def test_verified_remote_protocols(self):
        for name, args, env, protocol in [
            ("public", ["public", "--public"], {"SCOPES": "public_repo, workflow"}, "https://"),
            ("hidden", ["hidden", "--private"], {"PRIVATE": "yes"}, "https://"),
            ("typed", ["typed", "--public", "--ssh"], {"SCOPES": "repo"}, "git@"),
            ("configured", ["configured", "--public"], {"PROTOCOL": "ssh"}, "git@"),
            ("choice", [], {"answer": "choice\n3\n2\n", "SCOPES": "repo"}, "git@"),
        ]:
            (self.base / "pushed").unlink(missing_ok=True)
            result = self.cli(*args, ok=True, **env)
            root = self.base / name
            self.assertIn(self.git(root, "rev-parse", "HEAD"), result.stdout)
            self.assertIn(f"https://github.com/Test/{name}", result.stdout)
            self.assertTrue(self.git(root, "remote", "get-url", "origin").startswith(protocol))
        self.assertEqual(len(self.calls("gh repo create")), 5)
        self.assertEqual(len(self.calls("git push")), 5)

    @unittest.skipUnless(os.name == "posix", "POSIX command stubs")
    def test_stop_before_unsafe_push(self):
        for failure in ("create", "owner", "visibility", "nonempty", "origin", "switch"):
            result = self.cli(failure, "--private", PRIVATE="yes", FAIL=failure)
            self.assertEqual(self.git(self.base / failure, "rev-list", "--count", "HEAD"), "1")
            if failure == "create":
                self.assertFalse(self.git(self.base / failure, "remote"))
                self.assertNotIn("git push", result.stderr)
                self.assertNotIn("gh auth refresh", result.stderr)
                self.assertIn("repository already exists", result.stderr)
        self.assertEqual(len(self.calls("gh repo create")), 5)
        self.assertFalse(self.calls("git push"))

    @unittest.skipUnless(os.name == "posix", "POSIX command stubs")
    def test_unverified_main_is_not_success(self):
        for failure in ("missing", "wrong", "prefix", "read", "replaced"):
            (self.base / "pushed").unlink(missing_ok=True)
            result = self.cli(failure, "--public", FAIL=failure)
            self.assertNotIn("远端已确认", result.stdout)
            self.assertIn("未确认", result.stderr)
            self.assertIn(str(self.base / failure), result.stderr)
        self.assertEqual(len(self.calls("git push")), 5)
        self.assertEqual(len(self.calls("gh repo create")), 5)

    @unittest.skipUnless(os.name == "posix", "POSIX gh stub")
    def test_workflow_rejection_keeps_project_and_explains_recovery(self):
        rejection = (
            " ! [remote rejected] HEAD -> main (refusing to allow an OAuth App to "
            "create or update workflow `.github/workflows/sge-check.yml` without "
            "`workflow` scope)"
        )
        result = self.cli(answer="demo\n3\n", FAIL="1", ERROR=rejection)
        self.assertIn(rejection, result.stderr)
        self.assertIn("gh auth refresh -h github.com -s workflow", result.stderr)
        self.assertIn("git remote get-url origin", result.stderr)
        self.assertIn("git push -u origin main", result.stderr)
        self.assertIn(str(self.dst), result.stderr)
        self.assertEqual(self.git(self.dst, "rev-list", "--count", "HEAD"), "1")
        self.assertEqual(len(self.calls("gh repo create")), 1)
        self.assertEqual(len(self.calls("git push")), 1)
