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

from . import skills, customization, ownership
from .common import review_mode, unique

LOCK = ".sge/skills.lock.json"
NOTICE = ".sge/THIRD_PARTY_NOTICES.md"
SKILLS = ".sge/skills"
BUNDLED_DIRS = tuple(f"{SKILLS}/{name}" for name in skills.BUNDLED)

TEMPLATE_ONLY = {
    ".sge/template-files.json",
    ".sge/template-sha256.json",
    ".sge/tests/test_create.py",
    ".sge/tests/test_latest.py",
    ".sge/tests/test_sync_skills.py",
    ".sge/tools/latest.py",
}
STORE = ".sge-adoption"
LAUNCHER = "Update.command"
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
        and name not in TEMPLATE_ONLY
        and str(path) == name
        and ".." not in path.parts
        and "\\" not in name
        and "\0" not in name
        and (
            name in FIXED
            or name == LAUNCHER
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


def is_bundle(name):
    return name in (LOCK, NOTICE) or name.startswith(SKILLS + "/")


def bundle(root):
    """只从当前受信工具验证过的项目目录取七项技能。绝不导入目标仓程序。"""
    resolved = skills.resolve(root, offline=True)
    files = {}
    for name in (LOCK, NOTICE):
        item = _read(root, name)
        if not item or not item.data.strip():
            raise ValueError(f"缺少技能锁或随附声明 {name}")
        files[name] = item
    for key in skills.BUNDLED:
        folder = _path(root, f"{SKILLS}/{key}")
        if resolved[key] != folder or not folder.is_dir():
            raise ValueError(f"缺少随项目交付的技能 {key}")
        for path in folder.rglob("*"):
            name = path.relative_to(root).as_posix()
            if path.is_symlink() or not _allowed(name):
                raise ValueError(f"技能含不受支持的路径 {name}")
            if not path.is_dir():
                item = _read(root, name)
                if not item or item.mode & 0o111 or path.stat().st_nlink != 1:
                    raise ValueError(f"技能文件权限或链接异常 {name}")
                files[name] = item
    return files


def _parents(names):
    return {
        parent.as_posix()
        for name in names
        if name.startswith(SKILLS + "/")
        for parent in PurePosixPath(name).parents
        if parent.as_posix() not in (".", ".sge")
    }


def _check_bundle(target, base, incoming, conflicts):
    """额外文件、空目录、模式漂移都会改变锁定树。其他项目程序不归接入管理。"""
    expected = {n for n in base.keys() | incoming.keys() if is_bundle(n)}
    if not expected:
        return
    dirs = _parents(expected)
    managed = _parents(base)
    existing = []
    for folder in BUNDLED_DIRS:
        if folder not in dirs:
            # 回滚旧接入时，旧基线以外的选装副本仍归项目自己管理。
            continue
        path = _path(target, folder)
        if not path.exists():
            continue
        if not path.is_dir():
            raise ValueError(f"技能目录被占用 {folder}")
        if folder not in managed:
            # 旧版选装目录可能只有部分文件。不得把本地残片与新版混装。
            existing.append(folder + "/")
        for child in path.rglob("*"):
            name = child.relative_to(target).as_posix()
            if child.is_symlink() or name not in (dirs if child.is_dir() else expected):
                conflicts[name] = "技能目录含未登记内容"
    existing_prefixes = tuple(existing)
    for name in expected:
        item = _read(target, name)
        if name.startswith(existing_prefixes) and (not item or item.data != incoming[name].data):
            conflicts[name] = "已有技能目录不完整或与模板不符，请先备份并核对"
        if item and (
            (target / name).stat().st_nlink != 1
            or (name.startswith(SKILLS + "/") and item.mode & 0o111)
        ):
            conflicts[name] = "技能文件链接或执行权限异常"
        if name in base and (not item or _hash(item.data) != base[name]):
            conflicts[name] = "技能、锁或声明偏离接入基线"


def _inventory(root):
    if not _path(root, ".sge").is_dir():
        raise ValueError("模板缺少 .sge 目录")
    names = FIXED | SEEDS | {LAUNCHER}
    dashboard = _path(root, "Dashboard")
    if dashboard.exists():
        names.update(f"Dashboard/{p.name}" for p in dashboard.iterdir() if p.name.endswith(".md"))

    def walk(folder):
        for path in folder.iterdir():
            name = path.relative_to(root).as_posix()
            if name == SKILLS or is_bundle(name) or not _allowed(name):
                continue
            if path.is_symlink():
                raise ValueError(f"模板含符号链接 {name}")
            if path.is_dir():
                walk(path)
            else:
                names.add(name)

    walk(root / ".sge")
    files = {n: f for n in sorted(names) if (f := _read(root, n)) is not None}
    if LAUNCHER in files and not files[LAUNCHER].mode & stat.S_IXUSR:
        raise ValueError("模板的 Update.command 缺少执行权限")
    registry = files.get("Dashboard/Sessions.md")
    if registry and re.search(rb"(?m)^\s*\|\s*S-\d+", registry.data):
        raise ValueError("模板含项目登记，请改用干净分发包，保留原看板")
    return files | bundle(root)


def _split(data):
    """返回原始前缀、受管段、原始后缀。禁止猜测损坏段的边界。"""
    data.decode("utf-8")
    remainder = data.replace(BEGIN, b"").replace(END, b"")
    if re.search(rb"<!--\s*BM[-_ ]?SGE\s*:", remainder, re.I):
        raise ValueError("疑似损坏的 BM-SGE 标记，请先核对")
    if BEGIN not in data and END not in data:
        return data, b"", b""
    if data.count(BEGIN) != 1 or data.count(END) != 1 or data.index(BEGIN) > data.index(END):
        raise ValueError("受管段标记不完整或重复")
    start, stop = data.index(BEGIN), data.index(END) + len(END)
    return data[:start], data[start:stop], data[stop:]


def _legacy_base(target):
    """只认可公开 v0.1.0 的完整受管内容，不能仅凭版本号接管无历史的项目。"""
    # 5c1c2158069e6308cbe2ad805df46fd6134a100a 的受管文件，排除只在首次接入时补齐的页面。
    names = FIXED | {
        ".sge/" + path
        for path in (
            "ADOPTION.md INSTALL.md KNOWLEDGE.md REFERENCE.md REVIEW.md adapters/README.md "
            "project.json routing.json schemas/facts.json sge.py skills.lock.json "
            "tests/test_adoption.py tests/test_knowledge.py tests/test_lifecycle.py "
            "tests/test_skills.py tests/test_trials.py tools/__init__.py tools/adoption.py "
            "tools/board.py tools/changes.py tools/common.py tools/knowledge.py tools/lifecycle.py "
            "tools/reviews.py tools/routing.py tools/skills.py trials/README.md trials/cases.py "
            "trials/hosts.py trials/manual.md trials/run.py"
        ).split()
    }
    base = {}
    for name in sorted(names):
        item = _read(target, name)
        if item:
            base[name] = _hash(_split(item.data)[1] if name in DOCS else item.data)
    digest = _hash(json.dumps(base, sort_keys=True).encode())
    if digest != "5447330d0b771877a1f036c7444fb967878fbc6ada4b7be5b5d0501035d013a1":
        raise ValueError("升级需要原接入历史或完整未改动的 v0.1.0 受管文件")
    return base


def _plan(source, target, previous, upgrade, conflicts, kept):
    base = previous["base"].copy()
    changes = {}
    incoming = _inventory(source)
    _check_bundle(target, base, incoming, conflicts)
    config = ".sge/project.json"
    for name in sorted(incoming.keys() | DOCS | base.keys() | {config}):
        new = incoming.get(name)
        old = _read(target, name)
        if name == LAUNCHER and new and old and not old.mode & stat.S_IXUSR:
            conflicts[name] = "已有升级入口不可执行，请核对文件归属和权限"
            continue
        local = old.data if old else b""
        if name == config and old:
            try:
                settings = json.loads(local, object_pairs_hook=unique)
                if isinstance(settings, dict):
                    review_mode(settings)
            except ValueError:
                settings = None
            if (
                not isinstance(settings, dict)
                or settings.get("protocol", "proportional") != "proportional"
            ):
                conflicts[name] = "已有项目协议不兼容或无法判定"
                continue
        if _seed(name):
            if not previous["id"] and not upgrade and old is None and new:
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
            if name in base and (not block or _hash(block) != base[name]):
                conflicts[name] = "受管段偏离接入基线，请保存本地改动并核对后重试"
                continue
            if FULL.search((left + b"\n" + right).decode("utf-8")):
                conflicts[name] = "已有完整 SGE 约束，请先人工核对"
                continue
        if not new:
            if name in base and name.startswith(SKILLS + "/"):
                if upgrade and old and _hash(old.data) == base[name]:
                    changes[name] = (old, None)
                    del base[name]
                else:
                    conflicts[name] = "技能文件已退役，需从干净基线显式升级"
            elif name in base:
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
    _check_bundle(target, record["base"], {}, conflicts)
    for name, meta in record["files"].items():
        old = None
        if meta["before"] is not None:
            saved = _read(target, f"{STORE}/{record['id']}/before/{name}")
            if not saved or _hash(saved.data) != meta["before"]:
                raise ValueError(f"备份缺失或摘要错误 {name}")
            old = File(saved.data, meta["mode"])
        now = _read(target, name)
        if meta["after"] is None:
            if now:
                conflicts[name] = "退役路径已重新占用"
            else:
                changes[name] = (None, old)
            continue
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


def _backup(target, previous, base, changes, new_dirs):
    files = {
        n: {
            "before": _hash(old.data) if old else None,
            "mode": old.mode if old else None,
            "after": _hash(new.data) if new else None,
        }
        for n, (old, new) in changes.items()
    }
    raw = json.dumps(
        {
            "previous": previous,
            "base": base,
            "files": files,
            "nonce": uuid.uuid4().hex,
            "created_dirs": sorted(new_dirs),
        },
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


def _prune_empty(target, candidates):
    for name in sorted(candidates, reverse=True):
        directory = _path(target, name)
        if directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()


def _verify_backup(target, revision, changes):
    record = _history(target, revision)
    for name, (old, _) in changes.items():
        if old:
            saved = _read(target, f"{STORE}/{revision}/before/{name}")
            if not saved or saved.data != old.data or record["files"][name]["mode"] != old.mode:
                raise ValueError(f"备份核验失败 {name}")


def _commit(target, head, previous, base, changes, rollback, *, verify=None):
    store = _path(target, STORE)
    if any(_path(target, n).exists() for n in ("Dashboard/.session-lock","Dashboard/.manual-transaction",
                                              "Dashboard/.manual-transaction.committed",
                                              "Dashboard/.scope-transaction","Dashboard/.scope-transaction.committed")):
        raise ValueError("看板写入或恢复尚未完成")
    if head is None:
        store.mkdir(mode=0o700)
        _write(store / ".gitignore", File(b"*\n", 0o600))
        _write(store / "HEAD", File(b"", 0o600))
        head = File(b"", 0o600)
    lock = store / "lock"
    lock.mkdir(mode=0o700)
    done = []
    new_dirs = set()
    revision = None
    try:
        _check_store(target)
        if any(_path(target, n).exists() for n in ("Dashboard/.session-lock","Dashboard/.manual-transaction",
                                              "Dashboard/.manual-transaction.committed",
                                              "Dashboard/.scope-transaction","Dashboard/.scope-transaction.committed")):
            raise ValueError("看板写入或恢复尚未完成")
        if _read(target, STORE + "/HEAD") != head:
            raise ValueError("基线已改变，请重新预览")
        parents = {
            p.as_posix() for n in changes if n.startswith(".sge/")
            for p in PurePosixPath(n).parents if p.as_posix() not in (".", ".sge")
        }
        new_dirs = {n for n in parents if not _path(target, n).exists()}
        revision = (
            previous["previous"]
            if rollback
            else _backup(target, previous["id"], base, changes, new_dirs)
        )
        if verify:
            if not rollback:
                _verify_backup(target, revision, changes)
            verify(False)
        for name, (old, new) in changes.items():
            if _read(target, name) != old:
                raise ValueError(f"预览后文件已改变 {name}")
            done.append(name)
            _write(_path(target, name), new)
        # 回滚只清理本次创建的空目录。升级只清理退役的空技能目录。
        candidates = (
            set(previous.get("created_dirs", ())) & parents
            if rollback else _parents(previous["base"]) - _parents(base)
        )
        _prune_empty(target, candidates)
        if verify:
            # 离线自检在 HEAD 正式提交前运行，明确指向已核过的本次事务。
            if not rollback:
                _write(lock / "prepared", File(revision.encode(), 0o600))
            try:
                verify(True)
            finally:
                if not rollback:
                    (lock / "prepared").unlink()
            if not rollback:
                _verify_backup(target, revision, changes)
        if _read(target, STORE + "/HEAD") != head:
            raise ValueError("写入期间基线指针发生变化")
        pointer = File(revision.encode(), 0o600)
        _write(store / "HEAD", pointer)
        if _read(target, STORE + "/HEAD") != pointer:
            raise ValueError("写入后未能核对备份指针")
        # 即使回退到同一版本也换代，过期预览和复核不可重新生效。
        token = File(uuid.uuid4().hex.encode(), 0o600)
        _write(store/"generation", token)
        if _read(target, STORE+"/generation") != token:
            raise ValueError("安装代次读回不符")
        return revision
    except BaseException as exc:
        # 替换可能已经生效后才报错。仅撤销本次写入，不能把并发编辑覆盖回旧版。
        failed = []
        if revision is not None:
            try:
                pointer = _read(target, STORE + "/HEAD")
                if pointer == File(revision.encode(), 0o600):
                    _write(store / "HEAD", head)
                if _read(target, STORE + "/HEAD") != head:
                    failed.append(STORE + "/HEAD")
            except Exception:
                failed.append(STORE + "/HEAD")
        for name in reversed(done):
            old, new = changes[name]
            try:
                if _read(target, name) == new:
                    _write(_path(target, name), old)
                if _read(target, name) != old:
                    failed.append(name)
            except Exception:
                failed.append(name)
        try:
            _prune_empty(target, new_dirs)
        except (OSError, ValueError):
            failed.extend(sorted(new_dirs))
        if verify and done:
            # 逆序恢复过程中，先已恢复的路径仍可能被其他进程修改。
            try:
                verify(False)
                if _read(target, STORE + "/HEAD") != head:
                    failed.append(STORE + "/HEAD")
            except Exception as error:
                failed.append(str(error))
        if failed:
            raise ValueError(
                f"{exc}。回滚未完整恢复 {', '.join(failed)}，请保留 {STORE}/{revision} 人工核对"
            ) from exc
        if verify and done:
            raise ValueError(f"{exc}。已回滚并核对原文件和权限，备份见 {STORE}/{revision}") from exc
        raise
    finally:
        lock.rmdir()


def adopt(source: Path, target: Path, *, apply=False, upgrade=False, rollback=False,
          doc_limit=ownership.LIMIT) -> dict:
    """默认只预览。出现任一冲突时整批不写入，非法参数或不安全路径抛出 ValueError。"""
    try:
        if any(type(flag) is not bool for flag in (apply, upgrade, rollback)):
            raise ValueError("apply、upgrade 和 rollback 只能使用布尔值")
        if upgrade and rollback:
            raise ValueError("不能同时升级和回滚")
        source, target = _root(source), _root(target)
        if source.is_relative_to(target) or target.is_relative_to(source):
            raise ValueError("模板与目标目录不得相同或嵌套")
        ownership.repository(target, DOCS | {".sge/project.json"})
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
                previous["base"] = _legacy_base(target)
            base, changes = _plan(source, target, previous, upgrade, conflicts, kept)
        warnings, verify_rules, view = customization.preflight(target, changes, conflicts, rollback=rollback)
        if view:
            kept.append(customization.FILE)
        verify_owner = boundary(target, base, changes, conflicts, warnings, doc_limit, rollback=rollback)

        from . import integrity
        source_id = None
        package = {integrity.PORT, ".sge/tools/adoption.py", ".sge/tools/integrity.py"}
        if not rollback and not conflicts and (package.intersection(base)
                or (integrity.CORE in base and (source/integrity.HASH).exists())
                or all(f"{folder}/SKILL.md" in base for folder in BUNDLED_DIRS)):
            source_id = integrity.template(source)
        from . import portability
        result = {}
        expected = prior = None
        if apply and not conflicts:
            now = _read(target, LOCK)
            # 回退的目标取自事务前镜像，非回退取自独立来源目录。
            desired = (changes[LOCK][1] if LOCK in changes else now) if rollback else _read(source, LOCK)
            # 事务的目标清单已在写前生成。老包可能只带四项，恢复时只证明原有文件。
            entries = {f"{SKILLS}/{name}/SKILL.md" for name in skills.BUNDLED}
            if entries <= base.keys():
                if not desired or _hash(desired.data) != base[LOCK]:
                    raise ValueError("目标锁与写前清单不一致")
                expected = portability.pins(desired.data)
                if now and entries <= previous["base"].keys():
                    prior = portability.pins(now.data)
            elif desired:
                result.update(status="legacy", complete=False, may_publish=False,
                              note="旧包仅核对实际受管内容，未确认完整能力")

        def verify(done):
            verify_owner(done)
            if source_id:
                if integrity.template(source) != source_id:
                    raise ValueError("模板在事务中变化")
            if done and expected:
                result["installed_tools"] = integrity.installed(target,base)
            if done and result.get("status") == "legacy":
                for name, checksum in base.items():
                    if name == LOCK or is_bundle(name):
                        actual = _read(target, name)
                        if not actual or _hash(actual.data) != checksum:
                            raise ValueError("旧包恢复与目标清单不符")
            if done and expected:
                event = ("rollback" if rollback else "upgrade") if prior else "install"
                result.update(portability.verify(target,event,prior,expected))
                result["skill_changed"] = result["changed"]
                result["tool_changed"] = integrity.tools(previous["base"]) != integrity.tools(base)
                result["changed"] = result["skill_changed"] or result["tool_changed"]
            verify_rules(done)

        pending = bool(changes or base != previous["base"] or rollback)
        applied = bool(apply and not conflicts and pending)
        revision = previous["id"] if rollback else ""
        if applied:
            verify(False)
            new_id = _commit(target, head, previous, base, changes, rollback, verify=verify)
            if not rollback:
                revision = new_id
        return {
            "warnings": warnings,
            "effective_rules": view,
            "portability": result, "template_sha256": source_id,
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


def boundary(target, names, changes, conflicts, warnings, limit, *, installed=False, baseline=None, rollback=False):
    """按最终内容检查指令，返回事务可复用的只读复验函数。"""
    from .common import require
    require(type(limit) is int and limit > 0, "请指定正整数的指令字节上限")
    names = set(names) | changes.keys() | DOCS
    creating = [n for n, (old, new) in changes.items() if new and not old and not rollback]
    identity = ownership.repository(target, names, creating=creating)
    warnings.append("Git 根归属已核对，沿用现有工作树。" if identity else
                    "独立目录未初始化 Git，本操作不会建仓。")
    if any(p.name.casefold() == "agent.md" for p in target.iterdir()):
        warnings.append("根目录 Agent.md 不是默认入口，请核对后自行合入 AGENTS.md，原件保持不动。")
    warnings.append("仅核对根目录，子目录指令可能优先，累计长度和实际加载请在工作目录复核。")
    override = _read(target, "AGENTS.override.md")
    if override and override.data.strip():
        conflicts["AGENTS.override.md"] = "非空根覆盖文件会遮挡 AGENTS.md。请自行核对并合并或移走覆盖文件后重试。"
    current = {name: _read(target, name) for name in DOCS}
    after = {n: changes[n][1] if n in changes else current[n] for n in DOCS}
    for name, item in after.items():
        try:
            data = item.data if item else b""
            left, block, right = _split(data)
            if installed:
                require(block, "未发现受管段，请从独立模板核对接入状态")
                expected = (baseline or {}).get(name)
                if expected:
                    require(_hash(block) == expected, "受管段偏离接入基线，请先保存并核对本地变更")
                else:
                    warnings.append(f"{name} 无可核验接入基线，仅核对结构，未证明受管段与官方一致。")
            if block:
                require(left.rfind(b"<!--") <= left.rfind(b"-->"),
                        "受管段可能被未闭合的注释隐藏，请核对原指令")
            outside = (left + b"\n" + right).decode()
            require(not FULL.search(outside) and not re.search(
                r"(?:忽略|禁用|禁止使用|不要执行|不加载|ignore|disable|do not use).{0,24}"
                r"(?:BM[- ]SGE|\.sge[/\\]|sge\.py|AGENTS\.md)", outside, re.I),
                "段外约定可能禁用入口或要求其他治理方式，请确认并调和原有约定")
            if name == "AGENTS.md":
                require(len(data) <= limit, f"根指令合并后 {len(data)} 字节，超过 {limit} 字节，可能截断。"
                        "请拆分约定或确认宿主实际限制后传 --project-doc-max-bytes")
        except ValueError as exc:
            conflicts.setdefault(name, str(exc))

    def verify(done):
        require(ownership.repository(target, names) == identity, "Git 归属、提交或索引在操作期间变化，请重新预览")
        require(_read(target, "AGENTS.override.md") == override, "根覆盖文件在操作期间变化")
        for name, item in (after if done else current).items():
            require(_read(target, name) == item, f"{name} 在操作期间变化，请保留现场并重试")

    return verify
