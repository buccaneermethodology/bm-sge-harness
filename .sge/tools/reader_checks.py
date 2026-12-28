"""受信适配器 v1。只在内存构造预期阅读页，不执行产品生成器。"""
import hashlib
from html import escape
import os
from pathlib import Path
import re
from urllib.parse import quote, unquote

from .common import safe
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


class _TitleConflict(ValueError):
    """已登记的节结论与页面首屏冲突。"""


# 只判断明确的结果断言。按分句与每处断言分别核，不能用前一句的否定消掉后一句。
_CLAIM = re.compile(
    r"已覆盖|全部覆盖|全面覆盖|全覆盖|覆盖全部|覆盖率(?:达到|为)?100[%％]|"
    r"已通过|全(?:部|数|面)通过|均通过|全部(?:已)?(?:运行|执行|实测)|已(?:运行|执行|实测)"
)
_NEGATIVE = re.compile(
    r"(?:未|没有|并非|不是|不代表|不等于|不能|不可|尚无|无法|不足以|不得|勿|误称|误报|"
    r"反例|误写|错误示例|否认|尚未|不应|不宜|不算|不表示|不意味着)"
    r"(?:据此|由此|声称|宣称|断言|称|意味着|认定|说|证明|得出|确认|达到|"
    r"本地|实测|所有|场景|都|全部|全面|已经|已|为|[:：]|[“「‘\"])*$"
)


def _check_title(name, title, sections):
    pending = [s for s in sections if s["status"] != "通过"]
    if not pending:
        return  # evaluate 仍须逐节核同版外部回执
    for clause in re.split(r"[，,。；;！!｜|、\n]", re.sub(r"[ \t]+", "", title)):
        for match in _CLAIM.finditer(clause):
            before, after = clause[:match.start()], clause[match.end():]
            if _NEGATIVE.search(before) or re.match(
                    r'^[”」’"]?(?:[？?]|的?说法(?:不成立|有误|错误|未证实)|是误报|不成立)', after):
                continue
            # 只在覆盖对象止于清单本身时保留限定。清单中的场景仍须逐节核。
            if "覆盖" in match[0]:
                # 地点修饰明确的限定语，不改变覆盖对象，也不影响其他断言的判断。
                scope = re.sub(r"^本地(?=仅|只)", "", before)
                subject = re.fullmatch(r"(?:仅|只|仅限)?(?:目录|清单|枚举)(?:本身)?", scope)
                obj = re.fullmatch(r"(?:目录|清单)(?:本身)?", after)
                if (subject and not after) or (obj and scope in ("", "仅", "只", "仅限")):
                    continue
            # 已失败也可能实际运行过。局部结论仅在命中唯一登记节名时按该节核。
            unsupported = pending
            if match[0].endswith(("运行", "执行", "实测")):
                unsupported = [s for s in pending if s["status"] == "已枚举，未运行"]
            named = [s for s in sections if s["heading"] == before]
            if match[0].startswith("已") and len(named) == 1:
                unsupported = [s for s in unsupported if s in named]
            if unsupported:
                details = "、".join(f"{s['heading']}（{s['status']}）" for s in unsupported)
                raise _TitleConflict(f"{name}.html 标题“{title}”与节结论不符 " + details)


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
        _check_title(name, obj["title"], sections)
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


def _sources(project, root, context):
    paths = context["source_paths"]
    _require(isinstance(paths, dict) and paths.keys() == context["requirements"].keys())
    issues = []
    seen = set()
    for name, relative in sorted(paths.items()):
        copy = root / "源" / (_name(name) + ".json")
        body = (root / (name + ".html")).relative_to(project).as_posix()
        try:
            source = safe(project, relative)
            _require(source.is_file() and source.suffix == ".json" and not source.is_relative_to(root))
            stat = source.stat()
            identity = (stat.st_dev, stat.st_ino)
            _require(identity not in seen)
            seen.add(identity)
            raw = source.read_bytes()
            data = _json(raw)
            _require(data.get("body_path", body) == body)
            _require(not source.samefile(copy) and raw == _file(copy.parent, copy.name))
        except (TypeError, OSError, ValueError, RuntimeError):
            issues.append(f"外层源缺失、映射错误或未同步 {relative} → {copy.relative_to(project)} → {body}")
    return issues


def _entry_lines(text):
    """保留原行边界。先识别所在块，块内的注释、围栏或示例均不改变外部语境。"""
    end = None
    paragraph = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") + [""]:
        if end is not None:
            if end.search(line):
                end = None
            continue

        fence = re.match(r" {0,3}(`{3,}(?!`)(?=[^`]*$)|~{3,})", line)
        html = re.match(r" {0,3}<(!--|\?|!\[CDATA\[|![A-Z]|/?[a-zA-Z][\w-]*(?=[\s/>]|$))", line)
        if fence or html or not line.strip(" \t"):
            # 反引号代码可跨行。段内有不明确的跨行语境时，不能凭单行外形证明链接。
            if paragraph:
                # 同行配对的行内代码只影响本行，不能把其中的 <!-- 当成注释起点。
                prose = (re.sub(r"(?<!`)`[^`]+`(?!`)", "", part) for part in paragraph)
                plain = not any("`" in part or "<" in part for part in prose)
                for part in paragraph:
                    yield part, plain
                paragraph.clear()
        if fence:
            run = fence[1]
            end = re.compile(r"^ {0,3}" + run[0] + "{" + str(len(run)) + r",}[ \t]*$")
        elif html:
            tag = html[1].lower()
            if tag in ("pre", "script", "style", "textarea"):
                close = re.compile("</" + tag + ">", re.I)
            elif tag.startswith(("!", "?")):
                stop = {"!--": "-->", "?": "?>", "![cdata[": "]]>"}.get(tag, ">")
                close = re.compile(re.escape(stop))
            else:
                # 普通 HTML 块到空行结束，不将内部 Markdown 示例当成导航。
                close = re.compile(r"^[ \t]*$")
            if not close.search(line):
                end = close
        elif line.strip(" \t"):
            paragraph.append(line)


