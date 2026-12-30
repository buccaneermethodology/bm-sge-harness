"""Look at actual files, including unstaged, indexed, deleted and untracked paths."""

import hashlib
import os
import re
from pathlib import Path
from .common import call, require, digest

SESSION = "Dashboard/Sessions.md"
BATCH = "Dashboard/Artifacts/"
CONTROL = (
    ".sge/",
    ".github/workflows/",
    "kb/data/strategy/",
    "AGENTS.md",
    "AGENTS.override.md",
    "BM-SGE.project.md",
    "CLAUDE.md",
    "Dashboard/dashboard_governance_contract.json",
    "Dashboard/Rules.md",
)


def git(root, *args):
    return call(["git", "--no-optional-locks", "-C", str(root), *args], root)


def head(root):
    require((root / ".git").exists(), "git_root_required: initialize Git at the product root")
    from subprocess import run

    result = run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], cwd=root, capture_output=True)
    require(result.returncode in (0, 1), "invalid_git_head")
    return result.stdout.decode().strip() or None


def revision(root, ref):
    require(ref and not ref.startswith("-"), "invalid_base")
    return git(root, "rev-parse", "--verify", ref + "^{commit}").decode().strip()


def names(data):
    return {os.fsdecode(item) for item in data.split(b"\0") if item}


def identity(root, path):
    rel = Path(path)
    require(
        rel.parts and not rel.is_absolute() and ".." not in rel.parts and ".git" not in rel.parts,
        "invalid_candidate_path",
    )
    p = root / rel
    require(p.parent.resolve().is_relative_to(root), "unsafe_candidate_path")
    if p.is_symlink():
        return "link:" + digest(os.fsencode(os.readlink(p)))
    if not p.exists():
        return None
    require(p.is_file(), f"unsupported_file_or_submodule: {path}")
    h = hashlib.sha256()
    with p.open("rb") as f:
        for blob in iter(lambda: f.read(1024 * 1024), b""):
            h.update(blob)
    return ("x:" if p.stat().st_mode & 0o111 else "f:") + h.hexdigest()


def paths(root, base):
    changed = names(git(root, "ls-files", "--others", "--exclude-standard", "-z"))
    if base:
        changed |= names(
            git(
                root,
                "diff",
                "--no-ext-diff",
                "--no-renames",
                "--name-only",
                "-z",
                revision(root, base),
                "--",
            )
        )
    else:
        changed |= names(git(root, "ls-files", "--cached", "-z"))
    return changed


def tracked(root, base):
    return {
        p: identity(root, p)
        for p in sorted(paths(root, base))
        if p != SESSION and (not p.startswith(BATCH) or protected(p))
    }


def baseline(root):
    base = head(root)
    return {
        "head": base,
        "existing": tracked(root, base),
        "index": digest(git(root, "ls-files", "--stage", "-z")),
    }


def delta(root, start):
    base = start["head"]
    if base:
        git(root, "merge-base", "--is-ancestor", revision(root, base), "HEAD")
    before = start["existing"]
    current = tracked(root, base)
    result = {}
    for p in sorted(before.keys() | current.keys()):
        actual = current.get(p) if p in current else identity(root, p)
        if p not in before or actual != before[p]:
            result[p] = actual
    return result


def light(path):
    return not protected(path) and bool(
        re.fullmatch(r"(?:README(?:\.[\w-]+)?|docs/[\w./-]+)\.md", path, re.I)
    )


def protected(path):
    return path.startswith(CONTROL) or Path(path).name.casefold() in {"agents.md", "agents.override.md", "claude.md", "bm-sge.project.md"}


def check_index(root):
    staged = names(git(root, "diff", "--cached", "--name-only", "--no-renames", "-z", "--"))
    unstaged = names(git(root, "diff", "--name-only", "--no-renames", "-z", "--"))
    deleted = names(
        git(root, "diff", "--cached", "--diff-filter=D", "--name-only", "--no-renames", "-z", "--")
    )
    require(
        not staged & unstaged and not any(os.path.lexists(root / p) for p in deleted),
        "index_worktree_mismatch",
    )
    require(not git(root, "ls-files", "--unmerged", "-z"), "unmerged_index")


def light_edit(root, path, ref):
    """Reserve the no-record path for small edits to existing Markdown, never new reports."""
    if not light(path) or (root / path).is_symlink() or not (root / path).is_file():
        return False
    if not git(root, "ls-tree", "-z", ref, "--", ":(literal)" + path):
        return False
    patch = git(
        root,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--unified=0",
        ref,
        "--",
        ":(literal)" + path,
    )
    lines = [
        s
        for s in patch.splitlines()
        if s.startswith((b"+", b"-")) and not s.startswith((b"+++", b"---"))
    ]
    return bool(lines) and len(lines) <= 8 and sum(map(len, lines)) <= 1024 and b"```" not in patch


def task_delta(root, record, *, ownership=None):
    """始终从原基线开始。旧 upgrade_head 也不能单凭目录名取得豁免。"""
    original = delta(root, record["baseline"])
    if record.get("upgrade_head"):
        require("legacy_start" in record, "unexpected_upgrade_boundary")
        for left, right in ((record["baseline"]["head"], record["upgrade_head"]),
                            (record["upgrade_head"], "HEAD")):
            git(root, "merge-base", "--is-ancestor", left, right)
    if not original or not record.get("id") or not (root/SESSION).is_file():
        return original
    from .history import attributed
    others = attributed(root, record, original)
    if ownership is not None:
        ownership.update(others)
    return {p:v for p,v in original.items() if p not in others}
