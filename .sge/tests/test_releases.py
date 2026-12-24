"""固定公开元数据和本地生成的附件。测试不联网、不运行附件内程序。"""

import io
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request
import warnings
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import releases as r  # noqa: E402


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


def package(version="0.3.0", *, files=None, mode=0o100755, extra=(), compression=zipfile.ZIP_DEFLATED):
    data = {
        ".sge/project.json": encode({"version": version}),
        ".sge/sge.py": b"raise RuntimeError('do not execute')",
        ".sge/update.py": b"raise RuntimeError('do not execute')",
        "Update.command": b"#!/bin/sh\nexit 1\n",
        "docs/说明.md": "正文".encode(),
    }
    data[r.MANIFEST] = encode(sorted([*data, r.MANIFEST, r.HASHES]))
    data[r.HASHES] = encode({k: r.digest(v) for k, v in data.items()})
    data.update(files or {})
    buffer = io.BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(buffer, "w") as archive:
        warnings.simplefilter("ignore", UserWarning)
        archive.writestr(r.PREFIX + "/", b"")
        for name, body in data.items():
            if body is not None:
                entry = zipfile.ZipInfo(r.PREFIX + "/" + name)
                entry.external_attr = (mode if name == "Update.command" else 0o100644) << 16
                archive.writestr(entry, body, compress_type=compression)
        for name, body in extra:
            archive.writestr(name, body)
    return buffer.getvalue()


def release(raw, version="0.3.0", **changes):
    tag = "v" + version
    name = f"bm-sge-harness-{tag}.zip"
    asset = dict(name=name, size=len(raw), state="uploaded", digest="sha256:" + r.digest(raw),
                 url=f"{r.API}/assets/123", browser_download_url=f"{r.WEB}/download/{tag}/{name}")
    data = dict(url=f"{r.API}/456", html_url=f"{r.WEB}/tag/{tag}", tag_name=tag,
                prerelease=version in r.PREVIEWS, draft=False, assets=[asset])
    return {**data, **changes}


