"""按仓库锁文件校验项目技能。解析和安装均不执行包内代码。"""

from __future__ import annotations

import gzip
import hashlib
from http.client import HTTPException
import importlib.metadata
import io
import json
import os
from pathlib import Path
import re
import stat
import tarfile
import tempfile
import urllib.request
import time
from urllib.error import HTTPError
import zlib

CORE = (
    "sge-governed-checkpoints",
    "dashboard-governance",
    "contract-first-delivery",
    "doc-system-kb-builder",
)
# 旧版 --extra 和 optional_skills 仍接受这两个名称。现在均随仓提供。
EXTRAS = ("pdi", "llm-artifact-evaluator")
REVIEW = "review-heuristics"
BUNDLED = CORE + EXTRAS + (REVIEW,)
# 只使用经过核验的完整锁。
_TRUSTED_LOCKS = {
    "06784ab7a01af40cc61048f4716ef09f6beda641a03b0b572370a83d94c44b02",
}
_MAX_DOWNLOAD = 16 << 20
_MAX_TREE = 64 << 20


def _digest(value) -> str:
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("技能锁含重复字段")
        result[key] = value
    return result


def _safe_path(name: str):
    if (
        "\\" in name
        or ":" in name
        or "\x00" in name
        or any(p in ("", ".", "..") for p in name.split("/"))
    ):
        raise ValueError("技能路径不安全")


def _read_lock(root: Path) -> dict:
    folder = root.resolve(strict=True) / ".sge"
    lock = folder / "skills.lock.json"
    if folder.is_symlink() or not stat.S_ISREG(lock.lstat().st_mode):
        raise ValueError("技能锁必须是仓库中的普通文件")
    data = json.loads(lock.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    if _digest(data) not in _TRUSTED_LOCKS:
        raise ValueError("技能锁未经核准或已被改动，请恢复完整的受信锁文件")
    pins = data["skills"]
    if data["version"] != 1 or pins.keys() != set(BUNDLED):
        raise ValueError("技能锁缺少随附技能或含未知技能")
    for name, pin in pins.items():
        _safe_path(pin["path"])
        if (
            pin["optional"] is not False
            or pin["path"].split("/")[-1] != name
            or not re.fullmatch(r"buccaneermethodology/[a-z0-9-]+", pin["repo"])
            or not re.fullmatch(r"[0-9a-f]{40}", pin["commit"])
            or not re.fullmatch(r"[0-9a-f]{64}", pin["tree_sha256"])
        ):
            raise ValueError(f"{name} 的锁定信息无效")
    return pins


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("拒绝技能下载重定向")


def public_bytes(url, limit):
    """Retry temporary transport failures only. Never retry a bad pin or a bad payload."""
    for attempt in range(4):
        try:
            with urllib.request.build_opener(_NoRedirect()).open(url, timeout=30) as response:
                raw = response.read(limit + 1)
                if len(raw) > limit:
                    raise ValueError("技能下载超出大小限制")
                if response.headers.get("Content-Length") and int(
                    response.headers["Content-Length"]
                ) != len(raw):
                    raise OSError("下载中断")
                return raw
        except HTTPError as exc:
            if exc.code < 500 or attempt == 3:
                raise
        except (OSError, HTTPException):
            if attempt == 3:
                raise
        time.sleep(2**attempt)


def _download(pin: dict) -> bytes:
    url = f"https://codeload.github.com/{pin['repo']}/tar.gz/{pin['commit']}"
    return public_bytes(url, _MAX_DOWNLOAD)


def _unpack(raw: bytes, pin: dict, dest: Path):
    # 不调用 extractall，不使用归档中的属主、链接或写权限。
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
        payload = gz.read(_MAX_TREE + 1)
    if len(payload) > _MAX_TREE:
        raise ValueError("技能归档展开后超出大小限制")
    base = pin["repo"].split("/")[-1] + "-" + pin["commit"]
    prefix = base + "/" + pin["path"] + "/"
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:") as archive:
        if archive.pax_headers.get("comment") != pin["commit"]:
            raise ValueError("归档提交与技能锁不符")
        for entry in archive:
            _safe_path(entry.name)
            if (
                entry.name.split("/")[0] != base
                or entry.name in seen
                or not (entry.isdir() or entry.isreg())
                or entry.issparse()
            ):
                raise ValueError("归档含错误根目录、重复路径、链接或特殊文件")
            seen.add(entry.name)
            if not entry.name.startswith(prefix):
                continue
            path = dest / entry.name[len(prefix) :]
            if entry.isdir():
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(entry) as source, path.open("xb") as output:
                output.write(source.read())
            path.chmod(0o700 if entry.mode & 0o111 else 0o600)


def tree_hash(folder: Path):
    rows = []
    total = 0
    pending = [folder]
    while pending:
        parent = pending.pop()
        for path in parent.iterdir():
            info = path.lstat()
            rel = path.relative_to(folder).as_posix()
            if stat.S_ISDIR(info.st_mode):
                rows.append([rel, "d"])
                pending.append(path)
            elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                total += info.st_size
                if total > _MAX_TREE:
                    raise ValueError("技能目录超出大小限制")
                rows.append(
                    [
                        rel,
                        "x" if info.st_mode & 0o111 else "f",
                        hashlib.sha256(path.read_bytes()).hexdigest(),
                    ]
                )
            else:
                raise ValueError(f"技能目录含链接或特殊文件：{rel}")
    if not (folder / "SKILL.md").is_file():
        raise ValueError(f"缺少 SKILL.md：{folder.name}")
    return _digest(sorted(rows))


def _verify(folder: Path, pin: dict):
    if tree_hash(folder) != pin["tree_sha256"]:
        raise ValueError(f"项目技能摘要不符，拒绝使用或覆盖：{folder.name}")


def _exists(path: Path) -> bool:
    for node in [*reversed(path.parents), path]:
        try:
            mode = node.lstat().st_mode
        except FileNotFoundError:
            return False
        if not stat.S_ISDIR(mode):
            raise ValueError(f"技能路径含链接或非目录：{node}")
    return True


def _install(path: Path, pin: dict):
    raw = _download(pin)
    if not _exists(path.parent):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not _exists(path.parent):
        raise ValueError("技能目录不可用")
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp) / path.name
        stage.mkdir(mode=0o700)
        _unpack(raw, pin, stage)
        _verify(stage, pin)
        # 同一用户的其他安装进程可能已经成功。复用前由调用方重新验树。
        if not _exists(path):
            try:
                stage.rename(path)
            except OSError:
                if not _exists(path):
                    raise


