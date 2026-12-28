"""只读核对受信 Git 根目录。清单限接收双方，公开索引不传路径和原文。"""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from datetime import datetime

from .changes import identity


def _require(ok):
    if not ok:
        raise ValueError("候选或审计输入无效")


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, allow_nan=False).encode()).hexdigest()


def _path(name):
    p = Path(name)
    _require(p.parts and not p.is_absolute() and name == p.as_posix()
             and not any(s.casefold() in (".git", "..") for s in p.parts)
             and "\\" not in name and name.isprintable())
    return name


def _git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                           *args], cwd=root, env=env,
                          check=True, capture_output=True, timeout=30).stdout.decode("utf8")


def _entries(text):
    return [_path(p) for p in text.split("\0") if p]


def _fingerprint(path):
    stat = path.stat()
    return _digest([stat.st_dev, stat.st_ino])


def capture(root, base, requirements):
    return _capture(root, base, requirements, None)


def _capture(root, base, requirements, closing):
    """以 HEAD、索引和文件系统各自的身份复算，远端留给真实回执。"""
    root = Path(root).resolve(strict=True)
    _require(root == Path(_git(root, "rev-parse", "--show-toplevel").rstrip("\n")).resolve())
    _require(re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", base) and requirements)
    head = _git(root, "rev-parse", "--verify", "HEAD").strip()
    _git(root, "merge-base", "--is-ancestor", base, head)
    common = root / _git(root, "rev-parse", "--git-common-dir").strip()
    args = ("--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z")
    committed = _entries(_git(root, "diff", *args, base, head, "--"))
    staged = _entries(_git(root, "diff", "--cached", *args, head, "--"))
    untracked = _entries(_git(root, "ls-files", "--others", "--exclude-standard", "-z"))
    # 只有生命周期在核对已完成任务时才提供确定的写前、写后字节。
    # 真实索引、提交、目录和所有其他文件仍从接收方读取。
    before = {}
    for name, (previous, written) in (closing or {}).items():
        path = root / _path(name)
        _require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1
                 and not path.stat().st_mode & 0o111 and path.read_bytes() == written)
        if previous is None and name in untracked:
            untracked.remove(name)
        before[name] = previous
    index, worktree, files = {}, [], {}
    index_data = _git(root, "ls-files", "--stage", "-z")
    for row in index_data.split("\0"):
        if not row:
            continue
        data, name = row.split("\t", 1)
        mode, oid, stage = data.split()
        _require(stage == "0" and mode in ("100644", "100755"))
        path = root / _path(name)
        _require(path.resolve() == path)
        index[name] = data
        if name in before:
            data = before[name]
            if data is not None and mode == "100644":
                blob = b"blob %d\0" % len(data) + data
                if hashlib.new("sha1" if len(oid) == 40 else "sha256", blob).hexdigest() == oid:
                    continue
        elif path.exists():
            _require(path.is_file())
            digest = hashlib.new("sha1" if len(oid) == 40 else "sha256")
            digest.update(b"blob %d\0" % path.stat().st_size)
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            actual = digest.hexdigest()
            if actual == oid and bool(path.stat().st_mode & 0o111) == (mode == "100755"):
                continue
        worktree.append(name)
    selected = set(committed + staged + worktree + untracked)
    for paths in requirements.values():
        _require(isinstance(paths, list) and paths)
        selected.update(_path(n) for n in paths)
    for name in sorted(selected):
        _require((root / name).resolve() == root / name)
        if name in before:
            data = before[name]
            files[name] = None if data is None else "f:" + hashlib.sha256(data).hexdigest()
        else:
            files[name] = identity(root, name)
    _require(index_data == _git(root, "ls-files", "--stage", "-z"))
    _require(head == _git(root, "rev-parse", "--verify", "HEAD").strip())
    return dict(repo=_fingerprint(common), tree=_fingerprint(root), base=base, head=head,
                committed=sorted(committed), staged=sorted(staged), worktree=sorted(worktree),
                untracked=sorted(untracked), remote="unknown", files=files,
                index={n: index.get(n) for n in sorted(selected)})


_FIELDS = ("receiver", "builder", "reviewer", "goal", "entry", "expected", "writable",
           "requirements", "failures", "untested", "authority", "dependencies", "evidence")


