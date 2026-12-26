"""受信适配器 v1。只在内存构造预期阅读页，不执行产品生成器。"""
import hashlib
from html import escape
from pathlib import Path
import re
from urllib.parse import quote

from .knowledge import _json


def _require(ok):
    if not ok:
        raise ValueError("知识字段、场景或阅读约束不符")


def _name(value):
    _require(isinstance(value, str) and re.fullmatch(r"[\w -]+(?:\.[\w -]+)*", value)
             and value.strip() == value and value)
    return value


def _file(root, name):
    path = root / _name(name)
    _require(path.resolve() == path and path.is_file())
    return path.read_bytes()


def _page(title, body):
    return ('<!doctype html><html><head><meta charset="utf-8"><title>' +
            escape(title) + '</title></head><body><h1>' + escape(title) +
            '</h1>' + body + '</body></html>\n').encode("utf-8-sig")


def _link(name, title, anchor=""):
    return f'<p><a href="{quote(name)}{anchor}">{escape(title)}</a></p>'


def _text(value, zh):
    _require(isinstance(value, str) and value.strip() and "\ufffd" not in value)
    if zh:
        _require(re.search(r"[一-鿿]", value))
    return escape(value)


def _section(root, name, page, section, number, zh):
    title = _text(section["heading"], zh)
    explanation = _text(section["explanation"], zh)
    status = section["status"]
    _require(status in {"通过", "待定", "失败", "已枚举，未运行"})
    prose = title + explanation
    _require(not any(s in prose for s in {"通过", "待定", "失败"} - {status}))
    _require("已覆盖" not in prose or status == "通过")
    source = section["evidence"]
    _require(Path(source).suffix.lower() in {'.txt', '.md', '.json', '.log', '.py'})
    raw = _file(root, source)
    lines = raw.decode("utf-8-sig").splitlines()
    line = section["line"]
    _require(type(line) is int and 1 <= line <= len(lines) and lines[line-1].strip())
    target = f"证据-{name}-{number}.html"
    detail = (f'<pre id="L{line}">{escape(lines[line-1])}</pre>' +
              _link(page, "返回正文", f"#s{number}") +
              f'<a download href="{quote(source)}">下载原件</a><p>SHA-256 {hashlib.sha256(raw).hexdigest()}</p>')
    body = (f'<section id="s{number}"><h2>{title}</h2><p>{explanation}</p>'
            f'<p>结论　{status}</p><p>例子　{_text(section["example"], False)}</p>'
            f'<p>未知项　{_text(section["unknown"], zh)}</p>' +
            _link(target, "查看证据", f"#L{line}") + '</section>')
    return body, target, _page("证据行", detail)


def render(root, context):
    """源/<名称>.json → 平铺的只读 HTML 投影。调用方决定是否另存。"""
    root = Path(root).resolve(strict=True)
    directory = root / "源"
    _require(directory.resolve() == directory and directory.is_dir())
    _require(context["generator"] == "reader-v1" and context["language"] in ("zh", "en"))
    zh = context["language"] == "zh"
    pages = {"index.html": _page("知识首页", _link("目录.html", "目录"))}
    index = _link("index.html", "返回首页")
    for name, spec in sorted(context["requirements"].items()):
        page = _name(name) + ".html"
        _require(name not in ("index", "目录") and not name.startswith("证据-"))
        obj = _json(_file(directory, name + ".json"))
        _require(obj["version"] == spec["version"] and spec["version"])
        _text(obj["title"], zh)
        sections = obj["sections"]
        _require(isinstance(sections, list) and sections and
                 [s["heading"] for s in sections] == spec["scenarios"])
        body = "<p>版本　" + _text(obj["version"], False) + "</p>"
        for i, section in enumerate(sections, 1):
            block, target, data = _section(root, name, page, section, i, zh)
            body += block
            pages[target] = data
        pages[page] = _page(obj["title"], body + _link("目录.html", "返回目录"))
        index += _link(page, name)
    pages["目录.html"] = _page("目录", index)
    _require(len({p.casefold() for p in pages}) == len(pages))
    return pages


def _impact(root, items):
    _require(isinstance(items, list) and items)
    for item in items:
        for field in ("reason", "owner"):
            _text(item[field], False)
        kind = item["kind"]
        _require(kind in ("知识", "仅任务", "操作说明待补", "程序测试待补", "延期"))
        if kind == "知识":
            obj = _json(_file(root / "源", _name(item["source"]) + ".json"))
            _require(item["approved"] == item["current"] and item["current"] in
                     [s["explanation"] for s in obj["sections"]])
            _text(item["observed"], False)
        else:
            _require(not item.get("approved") or item.get("current") == item["approved"])
    return [i for i, row in enumerate(items, 1) if row["kind"] not in ("知识", "仅任务")
            or row.get("observed") != row.get("current")]


def evaluate(context, *, root):
    result = dict(version=1, may_publish=False, checks=[], missing=[], drift=[], checked=[],
                  baseline="初版", uncovered=[])
    def finish(status, reason):
        result["status"] = status
        result["checks"].append(dict(id="reader", status=status, reason=reason,
            evidence=result["checked"], blocks=[] if status == "pass" else ["阅读交付"],
            next="另核实际读者和浏览器" if status == "pass" else "核实源、版本与阅读页"))
        return result

    try:
        if (type(context["version"]) is not int or context["version"] != 1
                or context["generator"] != "reader-v1" or not context["requirements"]):
            return finish("unknown", "版本、映射或受信生成器未确认")
        root = Path(root).resolve(strict=True)
        d = root / "源"
        _require(d.resolve() == d and d.is_dir())
        expected = {_name(n) + ".json" for n in context["requirements"]}
        actual = {p.name for p in d.iterdir()}
        result["uncovered"] = sorted(actual - expected)
        result["missing"] = sorted(expected - actual)
        if result["missing"]:
            return finish("fail", "缺少正式源")
        pages = render(root, context)
        result["expected"] = sorted(pages)
        for name in sorted(pages):
            if not (root / name).exists():
                result["missing"].append(name)
            elif _file(root, name) != pages[name]:
                result["drift"].append(name)
            else:
                result["checked"].append(name)
        result["pending"] = _impact(root, context["impact"])
        # 回执由受信调用者独立取得，正文自身不能证明执行结果。
        result["unconfirmed"] = []
        for name in context["requirements"]:
            raw = _file(d, name + ".json")
            for i, section in enumerate(_json(raw)["sections"], 1):
                if section["status"] in ("通过", "失败"):
                    key = name + "#" + str(i)
                    receipt = context.get("receipts", {}).get(key)
                    if receipt is None:
                        result["unconfirmed"].append(key)
                        continue
                    _require(receipt == dict(status=section["status"],
                        source=hashlib.sha256(raw).hexdigest(),
                        evidence=hashlib.sha256(_file(root, section["evidence"])).hexdigest()))
        if result["missing"] or result["drift"]:
            return finish("fail", "缺页或正文、目录、证据、锚点偏离")
        if result["uncovered"] or result["pending"] or result["unconfirmed"]:
            return finish("unknown", "存在未覆盖源或知识待处置")
        return finish("pass", "仅当前投影与映射相符")
    except (KeyError, TypeError, AttributeError, IndexError):
        return finish("unknown", "输入不完整")
    except (OSError, ValueError, RuntimeError):
        return finish("fail", "源、编码、版本、场景或知识约束不符")
