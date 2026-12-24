"""只读查询官方发布，将通过完整性检查的版本展开到独立的新目录，不执行包内代码。"""

from __future__ import annotations

from http.client import HTTPException
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import unicodedata
from urllib.error import HTTPError
from urllib.parse import urlsplit
import urllib.request
import zipfile
import zlib

from .common import digest, require, unique


REPO = "buccaneermethodology/bm-sge-harness"
API = f"https://api.github.com/repos/{REPO}/releases"
WEB = f"https://github.com/{REPO}/releases"
PREFIX = "bm-sge-harness"
MANIFEST = ".sge/template-files.json"
HASHES = ".sge/template-sha256.json"
MAX_ZIP = 32 << 20
MAX_TREE = 128 << 20
MAX_FILE = 16 << 20
# 历史预览版只用于还原旧基线，不参与 latest 选择。0.1.0 当时尚无包内清单。
PREVIEWS = {
    "0.1.0": "5a66f0bd53de3990925ebb6e67f4da68df22cd9b3786368d37804c58f928136a",
    "0.2.0": "33eced1661064046b7668b3f9c924cb3eb3ab4b3d08344619c52ea86287a5bbf",
    "0.2.1": "79b254448d1d65a7d7b9bca3d37286c940f502f89b0c49e5f4110907296066cd",
}


