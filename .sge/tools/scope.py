"""从委托原件到独立可失败的断言。受信宿主提供原件和身份，候选只提供观察。"""
import html
import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

from . import changes
from .common import digest, encoded, load, require, safe
from .verification import pin, policy, tree_id

METHODS = {"static", "mock", "local_runtime", "real_runtime", "approved_equivalent"}
LAYERS = {"local", "task", "business", "release"}
KEY = re.compile(r"[\w.-]{1,100}")
SHA = re.compile("[a-f0-9]{64}")


def instant(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    require(t.tzinfo == timezone.utc, "scope_utc_required")
    return t


def fields(obj, names):
    for name in names.split():
        require(isinstance(obj.get(name), str) and obj[name].strip(), "scope_field: " + name)


def keys(seq):
    require(isinstance(seq, list) and all(KEY.fullmatch(k) for k in seq)
            and len(set(seq)) == len(seq), "invalid_or_duplicate_reference")
    return set(seq)


def index(seq):
    keys([r["id"] for r in seq])
    return {r["id"]: r for r in seq}


# Python 的 \b 把中文和拉丁字母同时看作单词，不能用它判断文件扩展名的结尾。
SOURCE = re.compile(
    r"\.(?:pdf|docx?|xlsx?|pptx?|od[ts]|rtf|csv|md|txt)(?![a-z0-9_])|"
    r"附件|附图|随附|见图|需求书|需求文档|所附|附带的?文件|"
    r"(?:上传|提供|发来|发给你|发你|给出)的?(?:那份|这份)?(?:文件|文档|材料|表格|图片)|"
    r"(?:按(?!钮)|根据|参考|参照|依据|见|对照|依照|遵循)[^,;。\n]{0,16}(?:文档|规格|清单|原图|说明书|文件中的要求)|"
    r"(?:《[^》\n]+》|文件|文档|材料|说明书|清单|表格)(?:中|里|内|所)(?:的|描述|列|写|提|规定|要求)|"
    r"(?<![a-z0-9_])pdf(?![a-z0-9_])|\b(?:attached|attachments?|specification|"
    r"(?:provided|uploaded|enclosed|supplied|linked) (?:files?|documents?|brief|sheets?|images?))\b",
    re.I)
# 先找独立义务，再看各自的动作或并列结构。角色称呼本身不算义务。
MODAL = re.compile(
    r"看不到|看不见|无法|无权|不(?:允许|可以|可|能|应当?|得|准)|禁止|"
    r"必须|应当|应能|可以|只允许|仅能|只能|允许|既要|也要|"
    r"\b(?:cannot|can['’]t|may not|must(?: not)?|should(?: not)?|"
    r"do(?:es)? not|unable to|not allowed to|forbidden to)\b", re.I)
COORDINATED = re.compile(
    r"(?:只读|权限|分别|支持|实现)[^。\n]{1,50}(?:、|以及|并且|同时|且不得|和禁止)|"
    r"(?:只读|权限)[^。\n]{0,30}(?:与|和|及|或)|"
    r"(?:confirm|allow|deny|read.only)[^.\n]{0,50}(?: and | or |,)", re.I)
JOIN = re.compile(r"[,;、]|以及|并且|同时|或|与|和|且|也|又|\b(?:and|or|nor)\b", re.I)
# 并列描述也可以没有情态词，例如两个分别控制可见性和可操作性的动作。
CONTROL = re.compile(r"隐藏|显示|禁用|启用|开启|关闭|屏蔽|限制|允许|"
                     r"\b(?:hide|show|disable|enable|block|allow|deny)\b", re.I)
# 只识别完整的展示操作。引号标出值，不能把周围未解析的指令一起略过。
DISPLAY = re.compile(
    r"按钮|标题|标签|文案|文字|字样|提示|文件名示例|名称|名|"
    r"\b(?:button|caption|label|title|placeholder)\b", re.I)
QUOTED = re.compile(r'''“[^”\n]+”|‘[^’\n]+’|「[^」\n]+」|"[^"\n]+"|'[^'\n]+'|`[^`\n]+`''')
INSTRUCTION = re.compile(
    r"实现|落实|依据|参考|按(?!钮)照?|根据|遵循|对照|参照|执行|详见|核验|"
    r"\b(?:implement|follow|apply|according to|as described in|refer to)\b", re.I)
NEGATED = re.compile(
    r"(?:无需|不必|不用|不要|不需要|不再|不)(?:参考|涉及|依据|按|使用|读取|查看|看|适用|处理|阅读)|"
    r"(?:没有|无|未提供|不要求)(?:任何)?(?=附件|附图|随附|需求书)|"
    r"\b(?:no|without|(?<!not )ignore|do not (?:use|consult|read))\s+(?:the\s+)?", re.I)
EXAMPLE = re.compile(
    r"^\s*(?:示例|举例|例如|example|e\.g\.)\s*[:“]|仅供(?:举例|示例|参考)|(?:仅|只)(?:作|是|为)?(?:举例|示例|例子)|"
    r"\b(?:just an example|example only|for illustration only)\b", re.I)


# 纯展示的三个构件：被改的界面元素、改动动作和字面值。
# 这些符号只在下方生成的语法序列中使用，未经识别的片段不能充当构件。
EDIT = re.compile(
    r"改为|改成|替换为|换成|更名为|重命名为?|改名为?|修改|调整|变更|修复|修正|显示|改|→|->|"
    r"\b(?:rename|change|replace|set|fix|display)\b", re.I)
SURFACE = re.compile(r"错别字|错字|标点|空格|颜色|字体|字号|大小写|文本|二字|\btypo\b",re.I)
LINK = re.compile(r"请|仅|只|将|把|的|上|中|里|在|从|由|为|:|\s+|\b(?:please|only|the|of|on|from|to|with)\b", re.I)
PARTS = ((QUOTED,"Q"), (DISPLAY,"N"), (SURFACE,"S"), (EDIT,"V"), (LINK,""))
BINDING = re.compile(
    r"(?:中|里|内|所)(?:描述|规定|列|写|提|要求)|规定|要求|规则|约束|第\s*\d+\s*页|"
    r"\b(?:requirements?|rules?|described|specified|instructions?)\b", re.I)
CLAUSE = re.compile(r"[,;。!?\n·]|\.(?=\s|$)")


# 无引号时须同时具有明示的界面字段、旧值边界、替换关系和新值。
RENAME = re.compile(
    r"(?:请|只|仅|将|把)*(?:按钮|标题|标签|文案|提示)(?:名称|标题|文字|文本|名)?"
    r"(?:从|由|改名:)\s*(?P<old>[^\W\d_]+?)\s*"
    r"(?:→|->|改为|改成|换成|(?:调整|变更|替换|更名)为)\s*(?P<new>[^\W\d_]+)")


def display_only(part):
    """完整匹配文字替换或界面展示修订。任一多余的指令或引用均留给正式判定。"""
    if SOURCE.search(part) and (INSTRUCTION.search(part) or BINDING.search(part)):
        return False
    tokens = []
    values = []
    pos = 0
    while pos < len(part):
        for pattern, kind in PARTS:
            token = pattern.match(part,pos)
            if token:
                if kind:
                    tokens.append(kind)
                if kind == "Q":
                    values.append(token.group()[1:-1])
                pos = token.end()
                break
        else:
            rename = RENAME.fullmatch(part.strip())
            return bool(rename and not SEPARATORS.search(rename["new"]) and not multiple(part))
    shape = "".join(tokens)
    if not values:
        return False
    # 两个带引号的字面值直接替换。目标如果像多项义务，不推定为展示。
    if shape in ("QVQ","VQQ"):
        return not multiple(values[-1])
    return ("N" in shape and ("S" in shape or "V" in shape)
            and len(values) <= 2 and shape.count("V") <= 2)


# 交付物的存在性检查、写入目的地或单处校对不等同于引用该文件中的要求。
# 整段只能包含一条此类操作，另一个来源或后续动作仍然需要核查。
TEXT_PATH = r"[\w./\\-]+\.(?:md|csv|txt)"
ARTIFACT = re.compile(
    rf"(?:(?:正文|产物|交付物|文件|报告|输出)\s*{TEXT_PATH}\s*(?:可读|存在|非空)|"
    rf"(?:请|将|把)*(?:结果|报告|内容|正文|文件)?\s*(?:保存|写入|输出到|导出为|save to)(?:为|到)?\s*{TEXT_PATH}|"
    rf"(?:请)?(?:修改|修正|修订|修复|更正|调整)\s*{TEXT_PATH}\s*(?:中)?的?(?:错字|错别字|标点|空格))", re.I)


def references(part):
    """排除仅明确否定或举例的来源。多个来源逐个判断。"""
    if (ARTIFACT.fullmatch(part.strip()) and not INSTRUCTION.search(part)
            and not BINDING.search(part) and len(SOURCE.findall(part)) == 1):
        return False
    for number, match in enumerate(SOURCE.finditer(part)):
        before = part[:match.start()]
        negative = NEGATED.search(part)
        if (negative and negative.end() <= match.start()
                and (number == 0 or not re.search(r"但|仍|并|另|\bbut\b", before[negative.end():], re.I))
                and not INSTRUCTION.search(before[negative.end():])
                and not re.search(r"以外|之外|中的要求仍",part[match.end():])):
            continue
        if (EXAMPLE.search(part) and not INSTRUCTION.search(EXAMPLE.sub("",part))
                and not re.search(r"另|但是|仍须|仍要|\bbut\b", part, re.I)):
            continue
        return True
    return False


# 先在字面值之外找并列的动作。只统计有谓语的分段，不能把背景长度、
# 引号里的并列文字或同一个“禁止显示”当成两项。句号也不结束义务的累计。
SEPARATORS = re.compile(CLAUSE.pattern + r"|、|并且?|同时|以及|另需|还要|且|\b(?:and|also|then)\b", re.I)


def coordinated_actions(text):
    masked = QUOTED.sub("“值”", text)
    # 明确追加在展示变更前后的要求可用未知动词，不依赖操作词表。
    # 引号内的连接词已经遮蔽，单一名称不会被拆开。
    joined = re.split(r"并且?|同时|以及|另需|还要|\b(?:and|also|then)\b", masked, flags=re.I)
    clauses = [c.strip(" ,;。、\n") for c in joined if c.strip(" ,;。、\n")]
    if len(clauses) > 1 and any(display_only(c) for c in clauses):
        return True
    found = False
    for clause in SEPARATORS.split(masked):
        part = clause.strip()
        if not part:
            continue
        if not (CONTROL.search(part) or MODAL.search(part) or EDIT.search(part)):
            continue
        if found:
            return True
        found = True
    return False


def multiple(text):
    if COORDINATED.search(text):
        return True
    controls = CONTROL.finditer(text)
    if next(controls, None) and next(controls, None):
        return True
    markers = MODAL.finditer(text)
    first = next(markers, None)
    if not first:
        return False
    # 复合约束也可由动作加限制组成，不能把单个“禁止显示”拆成两项。
    if CONTROL.search(text[:first.start()]) and JOIN.search(text[:first.start()]):
        return True
    if next(markers, None):
        return True
    # 同一操作限制可以支配多项。分隔符前后都应有内容。
    return len([item for item in JOIN.split(text[first.end():].split("。")[0]) if item.strip()]) > 1


def _original_signal(*texts):
    """按字段核对，保留用户原字节。只消去完整的展示操作，不能屏蔽同句其他指令。"""
    for raw in texts:
        if not raw:
            continue
        text = unicodedata.normalize("NFKC", html.unescape(raw)).replace("\u200b","")
        if coordinated_actions(text):
            return True
        if display_only(text.rstrip(".。! ")):
            continue
        if multiple(text):
            return True
        for part in CLAUSE.split(text):
            if references(part) and not display_only(part):
                return True
    return False


# 先保护成对的字面值，再按引号外的标点分句。示例只可充当
# 完整改名之外的背景，不能把“另在帮助区显示示例”当作背景。
_BACKGROUND = re.compile(r"(?:显示|展示|文案|提示|文字)?(?:示例|举例|例如)\s*:\s*“值”")
_REPLACEMENT = re.compile(
    r"(?:请|仅|只|将|把|修改|调整|更改)*(?:按钮|标题|标签|文案|提示|文字|文本|字样|名称|的|\s)*"
    r"(?:从|由)?\s*“值”\s*(?:调整为|变更为|更名为|改成|改为|换成|替换为|重命名为|->|→)\s*“值”")
_SET_TEXT = re.compile(
    r"(?:请|仅|只|将|把)*(?:按钮|标题|标签|文案|提示|文字|文本|字样|名称|的|\s)+"
    r"(?:设置为|设为|改为|改成|调整为|替换为|换成|显示为|更名为|改成了)\s*“值”")


def _display_scope_v2(raw):
    text = unicodedata.normalize("NFKC", html.unescape(raw)).replace("\u200b", "")
    masked = QUOTED.sub("“值”", text)
    parts = [p.strip() for p in CLAUSE.split(masked) if p.strip()]

    # 裸标题的终点不能越过独立指令或把真实附件名遮掉。
    def bare_title(part):
        rename = RENAME.fullmatch(part)
        return (rename and display_only(part) and not re.search(
            r"另|并|严禁|不许|禁止|不得|不准|还需|还要|同时|然后|请按|执行|落实",
            rename["new"]))

    edits = [p for p in parts if _REPLACEMENT.fullmatch(p) or _SET_TEXT.fullmatch(p)
             or bare_title(p)]
    if edits:
        return len(edits) != 1 or any(
            p != edits[0] and not _BACKGROUND.fullmatch(p) for p in parts)
    if EDIT.search(masked) and re.search(
            r"“值”\s*(?:另|并|且|再|还|不许|严禁|不得|禁止|随后|同时|以及|然后|、)", masked):
        return True
    # 不完整引文、多个不明动作及额外句子都不能由局部文案证据免验。
    if EDIT.search(masked) and (DISPLAY.search(masked) or "“值”" in masked):
        if re.search(r"“值”\s*(?:改为|改成|替换为|换成|变更为|更名为)\s*“值”", masked):
            # 明确改名以外还有未解释文本。不能依赖有限动词表。
            return True
        if re.search(r'[“”「」‘’"\x60]', masked.replace("“值”", "")):
            return True
        if re.search("标题|按钮|标签|提示|文案|文字|字样|更名|改名", masked):
            if len(parts) > 1 or re.search(
                r"不许|不准|禁止|不允许|不得|不可以|不应|严禁|另需|还要|并|同时|以及|然后", masked):
                return True
    return _original_signal(raw)


def _signal_v2(*texts):
    fields = [raw for raw in texts if raw]
    if any(_display_scope_v2(raw) for raw in fields):
        return True
    # 分字段提交时，单独一条禁令不能被另一栏完整的文案覆盖。
    visible = [QUOTED.sub("“值”", raw) for raw in fields]
    return (any(EDIT.search(t) and (DISPLAY.search(t) or _REPLACEMENT.fullmatch(t)) for t in visible)
            and any(re.search(r"不许|不准|禁止|不允许|不得|不可以|严禁|另需|另须|还要", t)
                    for t in visible))


# 完整的界面操作与上下文分开解析。引用的正文只屏蔽一次，
# 不把目标字段及其余验收条件并入引文。
_UI_FIELD = r"(?:工具栏|菜单栏|界面|面板|页面)?(?:按钮|标题|标签|文案|提示|文字|文本|字样|名称)(?:的|按钮|标题|标签|文案|提示|文字|文本|字样|名称)*"
_UI_EDIT = re.compile(
    rf"(?:请|仅|只|只需|实际|将|把|需要|修改|更改)*{_UI_FIELD}"
    r"(?:(?:从|由)?“值”)?(?:设置为|设为|改为|改成|变更为|调整为|更名为|改名为|替换为|换成|写成|写为|显示为|修改为|→|->)“值”")
_EXPLANATION = re.compile(
    r"(?:(?:供|仅供|为|便于|帮助)?(?:读者)?(?:理解|说明|了解)?(?:背景|语境)?"
    r"(?:用|的|仅作|仅供|作为)?(?:显示|展示|背景|文案|文字)?(?:示例|举例|例如|例子):?"
    r"|附(?:一条|一个)?(?:示例|例子)(?:仅供|便于|用于)(?:理解|说明)(?:背景)?:?)“值”")
_PROOFREAD = re.compile(
    rf"(?:请)?(?:修改|修正|修订|修复|更正|调整)\s*{TEXT_PATH}\s*(?:中|里)?的?"
    r"\s*(?:一|1)\s*处(?:错字|错别字|标点|空格)[。.!]?",re.I)
_OTHER_ACTION = re.compile(
    r"拒绝|不许|不准|禁止|不允许|不得|不可以|严禁|不再允许|禁用|启用|关闭|限制|屏蔽|"
    r"停用|阻止|不让|不让其|不支持|不提供|不可|不能|不应|无法|另需|另须|还要|必须")


def _masked(raw):
    text = unicodedata.normalize("NFKC", html.unescape(raw)).strip()
    return re.sub(r"\s+", "", QUOTED.sub("“值”", text))


def literal_edit(raw):
    """仅用于明确的新输入字段。返回正证，不以未检出风险推断纯展示。"""
    return bool(_UI_EDIT.fullmatch(_masked(raw).rstrip("。.!")))


def _display_scope(raw):
    text = unicodedata.normalize("NFKC", html.unescape(raw)).strip()
    if (_PROOFREAD.fullmatch(text) and len(SOURCE.findall(text)) == 1
            and not INSTRUCTION.search(text) and not BINDING.search(text)):
        return False
    masked = _masked(raw)
    parts = [part for part in CLAUSE.split(masked) if part]
    edits = [part for part in parts if _UI_EDIT.fullmatch(part) or _REPLACEMENT.fullmatch(part)]
    if edits:
        rest = [part for part in parts if part != edits[0]]
        return (len(edits) != 1 or
                any(not (_EXPLANATION.fullmatch(part) or _BACKGROUND.fullmatch(part)
                         or re.fullmatch(r"(?:以上|本次|实际)(?:仅|只)(?:改|修改)(?:标题|文字|文案)",part))
                    for part in rest))
    # 裸值也可能紧跟第二个动作。不能回落到旧版贪婪的标题匹配。
    for part in parts:
        rename = RENAME.fullmatch(part)
        if rename and (_OTHER_ACTION.search(rename["new"]) or
                       re.search(r"另|并|同时|然后|再将|随后|落实|执行",rename["new"])):
            return True
    return _display_scope_v2(raw)


def _signal_v3(*texts):
    fields = [raw for raw in texts if raw]
    if any(_display_scope(raw) for raw in fields):
        return True
    masked = [_masked(raw) for raw in fields]
    display = any(_UI_EDIT.search(t) or _REPLACEMENT.search(t) or
                  (EDIT.search(t) and DISPLAY.search(t)) for t in masked)
    return display and any(_OTHER_ACTION.search(t) for t in masked)


# 新记录用完整字段识别背景组，旧事件仍用冻结时的读法。
_FIELD_EDIT = re.compile(_UI_EDIT.pattern.replace(_UI_FIELD,
    "(?P<field>" + _UI_FIELD.replace("工具栏|", "工具栏|工具条|") + ")"))
_EXAMPLE = re.compile(
    r"(?:(?:给|供|面向)(?:开发者|读者|开发人员|维护者)的?)?"
    r"(?:背景材料|背景说明|说明|背景|语境)(?:里|中)?"
    r"(?:举例|举了?(?:一)?个例子|示例|例如)(?:说|为)?:?“值”")
_PURPOSE = re.compile(
    r"(?:(?:仅|只)?(?:用来|用于|供|便于)(?:解释|理解|说明)(?:环境|背景|语境)"
    r"|(?:页面|界面)(?:无需|不必)(?:额外|另外|再)展示(?:该例|此例|示例)?)")
_READBACK = re.compile(
    r"(?:只|仅)?(?:在本地|本地)?(?:逐字)?(?:核对|检查|读回|验证|核验)"
    r"(?P<field>[^，。；]{1,28}?)(?:的)?(?:显示字面值|显示文字|显示值|字面值|内容|文字|文案)?[。.!]?")
_APPLY = re.compile(
    r"(?:按(?!钮)|依照|依据|遵循|采纳|落实|执行|实施|遵照|依此|照此|照办|应用|实现|启用|另在|同时在|还需展示|另行展示)")
_POINTER = re.compile(r"文件|规定|上述|上文|前述|该例|此例|示例|要求|附件|条款|规则|约定|文档|其中|照办|依此|照此")


def _editing_field(raw):
    m = _FIELD_EDIT.fullmatch(_masked(raw).rstrip("。.!"))
    return m["field"] if m else None


def same_readback(label, check):
    field = _editing_field(label)
    m = _READBACK.fullmatch(check.strip())
    if not field or not m:
        return False
    target = m["field"].replace("当前", "").removesuffix("的")
    # “当前显示文字”在唯一控件上下文中可以指向该控件的提示。
    if field == target or field.removesuffix("文字") == target or (
            field.endswith("提示") and target == field + "文案"):
        return True
    return (target in ("工具栏", "工具条", "按钮", "菜单栏")
            and "当前显示文字" in check and field == target + "提示文字")


def _framed_edit(raw):
    parts = [x for x in CLAUSE.split(_masked(raw)) if x]
    edits = [i for i,x in enumerate(parts) if _FIELD_EDIT.fullmatch(x) or _REPLACEMENT.fullmatch(x)]
    if len(edits) != 1:
        return None
    idx = edits[0]
    for group in (parts[:idx], parts[idx+1:]):
        if not group:
            continue
        if len(group) == 2 and _PURPOSE.fullmatch(group[1]) and (
                _EXAMPLE.fullmatch(group[0]) or _EXPLANATION.fullmatch(group[0])):
            continue
        if len(group) == 1 and _EXAMPLE.fullmatch(group[0]):
            continue
        return None
    return parts[idx]


def signal(*texts):
    fields = [t for t in texts if t]
    visible = [_masked(t) for t in fields]
    framed = [_framed_edit(t) for t in fields]
    local = any(framed) or any(_PROOFREAD.fullmatch(t.strip()) for t in fields)
    if local:
        for raw, masked, edit in zip(fields, visible, framed):
            if edit or _PROOFREAD.fullmatch(raw.strip()):
                continue
            if (_APPLY.search(masked) and _POINTER.search(masked)) or re.search(
                    r"(?:另|还|同时|再|第二处).{0,24}(?:展示|显示|呈现|粘贴|复制)", masked):
                return True
    if any(framed) and any(_OTHER_ACTION.search(t) for t in visible):
        return True
    return _signal_v3(*(raw for raw, edit in zip(fields, framed) if not edit))


def _amended_scope(event):
    # 未标注版本的历史追加保持旧读法，不能因新版识别示例而解除旧待验。
    version = event["verification"].get("display_scope", 1)
    require(version in (1, 2, 3, 4), "unknown_display_scope_version")
    check = {1: _original_signal, 2: _signal_v2, 3: _signal_v3, 4: signal}[version]
    return check(event.get("accept"), event["source"], event.get("original"))


def guidance(cmd, args, result):
    """给执行者的操作提示，不改变已绑定的判断或授权。"""
    if result.get("status") == "compared_only":
        return "请求与索引中的分项相符，尚未生效，原范围未变。执行者逐版同步并核对有效分项，缺核验保持在办。"
    if cmd in ("amend", "trace"):
        return "关键变更后反查原话，逐句核对每个独立行为的输入、版本、反例和受影响证据。"
    if cmd in ("record", "finish"):
        return "验收前反查完整原话，逐项核实输入、预期、反例和证据。局部通过不能覆盖其他行为。"
    required = (signal(args.goal) if cmd == "route" else
                (result.get("boundary") or {}).get("mode") == "unknown")
    return ("逐句核对原意，每个独立行为分别准备输入、预期和反例。"
            + ("核对原件，缺证保留进行中。" if required else "确认全文只有一个行为才用单条记录。"))


def host(root, sid):
    name = os.getenv("SGE_SCOPE_LEDGER")
    if not name:
        return {}, None
    path = Path(name)
    require(path.is_absolute() and path.resolve() == path and path.is_file()
            and path.stat().st_nlink == 1 and root not in path.parents
            and Path(__file__).resolve().parents[2] not in path.parents, "external_scope_ledger_required")
    data = load(path)
    require(data["version"] == 2 and data["tree"] == tree_id(root),
            "scope_wrong_tree: 受信宿主需核对索引版本 2 与当前工作目录身份，禁止借用其他目录回执")
    # 同一宿主可同时管理旧任务和新任务。已绑定任务丢条目时 context 会明确失效。
    return data["tasks"].get(sid,{}), path.parent


def request(rec):
    return pin([rec["id"], rec["goal"], rec["plan"]["criteria"], rec["plan"]["source"]])


def checked_scope(doc, rec, parents):
    """强制双向覆盖，逐项绑定相关页段、版本、上下文与依赖。"""
    require(doc["task_id"] == rec["id"] and type(doc["revision"]) is int and doc["revision"] > 0
            and doc["mode"] in ("full","local_only","unknown")
            and isinstance(doc["limits"],list) and all(isinstance(t,str) for t in doc["limits"]),
            "scope_header")
    fields(doc,"mode_basis owner")
    sources, segments, assertions = map(index, (doc["sources"],doc["segments"],doc["requirements"]))
    require(keys(doc["source_ids"]) == set(sources) and len([s for s in sources.values()
            if s["kind"] == "user_goal"]) == 1, "scope_origin_required")
    for s in sources.values():
        fields(s,"issuer thread turn at ref locator sha verified_by verification_ref")
        instant(s["at"])
        require(s["kind"] in ("user_goal","attachment","decision") and SHA.fullmatch(s["sha"])
                and not Path(s["ref"]).is_absolute() and ".." not in Path(s["ref"]).parts
                and ((s["kind"] == "user_goal" and s["parent_id"] is None) or
                     (s["kind"] != "user_goal" and sources[s["parent_id"]]["kind"] == "user_goal"))
                and any(q["source_id"] == s["id"] for q in segments.values()), "scope_source")
    require(sources[segments[doc["mode_basis"]]["source_id"]]["kind"] in ("user_goal","decision"),
            "scope_basis")
    for k, seg in segments.items():
        fields(seg,"reason locator")
        d = seg["disposition"]
        ids = keys(seg["assertion_ids"])
        require(seg["source_sha"] == sources[seg["source_id"]]["sha"] and
                d in ("required","optional","context","unresolved","excluded")
                and (ids if d == "required" else not ids)
                and ids == {a for a,r in assertions.items() if k in r["segment_ids"]},
                "segment_unmapped: "+k)
        if d == "excluded":
            require(sources[seg["decision_id"]]["kind"] == "decision", "exclusion_authority")
    bindings = {}
    visiting = set()

    def bind(k):
        if k in bindings:
            return bindings[k]
        require(k not in visiting and k in assertions, "scope_dependency: "+k)
        visiting.add(k)
        a = assertions[k]
        fields(a,"scenario actor precondition input_ref expected negative owner")
        loc = keys(a["segment_ids"])
        layers = keys(a["required_for"])
        methods = keys(a["methods_allowed"])
        require(loc and loc <= segments.keys() and a["parent_id"] in parents and
                a["parent_id"].startswith(("R","P-","M","F")) and methods and methods <= METHODS
                and layers and layers <= LAYERS and a["independence"] in ("required","optional","none"),
                "invalid_assertion: "+k)
        if "business" in layers and "task" in layers:
            require(methods <= {"real_runtime","approved_equivalent"}, "business_method: "+k)
        deps = {i:bind(i) for i in sorted(keys(a["depends_on"]))}
        facts = [[i, segments[i]["source_id"],segments[i]["source_sha"],segments[i]["locator"]]
                 for i in sorted(loc)]
        bindings[k] = pin([rec["id"],k,facts,a,deps])
        visiting.remove(k)
        return bindings[k]

    for k in assertions:
        bind(k)
    return bindings


def intake(root, rec, parents, *original):
    ledger, _ = host(root, rec["id"])
    if os.getenv("SGE_SCOPE_LEDGER"):
        require(ledger,"scope_request_missing: "+rec["id"])
    if ledger:
        require(ledger["request"] == request(rec), "scope_request_mismatch")
        doc = ledger.get("scope")
        if doc:
            checked_scope(doc,rec,parents)
            require(doc["revision"] == 1 and doc["previous"] is None and not doc.get("decision"), "scope_first_revision")
            return doc
    packet = (rec["plan"].get("predecessor") or {}).get("packet", {})
    strict = ledger or packet.get("trace_required") or signal(rec["goal"], rec["plan"]["source"],
                            *original, *rec["plan"]["criteria"])
    return dict(task_id=rec["id"], inline=not strict, revision=0, previous=None,
                origin=request(rec), mode="unknown" if strict else "full", owner=rec["builder"])


def initialize(root, rec, parents, *original):
    doc = intake(root,rec,parents,*original)
    rec.update(scope_version=2,scope_root=pin(doc),intent=doc)
    rec["plan"]["version"] = 2


def current_scope(rec, events):
    doc = rec["intent"]
    for e in events:
        if e.get("revision"):
            doc = e["revision"]
    return doc


def revision(old, new, rec, parents):
    require(new["previous"] == (pin(old) if old["revision"] else None) and new["revision"] == old["revision"]+1,
            "scope_revision_conflict")
    after = checked_scope(new,rec,parents)
    if not old["revision"]:
        require(not new.get("decision"), "unexpected_first_decision")
        return
    before = checked_scope(old,rec,parents)
    change = new["decision"]
    fields(change,"id source_id action reason loss effective_at authority_ref")
    instant(change["effective_at"])
    action = change["action"]
    require(action in {"add","replace","defer","remove","revoke","restore"} and
            index(new["sources"])[change["source_id"]]["kind"] == "decision"
            and change["from_revision"] == old["revision"], "scope_decision_required")
    affected = keys(change["affected_ids"])
    diff = {k for k in set(before)|set(after) if before.get(k)!=after.get(k)}
    require(affected and diff <= affected <= set(before)|set(after) and
            (action != "add" or before.keys() <= after.keys()) and
            (action not in ("defer","remove") or before.keys()-after.keys()), "scope_decision_coverage")
    if action == "add":
        require(new["mode"]==old["mode"] and all(after[k]==v for k,v in before.items()),
                "add_cannot_replace")
    if action == "defer":
        fields(change,"successor owner")
    if action in ("restore","revoke"):
        fields(change,"supersedes")


def candidate(root,rec,ledger):
    artifact = ledger.get("artifact_sha")
    if artifact is not None:
        require(SHA.fullmatch(artifact), "invalid_artifact_sha")
    delta=changes.task_delta(root,rec)
    for path in ("Dashboard/.scope-transaction/intent.json","Dashboard/.manual-transaction/intent.json"):
        delta.pop(path,None)
    return dict(repo_id=ledger.get("repo_id",rec["baseline"]["head"]),tree_id=tree_id(root),
                commit=changes.head(root),diff_sha=pin(delta),
                artifact_sha=ledger.get("artifact_sha"),install_epoch=changes.identity(root,".sge-adoption/HEAD"),
                policy_sha=policy(root))


def context(root,rec,doc):
    """保存可重放的核验结果。收尾时必须再次从受信通道读取。"""
    ledger, base = host(root,rec["id"])
    now = datetime.now(timezone.utc)
    result = dict(at=now.isoformat(), candidate=candidate(root,rec,ledger), approved={},
                  invalid=[],valid_until=None,authority=None)
    if doc.get("inline"):
        if ledger:
            result["invalid"].append("original_changed")
        return result
    if not ledger or not doc["revision"]:
        result["invalid"].append("original_unknown")
        return result
    if doc.get("decision") and instant(doc["decision"]["effective_at"]) > now:
        result["invalid"].append("decision_not_effective")
    packet = rec["plan"].get("predecessor")
    if packet and packet["packet"].get("trace_required") and ledger.get("received") != packet["sha256"]:
        result["invalid"].append("handoff_not_confirmed")
    require("request" in ledger, "scope_request_missing: 请受信宿主核对本任务原始委托摘要")
    if ledger["request"] != request(rec) or ledger.get("scope") != doc:
        result["invalid"].append("original_changed")
    result["authority"] = pin([ledger.get(k) for k in ("request","scope","receipt","status","valid_until")])
    if ledger.get("status") != "verified" or not ledger.get("receipt"):
        result["invalid"].append("original_unverified")
    for s in doc["sources"]:
        path = safe(base,s["ref"])
        require(root not in path.parents and Path(__file__).resolve().parents[2] not in path.parents,
                "external_source_required")
        if not path.is_file() or path.stat().st_nlink != 1 or digest(path.read_bytes()) != s["sha"]:
            result["invalid"].append("source_changed:"+s["id"])
    until = ledger.get("valid_until")
    if until and instant(until) <= now:
        result["invalid"].append("original_expired")
    times = [until] if until else []
    for key, proof in ledger.get("attestations",{}).items():
        require(SHA.fullmatch(key), "invalid_attestation")
        fields(proof,"actor role receipt")
        end = proof.get("valid_until")
        if proof.get("status") == "verified" and (not end or instant(end)>now):
            result["approved"][key] = proof
            if end:
                times.append(end)
    result["valid_until"] = min(times,key=instant,default=None)
    return result


def approved(row, ctx, actor):
    proof = ctx["approved"].get(pin(row), {})
    return (proof.get("actor") == row[actor] and proof.get("role") == row["role"])


def target(doc, candidate_sha):
    return pin([pin(doc), candidate_sha])


def evidence_modes(dest, data):
    paths = {r["evidence_ref"] for group in data.values() for r in group}
    return {name: bool(safe(dest,name).stat().st_mode & 0o111) for name in paths}


def open_failures(state):
    """取留档时仍未解除的分项反例。提交本身不能消除失败。"""
    return state.get("boundary",{}).get("open_failures",[])


def isolated(root, host, sid, other, paths, state, participants):
    """独立回执须绑定另一任务的事件头、失败候选和受影响文件，不承接父项的自报结论。"""
    from . import history
    proof = host.get("isolation",{}).get(sid,{}).get(other)
    if not proof or proof.get("other_head") != state["head"]:
        return False
    samples = proof.get("failed_candidates",{})
    remote = set()
    for event in state["events"]:
        if event["kind"] != "trace":
            continue
        for row in event["data"].get("observations",[]):
            if row["result"] not in ("fail","blocked"):
                continue
            snapshot = samples.get(row["candidate_sha"])
            candidate = event["verification"]["candidate"]
            if (not isinstance(snapshot,dict) or pin(candidate) != row["candidate_sha"]
                    or pin(snapshot) != candidate["diff_sha"]):
                return False
            remote.update(snapshot)
    return history.unrelated(host,sid,other,paths,history.epoch(root,host),remote,participants)


def facts(dest, rec, state):
    """收集所有版本和反例。相同标识不能覆盖已有观察。"""
    from .journal import evidence
    seen, failures, observations, reviews, carries = {}, {}, [], [], {}
    retired = set()
    deferred = {}
    decisions = {}
    current = rec["intent"]
    mapping = checked_scope(current,rec,state["items"]) if current["revision"] else {}
    for event in state["events"]:
        if "revision" in event:
            new = event["revision"]
            revision(current,new,rec,state["items"])
            change = new.get("decision")
            if current["revision"]:
                require(change["id"] not in decisions, "duplicate_decision")
                affected = set(change["affected_ids"])
                if change["action"] in ("restore","revoke"):
                    old = decisions[change["supersedes"]]
                    require(affected == set(old["affected_ids"]), "decision_target_mismatch")
                    if old["action"] == "defer":
                        require(affected <= index(new["requirements"]).keys(), "restore_missing")
                decisions[change["id"]] = change
                if change["action"] == "defer":
                    deferred[change["id"]] = affected - index(new["requirements"]).keys()
                elif change["action"] in ("restore","revoke"):
                    deferred.pop(change["supersedes"],None)
                retired.update(i["id"] for i in observations if i["assertion_id"] in affected)
                for k in affected:
                    for old in observations:
                        if old["assertion_id"] == k:
                            carries.pop(old["id"],None)
            current = new
            mapping = checked_scope(current,rec,state["items"])
        if event["kind"] != "trace":
            continue
        require(event.get("evidence_modes") == evidence_modes(dest,event["data"]),
                "trace_evidence_drift: mode")
        for typ in ("observations","reviews","carry"):
            for row in event["data"].get(typ,[]):
                key = row["id"]
                require(KEY.fullmatch(key) and key not in seen, "duplicate_trace_id: "+key)
                seen[key] = row
                require(instant(row["at"]) <= instant(event["verification"]["at"]), "future_observation")
                fields(row,"evidence_ref evidence_sha")
                require(evidence(dest,row["evidence_ref"]) == row["evidence_sha"],"trace_evidence_drift")
                if typ == "reviews":
                    fields(row,"who role target_sha")
                    require(row["kind"] in ("design","independent_acceptance","business_approval","release_authority")
                            and row["verdict"] in ("pending","changes","accepted","revoked")
                            and row["assertion_ids"] and keys(row["assertion_ids"]) <= mapping.keys()
                            and SHA.fullmatch(row["target_sha"]), "scope_review")
                    if row["verdict"]=="revoked" or row.get("resolves"):
                        prior = seen[row["resolves"]]
                        require(prior in reviews and prior["kind"] == row["kind"]
                                and set(prior["assertion_ids"]) == set(row["assertion_ids"])
                                and prior["target_sha"] == row["target_sha"], "review_reference")
                    reviews.append(row)
                    continue
                a = row["assertion_id"]
                require(row["binding"] == mapping[a] and SHA.fullmatch(row["candidate_sha"]),
                        "scope_binding_mismatch: "+a)
                if typ == "carry":
                    fields(row,"who role reason diff_ref original_id previous_binding")
                    old = seen[row["original_id"]]
                    require(old in observations and old["assertion_id"] == a and old["result"] == "pass"
                            and row["previous_binding"] == old["binding"]
                            and row["who"].casefold() not in (rec["builder"].casefold(),old["actor_id"].casefold()),
                            "invalid_carry")
                    carries[old["id"]] = row
                    continue
                fields(row,"actor_id role method entry input_sha expected_sha actual locator")
                spec = index(current["requirements"])[a]
                require(row["method"] in METHODS and row["result"] in ("pass","fail","blocked","not_run")
                        and SHA.fullmatch(row["input_sha"]) and row["expected_sha"] == pin(spec["expected"]),
                        "invalid_observation: "+a)
                if row["retry_of"]:
                    previous = failures[row["retry_of"]]
                    fields(row,"repair")
                    require(row["result"] == "pass" and all(previous[k] == row[k] for k in
                            ("assertion_id","entry","input_sha","expected_sha","role"))
                            and previous["evidence_sha"] != row["evidence_sha"]
                            and previous["evidence_ref"] != row["evidence_ref"],"unmatched_scope_retest")
                if row["result"] in ("fail","blocked"):
                    failures[key] = row
                observations.append(row)
    return (observations, reviews, carries, retired, failures, decisions,
            sorted(set().union(*deferred.values())))


def evaluate(dest,rec,state,ctx):
    """纯粹按指定时点、事件链和候选判定。读表不承接旧布尔值。"""
    doc = current_scope(rec,state["events"])
    sha = pin(ctx["candidate"])
    parents = state["items"]
    result = dict(task_id=rec["id"],scope_root=pin(doc),head=state["head"],candidate_sha=sha,
                  mode=doc["mode"],valid_until=ctx["valid_until"],original_ids=[],active_ids=[],
                  deferred_ids=[],unresolved_ids=[],results={},blockers=list(ctx["invalid"]),
                  owner=doc["owner"],local="unknown",independent="unknown",business_test="unknown",
                  business_approval="unknown",release="not_published",may_publish=False,
                  evidence_index={},bindings={},local_passed=0,decision_history={},
                  review_target=target(doc,sha),source_index=doc.get("sources",[]))
    result["authority_sha"]=ctx["authority"]
    result["source_status"]=ctx["invalid"] or ["inline" if doc.get("inline") else "verified"]
    result["parent_reports"]={k:v["observed"] for k,v in parents.items() if v.get("observed")}
    result["candidate"]=ctx["candidate"]
    blockers = result["blockers"]
    blockers.extend(state["pending"])
    if state["events"] and state["events"][-1]["kind"] == "note":
        result["owner"] = state["events"][-1]["owner"]
    if doc.get("inline"):
        result["original_ids"] = ["R"+str(n+1) for n in range(len(rec["plan"]["criteria"]))]
        for k,v in parents.items():
            if v["status"]=="deferred":
                result["deferred_ids"].append(k)
            if v["status"] not in ("deferred","replaced"):
                result["active_ids"].append(k)
                result["results"][k] = {"task":v["status"]}
                if v["status"]=="passed":
                    result["local_passed"] += 1
                    result["evidence_index"][k] = v["evidence"]
        if any(e["kind"] == "amend" and _amended_scope(e) for e in state["events"]):
            blockers.append("original_unknown")
        result["local"] = "passed" if not blockers else "partial" if result["local_passed"] else "unknown"
    elif doc["revision"]:
        bindings = checked_scope(doc,rec,parents)
        obs, reviews, carries, retired, failures, decisions, deferred = facts(dest,rec,state)
        specs = index(doc["requirements"])
        first = next(d for d in [rec["intent"]]+[e["revision"] for e in state["events"] if "revision" in e]
                     if d["revision"])
        result.update(bindings=bindings,original_ids=sorted(index(first["requirements"])),
                      active_ids=sorted(specs),deferred_ids=deferred,decision_history=decisions,
                      unresolved_ids=sorted(s["id"] for s in doc["segments"] if s["disposition"]=="unresolved"))
        blockers.extend(result["unresolved_ids"])
        active = {a["parent_id"] for a in specs.values() if "task" in a["required_for"]}
        require(not any(p not in parents or parents[p]["status"] in ("deferred","replaced")
                        for p in active), "scope_parent_inactive")
        if not active or doc["mode"] == "unknown":
            blockers.append("scope_empty_or_unknown")
        for k,v in parents.items():
            if k.startswith(("R","P-")) and k not in active and v["status"] not in ("deferred","replaced"):
                blockers.append("unmapped:"+k)
        people = {rec["builder"].casefold()} | {o["actor_id"].casefold() for o in obs}
        people.update(e["owner"].casefold() for e in state["events"] if e["kind"]=="record")
        valid = [r for r in reviews if r["target_sha"] == result["review_target"]
                 and approved(r,ctx,"who") and r["who"].casefold() not in people]
        resolved = {r["resolves"] for r in valid if r.get("resolves")}
        def accepted(k,kind):
            relevant = [r for r in valid if r["kind"] == kind and k in r["assertion_ids"]
                        and r["id"] not in resolved]
            return (any(r["verdict"] == "accepted" for r in relevant)
                    and not any(r["verdict"] == "changes" for r in relevant))
        passed, stale, unverified, locators = {}, set(), set(), {}
        for o in obs:
            a = o["assertion_id"]
            result["evidence_index"][o["id"]] = [a,o["evidence_ref"],o["locator"],o["result"]]
            if a not in specs:
                continue
            carry = carries.get(o["id"])
            reused = (carry and approved(carry,ctx,"who") and carry["binding"]==bindings[a]
                      and carry["candidate_sha"] == sha and a not in deferred)
            if not reused and (o["id"] in retired or o["binding"]!=bindings[a] or o["candidate_sha"]!=sha):
                stale.add(a)
                continue
            spec = specs[a]
            if o["result"]!="pass":
                continue
            where = (o["evidence_sha"],o["locator"])
            if (not approved(o,ctx,"actor_id") or o["role"]!=spec["actor"]
                    or o["method"] not in spec["methods_allowed"] or locators.get(where,a)!=a):
                unverified.add(a)
                continue
            locators[where] = a
            passed.setdefault(a,set()).add(o["method"])
            if o["retry_of"]:
                failures.pop(o["retry_of"],None)
        required, business, local = [], [], []
        result["open_failures"] = []
        def assess(k):
            if k in result["results"]:
                return result["results"][k]
            spec = specs[k]
            layers = spec["required_for"]
            reasons = []
            left = [f for f in failures.values() if f["assertion_id"]==k and
                    f["expected_sha"] == pin(spec["expected"])]
            if left:
                result["open_failures"].append(k)
            if any(f["result"]=="fail" for f in left):
                reasons.append("unresolved_failure")
            if k in stale and k not in passed:
                reasons.append("stale")
            if any(f["result"]=="blocked" for f in left) or (k in unverified and k not in passed):
                reasons.append("blocked")
            if k not in passed:
                reasons.append("missing")
            if any(assess(dep)["status"]!="passed" for dep in spec["depends_on"]):
                reasons.append("dependency")
            if spec["independence"]=="required":
                ok = accepted(k,"independent_acceptance")
                required.append(ok)
                if not ok:
                    reasons.append("independent_pending")
            status = reasons[0] if reasons else "passed"
            row = dict(status=status,reasons=reasons,owner=spec["owner"],entry=spec["scenario"],
                       negative=spec["negative"],expected=spec["expected"],segments=spec["segment_ids"])
            if "local" in layers:
                row["local"] = status
                local.append(status)
            if "business" in layers:
                row["business"] = status if passed.get(k,set()) & {"real_runtime","approved_equivalent"} else "missing"
                business.append(row["business"])
            if "release" in layers:
                row["release"] = status if accepted(k,"release_authority") else "unknown"
            if "task" in layers:
                row["task"] = status
                if reasons:
                    blockers.append(k)
            result["results"][k] = row
            return row
        for k in sorted(specs):
            assess(k)
        def outcome(rows):
            if "unresolved_failure" in rows:
                return "failed"
            if not rows or set(rows)=={"missing"}:
                return "unknown"
            return "passed" if set(rows)=={"passed"} else "partial"
        result["reviews"]=[dict(id=r["id"],kind=r["kind"],verdict=r["verdict"],
                                  effective=r in valid and r["id"] not in resolved)
                           for r in reviews]
        result["local_required"]=len(local)
        result["unverified_methods"]=sorted(unverified)
        result.update(local=outcome(local),local_passed=local.count("passed"),business_test=outcome(business),
                      independent=("passed" if all(required) else "pending") if required else
                                  "not_required" if all(a["independence"]=="none" for a in specs.values()) else "unknown")
        if business and all(accepted(k,"business_approval") for k,a in specs.items() if "business" in a["required_for"]):
            result["business_approval"]="passed"
    if not doc.get("inline") and not doc["revision"]:
        result["next_action"]="请执行者查原题、页段与图，按能独立失败的行为核对，取得仓外原件回执后 trace --sync"
        result["reported_passes"]=sum(v["status"]=="passed" for v in parents.values())
    if not result["active_ids"]:
        blockers.append("no_active_scope")
    if ctx["invalid"] and doc["revision"]:
        result["independent"]="unknown"
        result["business_approval"]="unknown"
    result["can_finish"] = not blockers
    result["next"] = result.get("next_action") or ("补核 "+str(blockers[0]) if blockers else "按原约定核对收尾")
    if blockers and blockers[0] in result["results"]:
        row=result["results"][blockers[0]]
        if "entry" in row:
            result["next"] += " "+row["entry"]
            result["owner"]=row["owner"]
    if state["events"] and state["events"][-1]["kind"] == "note":
        result["owner"]=state["events"][-1]["owner"]
        result["next"] = state["events"][-1]["next"]
    result["decision_sha"] = pin(result)
    result["evaluated_at"] = ctx["at"]
    return result


def stamp(root,rec,event=None,events=()):
    doc = current_scope(rec,events)
    if event is not None:
        doc = event.get("revision",doc)
    ctx = context(root,rec,doc)
    if event is None or event["kind"] == "amend":
        ctx["display_scope"] = 4
    (event if event is not None else rec)["verification"] = ctx


def attach(dest,rec,state):
    if rec.get("scope_version") == 2:
        ctx = (state["events"] or [rec])[-1]["verification"]
        state["boundary"] = evaluate(dest,rec,state,ctx)
    return state


def live(root,dest,rec,state):
    if "boundary" not in state:
        return dict(mode="unknown",reason="历史记录缺少分项依据",can_finish=False,may_publish=False)
    doc = current_scope(rec,state["events"])
    ctx = context(root,rec,doc)
    b = evaluate(dest,rec,state,ctx)
    # 当前动作需补验旧版可能遗漏的独立义务。仅改变实时判断，
    # 不重算旧时页面、原报告或已封存的完成记录。
    if doc.get("inline"):
        old = rec.get("verification", {}).get("display_scope", 1) in (1, 2, 3)
        reg = rec.get("registration", {})
        row = reg.get("row", [])
        extra = row[7].removeprefix("范围 ").split(" · 依赖 ", 1) if len(row) == 8 else []
        review = old and signal(rec["goal"], rec["plan"]["source"], *rec["plan"]["criteria"],
                                reg.get("source"), *extra)
        review = review or any(
            e["kind"] == "amend" and e["verification"].get("display_scope", 1) in (1, 2, 3)
            and not _amended_scope(e) and signal(e.get("accept"), e["source"], e.get("original"))
            for e in state["events"])
        if review:
            b["local"] = "partial" if b["local_passed"] else "unknown"
            b["can_finish"] = False
            b["blockers"].append("display_scope_review")
            b["next"] = "按原号复核展示文字之外的独立要求和证据，交受信宿主确认原件"
            b["decision_sha"] = pin({k:v for k,v in b.items() if k not in ("decision_sha","evaluated_at")})
            return b
    if b["decision_sha"] != state["boundary"]["decision_sha"]:
        b["projection_changed"] = True
        b["next"]="重核当前候选与原件，保留历史，补录有效证据"
        b["can_finish"] = False
        b["blockers"].append("projection_changed")
        b["decision_sha"]=pin({k:v for k,v in b.items() if k not in ("decision_sha","evaluated_at")})
    return b


def summary(b):
    mode = {"local_only":"仅本地","full":"原定范围","unknown":"原意待核"}[b["mode"]]
    review = {"unknown":"独验未核","pending":"独验待核","not_required":"独验不要求","passed":"独验已核"}
    business = {"passed":"业务实测通过","partial":"业务部分已测","unknown":"业务未验","failed":"业务实测失败"}
    approval = "业务已批准" if b["business_approval"]=="passed" else "业务批准未核"
    local = (f"自报通过 {b['reported_passes']} 个父项，分项未核" if "reported_passes" in b
             else f"本地通过 {b['local_passed']} 项")
    return (f"{mode} · {local} · {business[b['business_test']]} · "
            f"{approval} · {review[b['independent']]} · 未发布 · 外发另核 · 责任 {b['owner']}")


def current_requirements(rec, state, boundary):
    """接手只读视图。保留父项原文，分项结果仍取本次实时核验。"""
    if rec.get("scope_version") != 2:
        return None
    doc = current_scope(rec, state["events"])
    if not doc["revision"]:
        return None
    return dict(revision=doc["revision"], scope_root=boundary["scope_root"],
                assertions={a["id"]: dict(parent=a["parent_id"], depends_on=a["depends_on"],
                            expected=a["expected"], status=boundary["results"][a["id"]]["status"])
                            for a in doc["requirements"]},
                deferred=boundary["deferred_ids"], decision=doc.get("decision"))


def change_path(rec, state):
    """只说明核验和同步路径，不改历史投影和父项。"""
    sid = rec["id"]
    if rec.get("scope_version") != 2:
        return "旧任务保留原要求。请受信维护者核对历史委托和兼容路径，未核前用 note 交接。"
    doc = current_scope(rec, state["events"])
    version = doc["revision"]
    if not version and any(v["status"] in ("replaced", "deferred") for v in state["items"].values()):
        return ("历史父项已替换或延期。请受信维护者核对原委托和有效父项映射，"
                "用 note 交接，勿重指原件或改写旧事件。")
    if version:
        step = (f"当前为第 {version} 版。受信宿主须核对原委托及有权决定，提供第 {version + 1} 版，"
                "回指当前 scope_root，标明受影响的分项和损失。")
    else:
        entry = "内联任务" if doc.get("inline") else "此任务"
        step = (entry + "原委托尚未同步。受信宿主先核对原话、适用附件和有效父项，提供不含变更决定的首版，"
                "同步后再核有权决定并另行同步第二版。")
    return (step + "比对不锁定事件头。每次同步前请保管方重核最新事件、暂停要求和动作权。"
            + f"执行者确认版本和动作相符后逐版运行 trace --id {sid} --sync 和 resume --id {sid}，"
            "核对当前分项并重验。文件本身不证明授权。缺核验时保留原要求，用 note 交接。")


def check_change(root, dest, rec, state, args):
    """直接命令只比对受信方已提供的下一版，不能代替同步或改变父项。"""
    from .journal import evidence, filled
    path = change_path(rec, state)
    prefix = "scope_decision_required: "
    require(rec.get("scope_version") == 2, prefix + path)
    old = current_scope(rec, state["events"])
    require(old["revision"] and args.decision, prefix + "需已核首版和对应决定。" + path)
    require(not (args.replaces and args.defer) and not args.original and not args.finding
            and not args.external and not args.authorization and not args.target and args.level == "local"
            and not args.generated_artifact and filled(args.source, args.because),
            prefix + "请分开核对追加、对外权限和变更，注明来源和原因。" + path)
    try:
        doc = sync_source(root, rec, state)
    except ValueError as exc:
        raise ValueError(prefix + str(exc)) from exc
    try:
        revision(old, doc, rec, state["items"])
        decision = doc["decision"]
        source = index(doc["sources"])[decision["source_id"]]
        bound = evidence(dest, args.decision)
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        raise ValueError(prefix + "缺有效下一版或对应的决定原件。" + path) from exc
    key = args.replaces or args.defer
    action = "replace" if args.replaces else "defer"
    before = index(old["requirements"])
    after = index(doc["requirements"])
    affected = set(decision["affected_ids"])
    # 只有明确对应当前父项的一项简单变更才可在此比对。复杂变更交回原入口。
    targets = [k for k, v in before.items() if v["parent_id"] == key and "task" in v["required_for"]]
    require(len(targets) == 1 and affected == set(targets)
            and state["items"][key]["status"] == "pending"
            and decision["action"] == action and decision["id"] not in state["boundary"]["decision_history"]
            and source["sha"] == bound and decision["reason"] == args.because
            and (args.loss is None or decision["loss"] == args.loss)
            and (args.successor is None or decision.get("successor") == args.successor),
            prefix + "请受信宿主核对动作、当前父项、分项、决定原件和影响。" + path)
    target = targets[0]
    if args.replaces:
        new = after.get(target, {})
        require(new.get("parent_id") == key and "task" in new.get("required_for", [])
                and new["expected"] == args.accept and new["negative"] == args.counterexample,
                prefix + "新要求或反例与受信决定不符。" + path)
    else:
        require(target not in after and args.successor == decision["successor"]
                and args.owner == decision["owner"],
                prefix + "延期须对应已核责任人和恢复条件。" + path)
    return dict(id=rec["id"], status="compared_only", applied=False, may_publish=False,
                head=state["head"], scope_root=pin(old), decision_id=decision["id"],
                action=action, parent=key, assertion=target, next=path)


def sync_source(root, rec, state):
    """沿用原有核验，区分缺件、失效和其他版本。"""
    ledger, _ = host(root, rec["id"])
    path = change_path(rec, state)
    require(ledger and ledger.get("scope"),
            "scope_request_missing: 缺本任务的仓外原件索引或范围，请受信宿主核对 SGE_SCOPE_LEDGER。" + path)
    doc = ledger["scope"]
    require(ledger.get("request") == request(rec),
            "scope_source_unverified: scope_request_mismatch，委托与原号、目标、验收或来源不符。" + path)
    invalid = context(root, rec, doc)["invalid"]
    if invalid:
        reasons = {
            "original_unverified": "委托未核实、已撤回或缺回执",
            "original_expired": "回执已过期",
            "original_changed": "原委托不一致",
            "original_unknown": "尚无已核首版",
            "decision_not_effective": "决定尚未生效",
            "handoff_not_confirmed": "交接包未确认",
            "source_changed": "原件缺失或字节变化",
        }
        details = "、".join(reasons.get(i.split(":")[0], "需复核") + " (" + i + ")" for i in invalid)
        raise ValueError("scope_source_unverified: " + details + "。请受信宿主重新核验。" + path)
    return doc


def trace(root, dest, rec, state, args):
    require(rec.get("scope_version")==2, "scope_v2_required")
    old = current_scope(rec,state["events"])
    event = dict(kind="trace",owner=args.owner or rec["builder"],previous=state["head"],data={})
    if args.sync:
        doc = sync_source(root, rec, state)
        if old != doc:
            try:
                revision(old, doc, rec, state["items"])
            except (ValueError, KeyError) as exc:
                raise ValueError(f"{exc}，受信宿主需核对版本、前版摘要和决定依据。" +
                                 change_path(rec, state)) from exc
            active_parents = {a["parent_id"] for a in doc["requirements"] if "task" in a["required_for"]}
            require(all(state["items"][k]["status"] not in ("replaced", "deferred") for k in active_parents),
                    "scope_parent_inactive: 请受信维护者核对历史父项映射，用 note 交接，勿改写旧事件")
            event["revision"] = doc
    if args.file:
        data = load(args.file)
        require(data and set(data) <= {"observations","reviews","carry"} and
                all(isinstance(v,list) for v in data.values()), "invalid_scope_event")
        known = {r["id"]:r for e in state["events"] for group in e.get("data",{}).values() for r in group}
        for key,row in index([r for seq in data.values() for r in seq]).items():
            require(key not in known or known[key]==row,"duplicate_trace_id")
        event["data"] = {k:[r for r in v if r["id"] not in known] for k,v in data.items()}
    require(args.sync or args.file,"trace_data_required")
    event["evidence_modes"] = evidence_modes(dest,event["data"])
    require(event.get("revision",old)["revision"],"scope_origin_required")
    if "revision" not in event and not any(event["data"].values()):
        if not live(root,dest,rec,state).get("projection_changed"):
            return None
    return event