class Releases(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest = Path(temp.name).resolve() / "download"
        self.raw = package()

    def reject(self, raw=None, metadata=None, version="0.3.0"):
        raw = self.raw if raw is None else raw
        metadata = release(raw, version) if metadata is None else metadata
        with patch.object(r, "_read", side_effect=[encode(metadata), raw]), self.assertRaises(ValueError):
            r.fetch(version, self.dest)
        self.assertFalse(self.dest.exists())

    def test_latest_and_pinned_fetch_use_official_urls(self):
        meta = release(self.raw)
        with patch.object(r, "_read", side_effect=[encode(meta), encode(meta), self.raw]) as read:
            self.assertEqual(r.latest(), "0.3.0")
            folder = r.fetch("0.3.0", self.dest)
        self.assertEqual([c.args[0] for c in read.call_args_list], [
            "https://api.github.com/repos/buccaneermethodology/bm-sge-harness/releases/latest",
            "https://api.github.com/repos/buccaneermethodology/bm-sge-harness/releases/tags/v0.3.0",
            "https://github.com/buccaneermethodology/bm-sge-harness/releases/download/v0.3.0/bm-sge-harness-v0.3.0.zip",
        ])
        self.assertEqual(folder, self.dest / "bm-sge-harness")
        self.assertEqual((folder / "docs/说明.md").read_text(encoding="utf-8"), "正文")
        self.assertTrue((folder / "Update.command").stat().st_mode & stat.S_IXUSR)
        self.assertFalse((folder / ".sge/sge.py").stat().st_mode & stat.S_IXUSR)
        with patch.object(r, "_read") as read, self.assertRaises(ValueError):
            r.fetch("0.3.0", self.dest)
        read.assert_not_called()

    def test_channel_and_source_are_not_inferred_from_tag_alone(self):
        for changes in (dict(draft=True), dict(prerelease=True), dict(draft=0),
                        dict(tag_name="v0.3.0-rc1"), dict(tag_name="main"),
                        dict(url="https://api.github.com/repos/other/other/releases/1"),
                        dict(html_url=f"{r.WEB}/tag/v0.3.1")):
            with self.subTest(changes=changes):
                metadata = release(self.raw, **changes)
                self.reject(metadata=metadata)
                with patch.object(r, "_read", return_value=encode(metadata)), self.assertRaises(ValueError):
                    r.latest()
        self.reject(metadata=release(self.raw, "0.3.1"))
        for version in ("v0.3.0", "0.3", "01.3.0", "../main", "0.3.0-rc1", "0.3.0?other"):
            with patch.object(r, "_read") as read, self.assertRaises(ValueError):
                r.fetch(version, self.dest)
            read.assert_not_called()

    def test_previews_only_for_pinned_old_baselines(self):
        for version in ("0.1.0", "0.2.0", "0.2.1"):
            raw = package(version)
            with self.subTest(version=version), patch.object(
                r, "_read", return_value=encode(release(raw, version))
            ) as read:
                with self.assertRaises(ValueError):
                    r.latest()
                with self.assertRaisesRegex(ValueError, "历史预览版"):
                    r.fetch(version, self.dest)
                self.assertEqual(read.call_count, 2)
        raw = package("0.1.0", files={r.MANIFEST: None, r.HASHES: None, "Update.command": None})
        with patch.dict(r.PREVIEWS, {"0.1.0": r.digest(raw)}), patch.object(
            r, "_read", side_effect=[encode(release(raw, "0.1.0")), raw]
        ):
            self.assertTrue((r.fetch("0.1.0", self.dest) / ".sge/project.json").is_file())

    def test_asset_identity_and_digest(self):
        metadata = release(self.raw)
        asset = metadata["assets"][0]
        for changes in (dict(name="different.zip"), dict(size=r.MAX_ZIP + 1),
                        dict(state="new"), dict(digest=None), dict(digest="sha256:" + "0" * 64),
                        dict(browser_download_url="https://example.org/archive.zip"),
                        dict(url="https://api.github.com/repos/other/other/releases/assets/1")):
            with self.subTest(changes=changes):
                self.reject(metadata=dict(metadata, assets=[{**asset, **changes}]))
        self.reject(metadata=dict(metadata, assets=[]))
        self.reject(metadata=dict(metadata, assets=[asset, asset]))
        self.reject(raw=self.raw[:-4], metadata=metadata)

    def test_bad_zip_and_unsafe_paths(self):
        for name in ("other/file", "/root", "bm-sge-harness/../../escape", "bm-sge-harness/.git/config",
                     "bm-sge-harness/foo\\bar", "bm-sge-harness/docs/说明.md",
                     "bm-sge-harness/DocS/text", "bm-sge-harness/docs/说明.md/unused",
                     "bm-sge-harness/.sge//file", "bm-sge-harness/a:fork"):
            with self.subTest(name=name):
                raw = package(extra=[(name, b"bad")])
                with self.assertRaises(ValueError):
                    r._unpack(raw)
                self.reject(raw=raw)
        self.reject(raw=b"not a zip")
        self.reject(raw=self.raw[:-20])
        self.reject(raw=package(mode=0o120777))
        self.reject(raw=package(mode=0o010644))
        self.reject(raw=package(compression=zipfile.ZIP_BZIP2))
        self.reject(raw=package(files={"large": b"A" * (1 << 20)}))
        with patch.object(r, "MAX_TREE", 128):
            self.reject()

    def test_project_manifest_hashes_and_command_mode(self):
        self.reject(raw=package("0.4.0"))
        self.reject(raw=package(mode=0o100644))
        self.reject(raw=package(mode=0o100777))
        for changes in ({r.MANIFEST: None}, {r.HASHES: None}, {r.HASHES: b"{}"},
                        {r.MANIFEST: b'["x", "x"]'}, {"unlisted": b"x"},
                        {"docs/说明.md": b"changed"}, {"docs/说明.md": None},
                        {".sge/project.json": b'{"version":"0.3.0","version":"0.3.0"}'}):
            with self.subTest(files=list(changes)):
                self.reject(raw=package(files=changes))

    def test_transport_size_interrupt_and_no_stable_release(self):
        with patch.object(r.urllib.request, "build_opener") as build:
            request = build.return_value.open
            response = request.return_value.__enter__.return_value
            response.status = 200
            for declared, data in ((None, b"12345"), ("10", b"1"), ("4", b"12")):
                response.headers = {"Content-Length": declared}
                response.read.return_value = data
                with self.assertRaises(ValueError):
                    r._read(r.API + "/latest", 4)
            request.side_effect = HTTPError(r.API + "/latest", 404, "Not Found", {}, None)
            with self.assertRaisesRegex(ValueError, "暂无可用正式版"):
                r.latest()
            request.side_effect = TimeoutError()
            with self.assertRaisesRegex(ValueError, "网络"):
                r.latest()
        self.assertFalse(self.dest.exists())

    def test_new_destination_only_and_write_failure_cleanup(self):
        link = self.dest.parent / "link"
        link.symlink_to(self.dest.parent, target_is_directory=True)
        with patch.object(r, "_read") as read, self.assertRaises(ValueError):
            r.fetch("0.3.0", link / "download")
        read.assert_not_called()
        with (
            patch.object(r, "_read", side_effect=[encode(release(self.raw)), self.raw]),
            patch.object(Path, "chmod", side_effect=OSError("写入失败")),
            self.assertRaisesRegex(OSError, "写入失败"),
        ):
            r.fetch("0.3.0", self.dest)
        self.assertFalse(self.dest.exists())

    def test_redirects_are_confined_to_github_asset_hosts(self):
        redirect = r._AssetRedirect()
        source = Request(release(self.raw)["assets"][0]["browser_download_url"])
        good = "https://release-assets.githubusercontent.com/example"
        self.assertEqual(redirect.redirect_request(source, None, 302, "", {}, good).full_url, good)
        for request, url in ((Request(r.API + "/latest"), good),
                             (source, "https://release-assets.githubusercontent.com.evil.invalid/file"),
                             (source, "http://release-assets.githubusercontent.com/file"),
                             (source, "https://evil.invalid@release-assets.githubusercontent.com/file"),
                             (source, "file:///tmp/unauthorized")):
            with self.subTest(url=url), self.assertRaises(ValueError):
                redirect.redirect_request(request, None, 302, "", {}, url)
