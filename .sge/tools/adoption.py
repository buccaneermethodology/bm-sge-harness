"""把干净模板接入已有项目。只操作本地文件，不运行模板中的代码。"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tempfile
import uuid
from typing import NamedTuple

STORE = ".sge-adoption"
DOCS = {"AGENTS.md", "CLAUDE.md"}
FIXED = DOCS | {
    ".github/workflows/sge-check.yml",
    "kb/data/strategy/strategy_capability_delivery.json",
    "kb/data/strategy/strategy_human_ai_development.json",
    "kb/docs/strategy/Strategy_Capability_Delivery.md",
    "kb/docs/strategy/Strategy_Human_AI_Development.md",
}
SEEDS = {"Dashboard/dashboard_governance_contract.json", "kb/README.md", "kb/docs/README.md"}


BEGIN = b"<!-- BM-SGE:BEGIN -->"
END = b"<!-- BM-SGE:END -->"
FULL = re.compile(
    r"sge-governed-checkpoints|(?:完整(?:版|执行|启用)?|严格|全套|full|strict)[ _-]*sge"
    r"|sge[ _-]*(?:完整|严格|全套|full|strict)|sge.{0,25}protocol.{0,8}strict"
    r"|(?:^|[/\\])sge[/\\]SKILL\.md",
    re.I | re.M,
)


class File(NamedTuple):
    data: bytes
    mode: int


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _seed(name):
    return name in SEEDS or bool(re.fullmatch(r"Dashboard/[^/]+\.md", name))


def _allowed(name):
    path = PurePosixPath(name)
    return (
        bool(path.parts)
        and str(path) == name
        and ".." not in path.parts
        and "\\" not in name
        and "\0" not in name
        and (
            name in FIXED
            or _seed(name)
            or (
                path.parts[0] == ".sge"
                and len(path.parts) > 1
                and not set(path.parts) & {".git", "__pycache__", ".pytest_cache", ".DS_Store"}
                and path.suffix not in {".pyc", ".pyo"}
            )
        )
    )


def _root(path):
    path = Path(path)
    if path.is_symlink() or not path.is_dir():
        raise ValueError("需要已有的非链接目录")
    for parent in path.absolute().parents:
        # 保留系统在文件系统根部配置的临时目录别名。
        if parent.is_symlink() and not (
            parent.parent == Path(parent.anchor) and parent.lstat().st_uid == 0
        ):
            raise ValueError("根目录经过符号链接")
    return path.resolve(strict=True)


def _path(root, name):
    """不跟随任何受管路径中的链接，包括末端的悬空链接。"""
    path = root
    for component in PurePosixPath(name).parts:
        if component in {"/", ".."}:
            raise ValueError("路径越界")
        path /= component
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode):
            raise ValueError(f"拒绝符号链接 {name}")
    return path


def _read(root, name):
    path = _path(root, name)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"需要普通文件 {name}")
    return File(path.read_bytes(), stat.S_IMODE(info.st_mode))


def _inventory(root):
    if not _path(root, ".sge").is_dir():
        raise ValueError("模板缺少 .sge 目录")
    names = FIXED | SEEDS
    dashboard = _path(root, "Dashboard")
    if dashboard.exists():
        names.update(f"Dashboard/{p.name}" for p in dashboard.iterdir() if p.name.endswith(".md"))

    def walk(folder):
        for path in folder.iterdir():
            name = path.relative_to(root).as_posix()
            if not _allowed(name):
                continue
            if path.is_symlink():
                raise ValueError(f"模板含符号链接 {name}")
            if path.is_dir():
                walk(path)
            else:
                names.add(name)

    walk(root / ".sge")
    return {n: f for n in sorted(names) if (f := _read(root, n)) is not None}


def _split(data):
    """返回原始前缀、受管段、原始后缀。禁止猜测损坏段的边界。"""
    data.decode("utf-8")
    if BEGIN not in data and END not in data:
        return data, b"", b""
    if data.count(BEGIN) != 1 or data.count(END) != 1 or data.index(BEGIN) > data.index(END):
        raise ValueError("受管段标记不完整或重复")
    start, stop = data.index(BEGIN), data.index(END) + len(END)
    return data[:start], data[start:stop], data[stop:]


def _plan(source, target, previous, upgrade, conflicts, kept):
    base = previous["base"].copy()
    changes = {}
    incoming = _inventory(source)
    config = ".sge/project.json"
    for name in sorted(incoming.keys() | DOCS | base.keys() | {config}):
        new = incoming.get(name)
        old = _read(target, name)
        local = old.data if old else b""
        if name == config and old:
            try:
                settings = json.loads(local)
            except ValueError:
                settings = None
            if (
                not isinstance(settings, dict)
                or settings.get("protocol", "proportional") != "proportional"
            ):
                conflicts[name] = "已有项目协议不兼容或无法判定"
                continue
        if _seed(name):
            if not previous["id"] and old is None and new:
                changes[name] = (old, new)
            elif old:
                kept.append(name)
            continue
        if name in DOCS:
            try:
                left, block, right = _split(local)
            except ValueError:
                conflicts[name] = "原指令编码或受管段异常"
                continue
            if FULL.search((left + b"\n" + right).decode("utf-8")):
                conflicts[name] = "已有完整 SGE 约束，请先人工核对"
                continue
        if not new:
            if name in base:
                kept.append(name)
            continue
        desired = new.data
        if name in DOCS:
            _, desired, _ = _split(new.data)
            if not desired:
                raise ValueError(f"模板缺少受管段 {name}")
            local = block
        current = _hash(local) if old and (name not in DOCS or local) else None
        before, after = base.get(name), _hash(desired)
        if current != after:
            if current and before == after and name not in DOCS:
                kept.append(name)
                continue
            if current != before:
                conflicts[name] = "本地与基线不同，保留现场"
                continue
            if previous["id"] and not upgrade:
                conflicts[name] = "模板有变化，请显式升级"
                continue
            if name in DOCS:
                if not block and left:
                    left += b"\n\n"
                if not old and new.data == desired + b"\n":
                    right = b"\n"
                desired = left + desired + right
            changes[name] = (old, File(desired, old.mode if old else new.mode & 0o777))
        elif previous["id"] and before != after and not upgrade:
            conflicts[name] = "基线有变化，请显式升级"
            continue
        base[name] = after
    return base, changes


def _check_store(target):
    # Git 忽略规则对已跟踪文件无效。也拦截索引中存在、工作树中已删除的备份。
    store = _path(target, STORE)
    if store.exists():
        ignore = _read(target, STORE + "/.gitignore")
        if not ignore or ignore.data != b"*\n" or store.stat().st_mode & 0o077:
            raise ValueError("备份目录已占用、权限过宽或 Git 忽略规则已改变")
    if (target / ".git").exists():
        check = subprocess.run(
            [
                "git",
                "--no-optional-locks",
                "-c",
                "core.fsmonitor=false",
                "ls-files",
                "--cached",
                "-z",
                "--",
                STORE,
            ],
            cwd=target,
            capture_output=True,
            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        )
        if check.returncode or check.stdout:
            raise ValueError("无法确认备份目录未被 Git 跟踪")


def _history(target, revision):
    if not revision:
        return {"id": "", "base": {}}
    if not re.fullmatch("[0-9a-f]{64}", revision):
        raise ValueError("非法备份编号")
    raw = _read(target, f"{STORE}/{revision}/manifest.json")
    if not raw or _hash(raw.data) != revision:
        raise ValueError("备份清单缺失或摘要错误")
    record = json.loads(raw.data)
    if not all(_allowed(n) for n in record["base"].keys() | record["files"].keys()):
        raise ValueError("备份含管理范围外的路径")
    return dict(record, id=revision)


def _undo(target, record, conflicts):
    if not record["id"]:
        raise ValueError("没有可回滚的接入记录")
    changes = {}
    for name, meta in record["files"].items():
        old = None
        if meta["before"] is not None:
            saved = _read(target, f"{STORE}/{record['id']}/before/{name}")
            if not saved or _hash(saved.data) != meta["before"]:
                raise ValueError(f"备份缺失或摘要错误 {name}")
            old = File(saved.data, meta["mode"])
        now = _read(target, name)
        if not now:
            conflicts[name] = "接入后文件已删除"
            continue
        if old:
            # 工具不改已有文件的权限，回滚也保留接入后用户主动调整的权限。
            old = File(old.data, now.mode)
        if _hash(now.data) != meta["after"]:
            if name not in DOCS:
                conflicts[name] = "接入后文件有改动"
                continue
            try:
                left, block, right = _split(now.data)
            except ValueError:
                conflicts[name] = "受管段边界已变化"
                continue
            if not block or _hash(block) != record["base"][name]:
                conflicts[name] = "受管段有改动"
                continue
            prior = _split(old.data)[1] if old else b""
            if old and old.data and not prior and left == old.data + b"\n\n":
                left = old.data
            old = File(left + prior + right, now.mode)
        changes[name] = (now, old)
    return changes


def _write(path, file):
    if file is None:
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(file.data)
            stream.flush()
            os.fchmod(stream.fileno(), file.mode)
        except BaseException:
            temp.unlink()
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _backup(target, previous, base, changes):
    files = {
        n: {
            "before": _hash(old.data) if old else None,
            "mode": old.mode if old else None,
            "after": _hash(new.data),
        }
        for n, (old, new) in changes.items()
    }
    raw = json.dumps(
        {"previous": previous, "base": base, "files": files, "nonce": uuid.uuid4().hex},
        sort_keys=True,
    ).encode()
    revision = _hash(raw)
    folder = target / STORE / revision
    folder.mkdir(mode=0o700)
    for n, (old, _) in changes.items():
        if old:
            _write(folder / "before" / n, File(old.data, 0o600))
    _write(folder / "manifest.json", File(raw, 0o600))
    return revision


def _commit(target, head, previous, base, changes, rollback):
    store = _path(target, STORE)
    if not store.exists():
        store.mkdir(mode=0o700)
        _write(store / ".gitignore", File(b"*\n", 0o600))
        _write(store / "HEAD", File(b"", 0o600))
        head = File(b"", 0o600)
    lock = store / "lock"
    lock.mkdir(mode=0o700)
    done = []
    try:
        _check_store(target)
        if _read(target, STORE + "/HEAD") != head:
            raise ValueError("基线已改变，请重新预览")
        revision = (
            previous["previous"] if rollback else _backup(target, previous["id"], base, changes)
        )
        for name, (old, new) in changes.items():
            if _read(target, name) != old:
                raise ValueError(f"预览后文件已改变 {name}")
            _write(_path(target, name), new)
            done.append(name)
        _write(store / "HEAD", File(revision.encode(), 0o600))
        return revision
    except BaseException:
        for name in reversed(done):
            old, new = changes[name]
            if _read(target, name) == new:
                _write(_path(target, name), old)
        raise
    finally:
        lock.rmdir()


def adopt(source: Path, target: Path, *, apply=False, upgrade=False, rollback=False) -> dict:
    """默认只预览。出现任一冲突时整批不写入，非法参数或不安全路径抛出 ValueError。"""
    try:
        if any(type(flag) is not bool for flag in (apply, upgrade, rollback)):
            raise ValueError("apply、upgrade 和 rollback 只能使用布尔值")
        if upgrade and rollback:
            raise ValueError("不能同时升级和回滚")
        source, target = _root(source), _root(target)
        if source.is_relative_to(target) or target.is_relative_to(source):
            raise ValueError("模板与目标目录不得相同或嵌套")
        _check_store(target)
        if _path(target, STORE + "/lock").exists():
            raise ValueError("接入目录已锁定，请核实是否有其他写入或中断")
        head = _read(target, STORE + "/HEAD")
        if not head and (target / STORE).exists():
            raise ValueError("缺少备份指针，请先核对本地历史")
        previous = _history(target, head.data.decode("ascii") if head else "")
        conflicts, kept = {}, []
        if rollback:
            changes = _undo(target, previous, conflicts)
            base = _history(target, previous["previous"])["base"]
        else:
            if upgrade and not previous["id"]:
                raise ValueError("升级需要已有接入基线")
            base, changes = _plan(source, target, previous, upgrade, conflicts, kept)
        pending = bool(changes or base != previous["base"] or rollback)
        applied = bool(apply and not conflicts and pending)
        revision = previous["id"] if rollback else ""
        if applied:
            new_id = _commit(target, head, previous, base, changes, rollback)
            if not rollback:
                revision = new_id
        return {
            "action": "rollback" if rollback else "upgrade" if upgrade else "adopt",
            "applied": applied,
            "changes": sorted(changes),
            "preserved": kept,
            "conflicts": sorted(conflicts),
            "reasons": conflicts,
            "backup": f"{STORE}/{revision}" if revision else None,
            "baseline_changed": base != previous["base"],
        }
    except (OSError, KeyError, AttributeError, TypeError, OverflowError) as exc:
        raise ValueError(f"接入失败，检查文件、权限和备份清单 ({type(exc).__name__})") from exc