def _contract(ctx):
    values = {k: ctx[k] for k in _FIELDS}
    for k in ("receiver", "builder", "reviewer", "goal", "entry", "authority",
              "dependencies", "evidence"):
        _require(isinstance(values[k], str) and values[k].strip())
    for k in ("writable", "failures", "untested"):
        _require(isinstance(values[k], list))
    _require(set(ctx["expected"]) == set(ctx["requirements"]) and
             all(isinstance(s, str) and s.strip() for s in ctx["expected"].values()))
    _require(_path(ctx["entry"]) in {n for paths in ctx["requirements"].values() for n in paths})
    for n in ctx["writable"]:
        _path(n)
    values["deleted"] = ctx.get("deleted", [])
    _require(isinstance(values["deleted"], list))
    for n in values["deleted"]:
        _require(_path(n) in ctx["writable"] and n in ctx["candidate"]["files"]
                 and ctx["candidate"]["files"][n] is None)
    return _digest(values)


def receive(root, context):
    """在接收方目录读回。交由宿主保留实际接收者身份和时间。"""
    actual = capture(root, context["candidate"]["base"], context["requirements"])
    _require(actual == context["candidate"] and actual["files"].get(_path(context["entry"])))
    _require(all(actual["files"][name] for paths in context["requirements"].values()
                 for name in paths if name not in context.get("deleted", [])))
    return {"contract": _contract(context), "snapshot": _digest(actual)}


def _changes(old, new):
    delta = set()
    for key in ("files", "index"):
        a, b = old[key], new[key]
        delta.update(n for n in set(a) | set(b) if n not in a or n not in b or a[n] != b[n])
    for key in ("committed", "staged", "worktree", "untracked"):
        delta.update(set(old[key]) ^ set(new[key]))
    return delta


def evaluate(context, *, root, closing=None):
    result = dict(version=1, may_publish=False, independent=False, checks=[], affected=[])
    def finish(status, reason):
        result["status"] = status
        result["checks"].append(dict(id="candidate", status=status, reason=reason,
            evidence=[], blocks=[] if status == "pass" else ["接收确认"],
            next="核对组合入口与远端独立回执" if status == "pass" else "从受信目录重取候选并读回"))
        return result

    try:
        if type(context["version"]) is not int or context["version"] != 1:
            return finish("unknown", "未知协议版本")
        req = context["requirements"]
        result["affected"] = sorted(req)
        old = context["candidate"]
        contract = _contract(context)
        actual = _capture(root, old["base"], req, closing)
        result["actual"] = actual
        changed = _changes(old, actual)
        local = set(actual["worktree"] + actual["staged"] + actual["untracked"])
        result["outside"] = sorted(local - set(context["writable"]))
        receipt = context.get("receipt")
        if any(old[k] != actual[k] for k in ("repo", "tree", "base", "head")):
            return finish("fail", "仓库、工作树或版本不符")
        if not receipt:
            return finish("unknown", "缺少接收回执")
        if receipt != {"contract": contract, "snapshot": _digest(old)}:
            return finish("fail", "旧回执或条件、授权、依赖、证据已变")
        if result["outside"]:
            return finish("fail", "未提交范围超出清单")
        if changed:
            if changed <= {n for paths in req.values() for n in paths}:
                result["affected"] = sorted(k for k, paths in req.items() if changed.intersection(paths))
            return finish("fail", "实际文件或索引已变")
        missing = [name for paths in req.values() for name in paths
                   if not actual["files"][name] and name not in context.get("deleted", [])]
        if missing or actual != old or not actual["files"][context["entry"]]:
            return finish("fail", "候选不完整")
        result["affected"] = []
        result["self_review"] = context["builder"] == context["reviewer"]
        return finish("pass", "仅收件一致，不证明独立验收、行为或远端")
    except (KeyError, TypeError, AttributeError, ValueError, RuntimeError, OSError,
            subprocess.SubprocessError):
        return finish("unknown", "目录、输入或版本不足以复算")