def _entry(project, root, binding):
    """宿主指定独占一行的 Markdown 入口，历史链接另用标签。"""
    path = safe(project, binding["path"])
    label = binding["label"]
    _require(path.suffix == ".md" and isinstance(label, str) and label.strip()
             and not re.search(r"[\[\]\r\n]", label))
    expected = os.path.relpath(root / "index.html", path.parent)
    prefix = f"{path.relative_to(project)} [{label}] 应指向 {expected}"
    if not path.is_file():
        return [prefix + "，缺少入口文件"]
    text = path.read_bytes().decode("utf-8-sig")
    marker = "[" + label + "]"
    # 不删除或拼接注释两侧的字符，链接必须在原行中连续存在。
    links = []
    pattern = re.compile(r" {0,3}" + re.escape(marker) + r"\(([^()\s]+)\)[ \t]*")
    for line, plain in _entry_lines(text):
        if marker in line:
            match = pattern.fullmatch(line) if plain else None
            links.append(match[1] if match else None)
    if len(links) != 1 or not links[0]:
        return [prefix + "，未找到唯一独立行链接"]
    target = links[0]
    if target != quote(expected):
        return [prefix + "，实际指向 " + unquote(target, errors="strict")]
    return []


def evaluate(context, *, root, project=None):
    result = dict(version=1, may_publish=False, checks=[], missing=[], drift=[], checked=[],
                  baseline="初版", uncovered=[], bindings=[], issues=[])
    def finish(status, reason):
        details = list(result["issues"])
        for key, label in (("missing", "缺少"), ("drift", "不一致")):
            if result[key]:
                details.append(label + " " + "、".join(result[key]))
        if details:
            status = "fail"
            reason = "；".join([reason, *details])
        result["status"] = status
        result["checks"].append(dict(id="reader", status=status, reason=reason,
            bindings=result["bindings"], issues=details,
            evidence=result["checked"], blocks=[] if status == "pass" else ["阅读交付"],
            next="另核实际读者和浏览器" if status == "pass" else "核实源、版本与阅读页"))
        return result

    try:
        if (type(context["version"]) is not int or context["version"] != 1
                or context["generator"] != "reader-v1" or not context["requirements"]):
            return finish("unknown", "版本、映射或受信生成器未确认")
        root = Path(root).resolve(strict=True)
        d = root / "源"
        _require(d.resolve() == d and (not d.exists() or d.is_dir()))
        expected = {_name(n) + ".json" for n in context["requirements"]}
        actual = {p.name for p in d.iterdir()} if d.is_dir() else set()
        result["uncovered"] = sorted(actual - expected)
        result["missing"] = sorted(expected - actual)
        if "source_paths" in context or "current_entry" in context:
            if project is None:
                return finish("unknown", "核对外层绑定需要项目根")
            project = Path(project).resolve(strict=True)
            _require(safe(project, context["directory"]) == root)
        if "current_entry" in context:
            result["issues"].extend(_entry(project, root, context["current_entry"]))
            result["bindings"].append("现行入口")
        if "source_paths" in context:
            result["issues"].extend(_sources(project, root, context))
            result["bindings"].append("外层源")
        if result["missing"]:
            # 源不全时不能重建内容，仍能由独立登记的名称和场景列出应有文件。
            names = {"index.html", "目录.html"}
            for name, spec in context["requirements"].items():
                names.add(name + ".html")
                names.update(f"证据-{name}-{i}.html" for i, _ in enumerate(spec["scenarios"], 1))
            result["expected"] = sorted(names)
            result["missing"].extend(n for n in result["expected"] if not (root / n).is_file())
            return finish("fail", "缺少阅读源，正文仅查缺页")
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
        if result["issues"]:
            return finish("fail", "阅读绑定不符")
        scope = "已核对指定外层源" if "外层源" in result["bindings"] else "仅核副本，未核外层源"
        entry = "已核现行入口" if "现行入口" in result["bindings"] else "未核外层入口"
        return finish("pass", f"阅读目录内部一致，{scope}，{entry}")
    except _TitleConflict as exc:
        return finish("fail", str(exc))
    except (KeyError, TypeError, AttributeError, IndexError):
        return finish("unknown", "输入不完整")
    except (OSError, ValueError, RuntimeError):
        return finish("fail", "源、编码、版本、场景或知识约束不符")