class _AssetRedirect(urllib.request.HTTPRedirectHandler):
    """API 禁止重定向。仅允许官方附件跳转到 GitHub 的 HTTPS 附件服务器。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        require(
            req.full_url.startswith(WEB + "/download/")
            and target.scheme == "https"
            and target.netloc in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
            and not target.fragment,
            "拒绝非官方附件重定向",
        )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _read(url, limit):
    try:
        with urllib.request.build_opener(_AssetRedirect()).open(url, timeout=30) as response:
            require(response.status == 200, "官方发布响应异常")
            length = response.headers.get("Content-Length")
            if length is not None:
                require(0 < int(length) <= limit, "官方发布响应长度异常")
            data = response.read(limit + 1)
            require(0 < len(data) <= limit, "官方发布内容为空或过大")
            require(length is None or len(data) == int(length), "官方发布下载中断")
            return data
    except HTTPError as exc:
        if exc.code == 404 and url == API + "/latest":
            raise ValueError("官方仓库暂无可用正式版或发布页不可访问") from None
        raise ValueError(f"读取官方发布失败，HTTP {exc.code}") from None
    except (OSError, HTTPException) as exc:
        raise ValueError("无法连接官方发布服务，请检查网络后重试") from exc


def _json(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)


def _version(value):
    require(
        isinstance(value, str) and re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value),
        "需要正式版本号，例如 0.3.0",
    )
    return value


def _release(version=None):
    suffix = "latest" if version is None else "tags/v" + version
    release = _json(_read(f"{API}/{suffix}", 2 << 20))
    require(isinstance(release, dict), "官方发布元数据格式异常")
    tag = release.get("tag_name")
    require(isinstance(tag, str) and tag.startswith("v"), "缺少正式版本标签")
    number = _version(tag[1:])
    historical = number in PREVIEWS
    require(
        (version is None or version == number)
        and release.get("html_url") == f"{WEB}/tag/{tag}"
        and re.fullmatch(re.escape(API) + r"/[1-9][0-9]*", str(release.get("url")))
        and release.get("draft") is False
        and release.get("prerelease") is historical
        and (version is not None or not historical),
        "官方仓库、标签或发布渠道不符",
    )
    return number, release


def latest() -> str:
    """仅查询 GitHub 标记的最新正式版，不以预览版或分支替代。"""
    return _release()[0]


def _asset(version, release):
    name = f"{PREFIX}-v{version}.zip"
    url = f"{WEB}/download/v{version}/{name}"
    assets = release.get("assets")
    require(isinstance(assets, list) and all(isinstance(a, dict) for a in assets), "附件列表异常")
    matches = [a for a in assets if a.get("name") == name or a.get("browser_download_url") == url]
    require(len(matches) == 1, "未找到唯一的官方 ZIP 附件")
    asset = matches[0]
    size = asset.get("size")
    checksum = asset.get("digest")
    require(
        asset.get("name") == name
        and asset.get("state") == "uploaded"
        and asset.get("browser_download_url") == url
        and re.fullmatch(re.escape(API) + r"/assets/[1-9][0-9]*", str(asset.get("url")))
        and type(size) is int and 0 < size <= MAX_ZIP
        and isinstance(checksum, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", checksum),
        "官方附件名称、来源、大小或 SHA-256 声明无效",
    )
    if version in PREVIEWS:
        require(checksum == "sha256:" + PREVIEWS[version], "历史预览版与已知官方摘要不符")
    raw = _read(url, size)
    require(len(raw) == size and "sha256:" + digest(raw) == checksum, "下载文件大小或 SHA-256 不符")
    return raw


def _parts(info):
    name = info.orig_filename
    parts = name.removesuffix("/").split("/")
    require(name == info.filename and parts[0] == PREFIX and len(parts) <= 64, "ZIP 根目录或路径异常")
    for piece in parts:
        require(
            piece and len(piece.encode("utf-8")) <= 255 and not piece.endswith((" ", "."))
            and not re.search(r'[\\:\x00-\x1f<>"|?*]', piece)
            and piece.casefold() not in {".git", ".env", ".sge-adoption", "__pycache__"}
            and not re.fullmatch(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", piece, re.I),
            "ZIP 含不安全路径",
        )
    return parts[1:]


def _unpack(raw):
    """仅在内存中解码普通文件，禁止重复路径、大小写别名、链接和特殊设备。"""
    files, directories, parents, seen = {}, set(), set(), {}
    total = 0
    require(raw.startswith(b"PK\x03\x04") and len(raw) <= MAX_ZIP, "无效 ZIP 或超过大小限制")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        require(len(archive.infolist()) <= 4096, "ZIP 条目过多")
        for info in archive.infolist():
            parts = _parts(info)
            path = "/".join(parts)
            mode = info.external_attr >> 16
            kind = stat.S_IFDIR if info.is_dir() else stat.S_IFREG
            total += info.file_size
            require(
                stat.S_IFMT(mode) in (0, kind) and not mode & 0o7000
                and not info.flag_bits & 1
                and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                and total <= MAX_TREE and info.file_size <= MAX_FILE
                and info.file_size <= max(1, info.compress_size) * 250,
                "ZIP 包含链接、特殊文件或异常压缩内容",
            )
            for i in range(1, len(parts) + 1):
                rel = "/".join(parts[:i])
                key = unicodedata.normalize("NFC", rel).casefold()
                require(seen.setdefault(key, rel) == rel, "ZIP 路径大小写或编码冲突")
                if i < len(parts):
                    parents.add(rel)
            require(path not in files and path not in directories, "ZIP 路径重复")
            data = archive.read(info)
            require(len(data) == info.file_size, "ZIP 文件长度不符")
            if info.is_dir():
                require(not data, "ZIP 目录携带文件内容")
                directories.add(path)
            else:
                require(path and not info.external_attr & 0x10, "ZIP 文件与目录标记冲突")
                files[path] = (data, mode)
    require(directories <= parents | {""} and not parents.intersection(files), "ZIP 含空目录或路径冲突")
    return files


def _verify(files, version):
    require({".sge/project.json", ".sge/sge.py"} <= files.keys(), "缺少项目版本或治理入口")
    config = _json(files[".sge/project.json"][0])
    require(isinstance(config, dict) and config.get("version") == version, "项目版本与官方标签不符")
    if version == "0.1.0":
        return  # 外层已强制比对固定的官方 ZIP 摘要。
    require({MANIFEST, HASHES} <= files.keys(), "缺少模板清单或校验表")
    inventory = _json(files[MANIFEST][0])
    require(
        isinstance(inventory, list) and all(isinstance(n, str) for n in inventory)
        and len(inventory) == len(files) and set(inventory) == files.keys(),
        "模板清单与 ZIP 内容不符",
    )
    expected = _json(files[HASHES][0])
    require(
        expected == {n: digest(data) for n, (data, _) in files.items() if n != HASHES},
        "模板逐文件 SHA-256 校验失败",
    )
    if version not in PREVIEWS:
        require("Update.command" in files and ".sge/update.py" in files, "缺少升级入口或脚本")
        mode = files["Update.command"][1]
        require(mode & 0o500 == 0o500 and not mode & 0o022, "Update.command 权限不符")


def fetch(version: str, dest: Path) -> Path:
    """核对指定版本的公开附件及完整文件清单后，返回新目录内的模板根。"""
    dest = Path(dest).absolute()
    require(not os.path.lexists(dest) and dest.parent.resolve(strict=True) == dest.parent,
            "下载目标已存在或上级目录含链接")
    try:
        _, release = _release(_version(version))
        files = _unpack(_asset(version, release))
        _verify(files, version)
    except (zipfile.BadZipFile, RuntimeError, EOFError, zlib.error) as exc:
        raise ValueError("官方 ZIP 格式错误或内容损坏") from exc
    dest.mkdir(mode=0o700)
    root = dest / PREFIX
    try:
        for name, (data, mode) in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as out:
                out.write(data)
            path.chmod(0o755 if mode & 0o111 else 0o644)
    except BaseException:
        shutil.rmtree(dest)
        raise
    return root