def evolution(previous, current, events, decisions):
    """按可信决定逐步还原文件摘要。历史快照由调用者另行核实。"""
    _require(isinstance(events, list) and events)
    state = dict(previous)
    owners = {}
    used = set()
    for event in events:
        old, new = event["old"], event["new"]
        task = event["task"]
        basis = event["basis"]
        _require(task and basis and basis not in used and decisions.get(basis) == event)
        used.add(basis)
        _require(old or new)
        for path in (old, new):
            if path:
                _require(owners.setdefault(_path(path), task) == task)
        if old:
            _require(state.pop(old, None) == event["before"] and event["before"])
        else:
            _require(event["before"] is None)
        if new:
            _require(new not in state and event["after"])
            if old and old != new:
                _require(event["after"] == event["before"])
            state[new] = event["after"]
        else:
            _require(event["after"] is None)
    _require(state == current)
    return {"history": "仅核摘要", "steps": len(events), "may_publish": False}


def public_log(attempts):
    """仅从受限日志导出序号、结果枚举和关联序号。"""
    _require(isinstance(attempts, list) and attempts)
    out = []
    last = None
    for n, row in enumerate(attempts, 1):
        when = datetime.fromisoformat(row["time"].replace("Z", "+00:00"))
        _require(when.tzinfo and (last is None or when >= last))
        last = when
        _require(type(row["id"]) is int and row["id"] == n)
        _require(all(isinstance(row[k], str) and row[k].strip()
                     for k in ("version", "input", "access", "entry")))
        status = row["result"]
        _require(status in ("失败", "通过", "修复", "复验通过", "复验失败"))
        ref = row.get("previous")
        if status in ("修复", "复验通过", "复验失败"):
            _require(type(ref) is int and 0 < ref < n)
            prior = attempts[ref-1]
            _require(all(row[k] == prior[k] for k in ("input", "entry")))
            _require(prior["result"] in ("失败", "复验失败") if status == "修复"
                     else prior["result"] == "修复" and prior["version"] == row["version"])
        else:
            _require(ref is None)
        out.append({"id": n, "result": status, "previous": ref})
    return out


def scope_report(snapshot, rows_before, rows_after, owners, cancellations, remote_head=None):
    """由宿主传入同范围已解析的登记行、路径归属与已核决定，逐层报告。"""
    changed = {k for k in set(rows_before) | set(rows_after)
               if rows_before.get(k) != rows_after.get(k)}
    findings = []
    for task in sorted(changed):
        row = rows_after.get(task, {})
        status = row.get("status")
        if status == "cancelled":
            if not cancellations.get(task) or cancellations[task] != row.get("decision"):
                findings.append([task, "取消缺决定"])
        elif status == "paused":
            findings.append([task, "保留暂停"])
        elif status not in ("todo", "doing", "done"):
            findings.append([task, "登记行缺失或未知"])
    scopes = {}
    for layer in ("worktree", "staged", "committed"):
        paths = set(snapshot[layer])
        if layer == "worktree":
            paths.update(snapshot["untracked"])
        hits = []
        for path in sorted(paths):
            if path == "Dashboard/Sessions.md":
                hits.append(dict(path=path, tasks=sorted(changed), reason="核对共享登记行"))
                continue
            tasks = owners.get(path, [])
            reason = "唯一归属"
            if len(tasks) != 1:
                reason = "归属不清"
            elif rows_after.get(tasks[0], {}).get("status") != "done":
                reason = "关联改动尚未核结"
            hits.append(dict(path=path, tasks=tasks, reason=reason))
        scopes[layer] = hits
    scopes["remote"] = ("unknown" if not remote_head else
                        "pass" if remote_head == snapshot["head"] else "fail")
    return dict(base=snapshot["base"], head=snapshot["head"], scopes=scopes,
                findings=findings, may_publish=False)


def join(parts, observed):
    """核对写域、接口及组合回执。实际组合测试由宿主执行。"""
    if len(parts) < 2:
        return "not_applicable"
    writes, outputs = set(), {}
    for part in parts:
        for name in part["writable"]:
            path = Path(_path(name))
            if any(p == path or p in path.parents or path in p.parents for p in writes):
                return "fail"
            writes.add(path)
        for name, spec in part["outputs"].items():
            if name in outputs or not spec:
                return "fail"
            outputs[name] = spec
    for part in parts:
        if any(not spec or outputs.get(k) != spec for k, spec in part["inputs"].items()):
            return "fail"
    if not observed or observed.get("parts") != _digest(parts) or not observed.get("entry"):
        return "unknown"
    return "pass" if observed.get("passed") is True else "fail"
