"""源码纳入前只读检查。区分上游清单、真实索引、提交和远端回执。"""
import os
import re
import subprocess
from pathlib import Path

from . import changes
from .common import digest, encoded, load, require, safe


def tree(root, ref):
    result = {}
    for line in changes.git(root, "ls-tree", "-rz", ref).split(b"\0"):
        if line:
            meta, name = line.split(b"\t", 1)
            mode, _, oid = meta.decode().split()
            result[name.decode()] = [mode, oid]
    return result


def official(root):
    require(not any(os.getenv(k) for k in ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE",
                                            "GIT_COMMON_DIR")), "alternate_git_environment")
    require(changes.git(root, "rev-parse", "--show-toplevel").decode().strip() == str(root),
            "wrong_repository_root")


def contents(root, level, revision=None):
    if level == "commit":
        return tree(root, revision)
    result = {}
    for line in changes.git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if line:
            meta, name = line.split(b"\t", 1)
            mode, oid, stage = meta.decode().split()
            require(stage == "0", "unmerged_index")
            result[name.decode()] = [mode, oid]
    return result


def prefix(root, into):
    require(isinstance(into, str) and Path(into).as_posix() == into
            and ".git" not in Path(into).parts and "\\" not in into, "invalid_destination")
    safe(root, into)
    return into + "/"


def compare(root, upstream, ref, into, config):
    from .lifecycle import subject

    official(root)
    official(upstream)
    require(upstream != root, "use_separate_upstream")
    folder = prefix(root, into)
    source = changes.revision(upstream, ref)
    expected = {folder + p: info for p, info in tree(upstream, source).items()}
    require(expected, "empty_source_tree")
    names = b"".join(p.encode() + b"\0" for p in expected)
    out = subprocess.run(["git", "--no-optional-locks", "check-ignore", "-z", "--no-index",
                          "--stdin"], cwd=root, input=names, capture_output=True, timeout=120)
    require(out.returncode in (0, 1), "ignore_check_failed")
    high = [p for p in expected if changes.protected(p) or subject(p, config["high_risk_paths"])]
    links = [p for p, info in expected.items() if info[0] == "160000"]
    head = changes.head(root)
    report = dict(version=1, upstream=source, into=into, count=len(expected),
                  tree_sha256=digest(encoded(expected)), target_head=head,
                  protected=high, ignored=sorted(changes.names(out.stdout)), submodules=links,
                  may_publish=False)
    for key in ("index", "commit"):
        actual = contents(root, key, head) if key == "index" or head else {}
        report[key] = dict(missing=sorted(expected.keys() - actual.keys()),
                           different=sorted(p for p in expected.keys() & actual.keys()
                                            if expected[p] != actual[p]),
                           extra=sorted(p for p in actual if p.startswith(folder) and p not in expected))
    return report


def verify(root, path, level, baseline, historical=False):
    """登记时在真实目标仓重读；回放历史时只检查原件，不要求 HEAD 永久不变。"""
    report = load(path)
    require(report["version"] == 1 and not report["submodules"] and report["count"] > 0
            and re.fullmatch("[0-9a-f]{40,64}", report["upstream"]), "import_inventory_required")
    require(all(report[level][k] == [] for k in ("missing", "different", "extra")),
            "incomplete_import: " + level)
    if root is not None:
        official(root)
        head = changes.head(root)
        if historical:
            head = changes.revision(root, report["target_head"])
            changes.git(root, "merge-base", "--is-ancestor", head, "HEAD")
        elif level == "commit":
            require(head == report["target_head"], "stale_import_inventory")
        if level == "commit":
            require(head and head != baseline, "new_commit_required")
        folder = prefix(root, report["into"])
        actual = {p: info for p, info in contents(root, level, head).items() if p.startswith(folder)}
        require(len(actual) == report["count"] and digest(encoded(actual)) == report["tree_sha256"],
                "official_tree_mismatch")


def remote(root, target, path):
    """执行者对照授权来源核查 ls-remote 留存的真实响应。验收和 CI 不主动联网。"""
    receipt = load(path)
    require(receipt["target"] == target and
            re.fullmatch(r"refs/(heads|tags)/[^\s]+", receipt["ref"])
            and re.fullmatch("[0-9a-f]{40,64}", receipt["commit"])
            and receipt["ls_remote"].strip() == receipt["commit"] + "\t" + receipt["ref"],
            "remote_receipt_mismatch")
    if root is not None:
        official(root)
        require(receipt["commit"] == changes.head(root), "remote_commit_mismatch")
