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


class BoundReader(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve()
        self.root = self.project / "阅读 副本"
        self.root.mkdir()
        self.c = fixture(self.root)
        self.c["directory"] = self.root.name
        self.c["source_paths"] = {}
        for name in self.c["requirements"]:
            file = name + ".json"
            self.c["source_paths"][name] = file
            (self.project / file).write_bytes((self.root / "源" / file).read_bytes())

    def check(self, status):
        r = reader.evaluate(self.c, root=self.root, project=self.project)
        self.assertEqual(r["status"], status, r)
        self.assertFalse(r["may_publish"])
        return r["checks"][0]["reason"]

    def test_source_to_body(self):
        self.check("pass")
        source = self.project / "规则二.json"
        copy_path = self.root / "源" / source.name
        obj = json.loads(source.read_bytes())
        obj["sections"][0]["unknown"] = "尚未复验"
        source.write_text(json.dumps(obj))
        reason = self.check("fail")
        for part in ["规则二.json", "源/规则二.json", "规则二.html"]:
            self.assertIn(part, reason)
        copy_path.write_bytes(source.read_bytes())
        self.assertIn("规则二.html", self.check("fail"))
        pages = reader.render(self.root, self.c)
        for name, raw in pages.items():
            (self.root / name).write_bytes(raw)
        self.check("pass")
        self.assertEqual(reader.render(self.root, self.c), pages)
        for name in self.c["requirements"]:
            (self.root / (name + ".html")).unlink()
        reason = self.check("fail")
        for name in self.c["requirements"]:
            self.assertIn(name + ".html", reason)

    def test_no_inferred_source(self):
        (self.project / "规则二.json").unlink()
        self.check("fail")
        del self.c["source_paths"]
        self.assertIn("未核外层源", self.check("pass"))

    def test_invalid_binding(self):
        self.assertEqual(reader.evaluate(self.c, root=self.root)["status"], "unknown")
        for value in ["../规则二.json", "阅读 副本/源/规则二.json", "规则 一.json", None]:
            self.c["source_paths"]["规则二"] = value
            self.check("fail")
        del self.c["source_paths"]["规则二"]
        self.check("fail")

    def test_title_scope(self):
        del self.c["source_paths"]
        src = self.root / "源/规则二.json"
        obj = json.loads(src.read_bytes())
        obj["sections"][0]["status"] = "已枚举，未运行"
        for title in ["仅限目录｜已枚举，未运行", "不能称为“本地全部已覆盖”", "并非全部覆盖",
                      "仅清单已覆盖，尚未执行", "“已覆盖”的说法不成立", "反例：本地全部已覆盖",
                      "未运行，不代表已通过"]:
            with self.subTest(title=title):
                src.write_text(json.dumps(dict(obj, title=title)))
                for name, raw in reader.render(self.root, self.c).items():
                    (self.root / name).write_bytes(raw)
                self.check("pass")
                body = (self.root / "规则二.html").read_text(encoding="utf-8-sig")
                for text in ["线上未验", "查看证据", "#L2", "已枚举，未运行"]:
                    self.assertIn(text, body)
        for title in ["本地全部已覆盖", "本地全部覆盖", "已枚举，全部通过", "全部已实测",
                      "未运行，但本地全部已覆盖", "误称已覆盖，实际已经全部覆盖", "覆盖率100%"]:
            with self.subTest(title=title):
                src.write_text(json.dumps(dict(obj, title=title)))
                with self.assertRaisesRegex(ValueError, "标题"):
                    reader.render(self.root, self.c)
                reason = self.check("fail")
                for text in ["规则二.html", "标题", "已枚举，未运行"]:
                    self.assertIn(text, reason)

    def test_scoped_result_still_requires_receipt(self):
        del self.c["source_paths"]
        src = self.root / "源/规则二.json"
        obj = json.loads(src.read_bytes())
        first = obj["sections"][0]
        first["status"] = "通过"
        obj["sections"].append(dict(first, heading="额外条件", status="已枚举，未运行"))
        self.c["requirements"]["规则二"]["scenarios"].append("额外条件")
        src.write_text(json.dumps(dict(obj, title="空值处理已通过，额外条件未运行")))
        for name, raw in reader.render(self.root, self.c).items():
            (self.root / name).write_bytes(raw)
        self.check("unknown")
        src.write_text(json.dumps(dict(obj, title="全部通过")))
        self.assertIn("额外条件", self.check("fail"))

    def test_current_and_history(self):
        import shutil
        from urllib.parse import quote

        old = self.project / "旧版"
        shutil.copytree(self.root, old)
        home = self.project / "README.md"
        self.c["current_entry"] = dict(path=home.name, label="当前说明")
        link = "[当前说明](" + quote(self.root.name) + "/index.html)"
        past = "[历史说明](" + quote(old.name) + "/index.html)"
        stale = past.replace("历史", "当前")
        home.write_text(link + "\n" + past + "\n")
        self.assertIn("已核现行入口", self.check("pass"))
        home.write_text(stale + "\n" + past)
        reason = self.check("fail")
        for part in ["README.md", "当前说明", "旧版/index.html", "阅读 副本/index.html"]:
            self.assertIn(part, reason)
        for value in [past, link + "\n" + stale, "~~~\n" + link + "\n~~~", "<!--" + link + "-->",
                      link.replace("index", "../index"), link.replace(".html", ".html#旧锚点")]:
            with self.subTest(value=value):
                home.write_text(value)
                self.check("fail")
        home.write_text(link + "\n" + past)
        self.check("pass")
        home.unlink()
        self.assertIn("README.md", self.check("fail"))
        home.symlink_to(self.project / "规则二.json")
        self.check("fail")
        del self.c["current_entry"]
        self.assertIn("未核外层入口", self.check("pass"))

    def test_absent_copy_and_unrelated_page(self):
        source = self.root / "源/规则二.json"
        page = self.root / "规则 一.html"
        original = page.read_bytes()
        source.unlink()
        page.unlink()
        reason = self.check("fail")
        self.assertIn(source.name, reason)
        self.assertIn(page.name, reason)
        source.write_bytes((self.project / source.name).read_bytes())
        reason = self.check("fail")
        self.assertIn(page.name, reason)
        self.assertNotIn(source.name, reason)
        page.write_bytes(original)
        self.check("pass")

    def test_claim_object(self):
        src = self.root / "源/规则二.json"
        obj = json.loads(src.read_bytes())
        obj["sections"][0]["status"] = "已枚举，未运行"
        valid = ["不能声称“本地实测已覆盖清单中的全部测试场景”", "不能声称“本地全部已覆盖”", "不能据此声称“本地全部已覆盖”",
                 "不可据此断言「本地全部已覆盖」", "仅清单已覆盖，未运行",
                 "仅已覆盖目录本身，未运行", "仅限目录｜已枚举，未运行"]
        invalid = ["本地已覆盖清单中的全部测试场景", "本地全部已覆盖清单内的测试场景",
                   "本地实测已覆盖清单中的全部测试场景", "本地实测已覆盖全部测试场景",
                   "目录已覆盖所有运行场景", "不能声称已通过，但本地全部已覆盖",
                   "仅清单已覆盖，全部测试均通过", "不能声称“已覆盖”但确实已覆盖"]
        for title in valid + invalid:
            with self.subTest(title=title):
                src.write_text(json.dumps(dict(obj, title=title)))
                if title in invalid:
                    with self.assertRaisesRegex(ValueError, "标题"):
                        reader.render(self.root, self.c)
                else:
                    self.assertIn("规则二.html", reader.render(self.root, self.c))

    def test_link_context(self):
        from urllib.parse import quote

        home = self.project / "README.md"
        self.c["current_entry"] = dict(path=home.name, label="查看当前节选")
        link = "[查看当前节选](" + quote(self.root.name) + "/index.html)"
        stale = "[查看当前节选](old/index.html)"
        history = "[历史节选](old/index.html)"
        ticks = chr(96)
        note = "注释起始符为 " + ticks + "<!--" + ticks + "。\n\n"
        sample = "\n\n~~~md\n-->\n" + link + "\n~~~"
        for text in [link.replace("](", "]<!--入口说明-->("),
                     "<pre>\n" + link + "\n</pre>", "<div>\n" + link + "\n</div>",
                     "<textarea>\n\n" + link + "\n</textarea>", "<!--\n" + link + "\n-->",
                     "用法 " + ticks + "\n" + link + "\n" + ticks,
                     "~~~md\n<!--\n~~~\n" + stale + "\n~~~md\n-->\n~~~\n" + link,
                     note + stale + sample]:
            with self.subTest(text=text):
                home.write_text(text + "\n\n" + history)
                reason = self.check("fail")
                if text == note + stale + sample:
                    self.assertIn("old/index.html", reason)
        for text in [link, note + link + sample, note.rstrip() + "\n" + link + sample, "<!--\n" + stale + "\n-->\n" + link,
                     "~~~\n" + stale + "\n~~~\n" + link, "<pre>\n" + stale + "\n</pre>\n" + link]:
            with self.subTest(text=text):
                home.write_text(text + "\n\n" + history)
                self.check("pass")

    def test_local_inventory_title(self):
        src = self.root / "源/规则二.json"
        obj = json.loads(src.read_bytes())
        obj["sections"][0]["status"] = "已枚举，未运行"
        for title in ["仅清单已覆盖，未运行", "本地仅清单已覆盖，未运行",
                      "本地｜仅清单已覆盖，未运行", "本地仅已覆盖目录本身，未执行",
                      "本地只清单本身已覆盖，未运行", "本地仅限清单已覆盖，未运行"]:
            with self.subTest(title=title):
                src.write_text(json.dumps(dict(obj, title=title)))
                (self.project / src.name).write_bytes(src.read_bytes())
                pages = reader.render(self.root, self.c)
                for name, raw in pages.items():
                    (self.root / name).write_bytes(raw)
                self.check("pass")
                body = pages["规则二.html"].decode("utf-8-sig")
                for text in [title, "已枚举，未运行", "线上未验", "#L2"]:
                    self.assertIn(text, body)
                self.assertIn(b"#s1", pages["证据-规则二-1.html"])
        for title in ["本地全部已覆盖", "本地实测已覆盖清单内所有测试场景",
                      "本地仅清单已覆盖全部测试场景", "本地仅清单已覆盖，全部通过"]:
            with self.subTest(title=title):
                src.write_text(json.dumps(dict(obj, title=title)))
                with self.assertRaisesRegex(ValueError, "标题"):
                    reader.render(self.root, self.c)