def resolve(
    root: Path, *, install=False, offline=False, extras=(), allow_missing_review=False
) -> dict[str, Path]:
    """严格校验所有已部署技能。仅可选审查初选允许整个方法包未部署。"""
    try:
        if any(type(flag) is not bool for flag in (install, offline, allow_missing_review)):
            raise ValueError("install、offline 和 allow_missing_review 必须是布尔值")
        pins = _read_lock(Path(root))
        selected = {extras} if isinstance(extras, str) else set(extras)
        if not selected <= set(EXTRAS):
            raise ValueError("未知的旧版选装技能")
        local = Path(root).resolve(strict=True) / ".sge/skills"
        result = {}
        missing = []
        for name in BUNDLED:
            pin = pins[name]
            path = local / name
            if _exists(path):
                _verify(path, pin)
            elif name == REVIEW and allow_missing_review and not install:
                continue
            else:
                missing.append(name)
            result[name] = path
        if missing and (offline or not install):
            raise ValueError(
                "缺少项目技能，请从可信版本恢复或运行 setup 补齐：" + ", ".join(missing)
            )
        for name in missing:
            path = result[name]
            _install(path, pins[name])
            if not _exists(path):
                raise ValueError(f"技能写入失败：{name}")
            _verify(path, pins[name])
        return result
    except ValueError:
        raise
    except (
        OSError,
        HTTPException,
        EOFError,
        tarfile.TarError,
        zlib.error,
        RuntimeError,
        TypeError,
        KeyError,
        OverflowError,
    ) as exc:
        raise ValueError(f"技能解析或安装失败：{exc}") from exc


def select(root, resolved, names):
    """Explicit overrides are supplied by the caller, never inferred from task data."""
    pins = _read_lock(root)
    chosen = set(names)
    if len(chosen) != len(names) or not chosen <= resolved.keys():
        raise ValueError("未知、未启用或重复的全局技能")
    selected = dict(resolved)
    identities = {}
    for name, local in resolved.items():
        pin = pins[name]
        if name not in chosen:
            identities[name] = dict(
                source="project",
                version=pin["tag"],
                tree_sha256=pin["tree_sha256"],
                commit=pin["commit"],
            )
            continue
        base = Path(os.getenv("AGENT_SKILLS_ROOT", "~/.codex/skills")).expanduser()
        if not base.is_absolute() or ".." in base.parts:
            raise ValueError("请指定可信的全局技能绝对目录")
        folder = base / name
        if not _exists(folder) or folder.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"全局技能不存在或指向项目内部：{name}")
        digest = tree_hash(folder)
        header = (folder / "SKILL.md").read_text(encoding="utf-8").split("---", 2)
        if (
            len(header) != 3
            or header[0].strip()
            or re.findall(r"^name:[ \t]*(\S+)[ \t]*$", header[1], re.M) != [name]
        ):
            raise ValueError(f"全局技能名称不符：{name}")
        script = {
            CORE[0]: "task_classifier.py",
            CORE[1]: "validate_dashboard.py",
            CORE[2]: "validate_contract_package.py",
            CORE[3]: "check_kb_delta.py",
            EXTRAS[1]: "evaluate_artifacts.py",
        }.get(name)
        if script and not (folder / "scripts" / script).is_file():
            raise ValueError(f"全局技能缺少兼容入口：{name}")
        version = pin["tag"] if digest == pin["tree_sha256"] else "unknown"
        if (folder / "VERSION").is_file():
            label = (folder / "VERSION").read_text(encoding="utf-8").strip()
            if re.fullmatch(r"v?[0-9]+(?:[.][0-9]+){1,3}(?:[-+][A-Za-z0-9.-]+)?", label):
                version = label
        selected[name] = folder
        identities[name] = dict(source="global", version=version, tree_sha256=digest)
    return selected, identities


def script_path(resolved: dict[str, Path], name: str, filename: str) -> Path:
    """调用脚本前按实际入口检查依赖。用当前解释器加 -E -s -B 运行返回的路径。"""
    if name not in resolved or not re.fullmatch(r"[a-zA-Z0-9_]+[.]py", filename):
        raise ValueError("未解析的技能或非法脚本名")
    path = resolved[name] / "scripts" / filename
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError(f"技能脚本不存在或不安全：{filename}")
    if name == CORE[0] and filename in ("stop_gate.py", "workflow_delivery.py"):
        try:
            if importlib.metadata.version("jsonschema") != "4.26.0":
                raise ValueError("版本不符")
            from jsonschema import Draft202012Validator, FormatChecker  # noqa: F401
        except (ImportError, ValueError) as exc:
            raise ValueError(f"{filename} 需要 jsonschema==4.26.0") from exc
    return path
