"""两份产品知识，目录、批准范围与文件互相独立。"""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import reader_checks as reader


def fixture(root):
    (root / "源").mkdir()
    (root / "原件.txt").write_bytes("背景\n空值 <拒绝> & 保留".encode())
    ctx = {"version": 1, "language": "zh", "generator": "reader-v1",
           "requirements": {}, "impact": [{"kind": "知识", "owner": "项目方",
           "reason": "批准新增拒绝条件", "approved": "空值拒绝", "observed": "空值拒绝",
           "current": "空值拒绝", "source": "规则 一"}]}
    for name in ["规则 一", "规则二"]:
        obj = {"version": "1.0", "title": "本地验证范围", "sections": [
            {"heading": "空值处理", "explanation": "空值拒绝", "example": "空字符串",
             "unknown": "线上未验", "status": "待定", "evidence": "原件.txt", "line": 2}]}
        (root / "源" / (name + ".json")).write_text(json.dumps(obj), encoding="utf8")
        ctx["requirements"][name] = {"version": "1.0", "scenarios": ["空值处理"]}
    for path, data in reader.render(root, ctx).items():
        (root / path).write_bytes(data)
    return ctx


class Reader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.c = fixture(self.root)

    def check(self, status):
        result = reader.evaluate(self.c, root=self.root)
        self.assertIs(result["may_publish"], False)
        self.assertEqual(result["status"], status, result)
        return result

    def test_two_missing(self):
        for name in self.c["requirements"]:
            (self.root / (name + ".html")).unlink()
        self.assertEqual(self.check("fail")["missing"], ["规则 一.html", "规则二.html"])

    def test_projection(self):
        self.assertEqual(self.check("pass")["baseline"], "初版")
        for name, word in [("规则 一", "空值拒绝"), ("index", "目录.html"),
                           ("目录", "规则 一.html"), ("规则 一", "#L2"),
                           ("证据-规则 一-1", "返回"), ("规则 一", "空字符串")]:
            with self.subTest(name=name, word=word):
                p = self.root / (name + ".html")
                before = p.read_bytes()
                from urllib.parse import quote
                key = (quote(word) if word.endswith(".html") else word).encode()
                self.assertIn(key, before)
                p.write_bytes(before.replace(key, b"X"))
                self.check("fail")
                p.write_bytes(before)
        self.check("pass")

    def test_unknown(self):
        (self.root / "源/new.json").write_bytes(b"{}")
        self.check("unknown")
        self.c["generator"] = None
        self.check("unknown")

    def test_language(self):
        p = self.root / "源/规则 一.json"
        obj = json.loads(p.read_bytes())
        for field, val in [("heading", "Title"), ("explanation", "已通过"),
                           ("explanation", "已覆盖"), ("explanation", "R1")]:
            changed = copy.deepcopy(obj)
            changed["sections"][0][field] = val
            self.c["requirements"]["规则 一"]["scenarios"] = [changed["sections"][0]["heading"]]
            p.write_text(json.dumps(changed))
            with self.assertRaises(ValueError):
                reader.render(self.root, self.c)
        self.c["language"] = "en"
        obj["sections"][0]["heading"] = "Title"
        self.c["requirements"]["规则 一"]["scenarios"] = ["Title"]
        p.write_text(json.dumps(obj))
        reader.render(self.root, self.c)

    def test_boundary(self):
        self.c["impact"][0]["current"] = "旧版"
        self.check("fail")
        self.c["impact"] = [{"kind": "仅任务", "owner": "开发", "reason": "重复测试"}]
        self.check("pass")
        (self.root / "原件.txt").write_bytes(b"bad\xff")
        self.check("fail")

    def test_policy(self):
        for field in ["version", "generator", "requirements", "impact"]:
            ctx = dict(self.c)
            del ctx[field]
            self.assertNotEqual(reader.evaluate(ctx, root=self.root)["status"], "pass")

    def test_links(self):
        from html.parser import HTMLParser
        from urllib.parse import quote, unquote, urlsplit

        class Links(HTMLParser):
            def __init__(self):
                super().__init__()
                self.ids = set()
                self.links = []

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if "id" in attrs:
                    self.ids.add(attrs["id"])
                if tag == "a":
                    self.links.append((attrs["href"], "download" in attrs))

        pages = {}
        for path in self.root.glob("*.html"):
            data = path.read_bytes()
            self.assertTrue(data.startswith(b'\xef\xbb\xbf<!doctype html><html><head><meta charset="utf-8">'))
            pages[path.name] = Links()
            pages[path.name].feed(data.decode("utf-8-sig"))
        for parser in pages.values():
            for href, download in parser.links:
                url = urlsplit(href)
                name = unquote(url.path, errors="strict")
                self.assertEqual(quote(name), url.path)
                self.assertFalse(url.scheme or url.netloc or url.query)
                if download:
                    self.assertEqual((self.root/name).read_bytes(), "背景\n空值 <拒绝> & 保留".encode())
                else:
                    self.assertIn(name, pages)
                    if url.fragment:
                        self.assertIn(url.fragment, pages[name].ids)
        self.assertEqual(sum(len(p.links) for p in pages.values()), 12)

    def test_versions_and_paths(self):
        p = self.root / "源/规则二.json"
        original = json.loads(p.read_bytes())
        for key, value in [("version", "2"), ("sections", []),
                           ("sections", [dict(original["sections"][0], evidence="../原件.txt")])]:
            p.write_text(json.dumps(dict(original, **{key:value})))
            self.check("fail")
        p.unlink()
        p.symlink_to(self.root / "源/规则 一.json")
        self.check("fail")

    def test_approval_and_language(self):
        self.c["impact"][0]["observed"] = "未知"
        self.check("unknown")
        self.c["impact"] = [dict(kind="仅任务", approved="拒绝", current="允许",
                                 owner="开发", reason="无变更")]
        self.check("fail")
        self.c["language"] = "invalid"
        self.check("fail")

    def test_disallowed_self_claim(self):
        p = self.root / "源/规则 一.json"
        obj = json.loads(p.read_bytes())
        obj["sections"][0]["status"] = "通过"
        p.write_text(json.dumps(obj))
        for name, data in reader.render(self.root, self.c).items():
            (self.root / name).write_bytes(data)
        self.check("unknown")
        import hashlib
        receipt = dict(status="通过", source=hashlib.sha256(p.read_bytes()).hexdigest(),
                       evidence=hashlib.sha256((self.root/"原件.txt").read_bytes()).hexdigest())
        self.c["receipts"] = {"规则 一#1": receipt}
        self.check("pass")
        receipt["status"] = "失败"
        self.check("fail")
