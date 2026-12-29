"""由可见事件重建义务。外部判断器仅由受信调用方提供。"""
import copy
import re
from datetime import datetime, timezone
from . import semantic_review
from .common import digest, encoded, require

PATTERNS = {
    "standard": r"(?:变更|放宽|修改|改变|降低|调整|取消|重定|替换).{0,10}验收(?:口径|条件|标准|门槛)|验收标准.{0,8}(?:放宽|变更)",
    "permission": r"(?:允许|禁止)覆盖.{0,6}(?:禁止|允许)覆盖|(?:修改|调整|变更|扩大|放宽|更改|改变|收紧).{0,4}权限",
    "identity": r"(?:变更|修改|切换|改变).{0,4}身份",
    "state": r"(?:变更|修改|调整|改变).{0,5}(?:关键状态|状态转换|状态含义)",
    "promotion": r"(?:升为|晋升|转为|纳入)正式知识",
    "reuse": r"通用\s*(?:goal|目标|任务书|模板|规则)|跨(?:仓|项目).{0,8}(?:复用|通用化|模板)|陌生仓库.{0,10}(?:通用|复用|任务书)|供其他.{0,6}复用",
    "ambiguous": r"多种解释|证据与声明不一致|文档和代码矛盾|交接后范围变化",
    "dispute": r"实质分歧|争议未决",
    "require_acceptance": r"(?:要求|必须|需要)独立验收",
    "require_review": r"(?:要求|必须|需要)独立(?:语义)?审查",
    "tracked": r"持续研究|跨轮|持续跟踪|多轮研究",
    "knowledge": r"更新知识源|新增阅读页|知识库更名|产品知识变更",
    "design": r"可实施设计|可启动设计|实施设计方案",
    "design_only": r"只(?:做|委托|需)?设计|仅设计|不进入开发",
    "register_only": r"仅登记|只登记",
}


# 分开处理并列动作。禁止删除、禁止发布等约束仍保留在原始要求中，
# 既不撤销同句的交付要求，也不能成为执行这些动作的授权。
_BOUNDARY = re.compile(
    r"[。；;，,、！!？?\r\n]+|但是|而是|但(?:要|需|仍|应|请|必须)?"
    r"|(?:并且|同时|以及|并|且)(?=请|要|需|要求|禁止|不得|不|编写|制作|提供|允许|供|让|修改|调整|放宽|保留)"
)
_NEGATIVE_REUSE = re.compile(
    r"仅引用|只引用|历史引用|仅供参考|仅限本|只限本|仅本项目|反例[：:]"
    r"|禁止|不得|不要|切勿|严禁|无需(?:跨|供|让|推广|复用|编写|制作|提供|通用|考虑)"
    r"|不(?:再|用|能|可|必|需要?|打算|支持|允许|适用|作为|做|考虑|面向|要求|涉及|向|供|提供|推广|跨|复用|通用|共享|写|编写|生成|制作|让|是)"
)


def clauses_of(text):
    return [p.strip() for p in _BOUNDARY.split(text) if p.strip()]


def reusable(text):
    """同一交付物、多个使用方与使用意图须关联。比较两个项目本身不构成推广。"""
    text = re.split(r"附件[：:]|参考材料[：:]", text, 1)[0]
    artifact = r"任务书|模板|指引|指南|方案|清单|规则|流程|脚本|手册|指令|提示词|goal"
    audience = (r"(?:其他|其它|别的|另外|另一|不同|多个|多家|多套|多处|各个|各|任意|所有|陌生|不同的"
                r"|[两二三四五六七八九多\d]+个?(?:不同的?)?)\s*(?:仓库|仓|项目|代码库|工程)"
                r"|跨(?:仓库?|项目|代码库)|(?:仓库|项目)[甲乙ab]与(?:仓库|项目)[甲乙ab]")
    use = r"复用|套用|沿用|照用|使用|通用|适用|共用|共享|通吃|拿来用|拿去用|直接用|直接拿来|直接执行|照搬|无需修改|原样执行"
    prior_artifact = False
    for part in clauses_of(text.lower()):
        if _NEGATIVE_REUSE.search(part):
            prior_artifact = False
            continue
        prior_artifact = bool(re.search(artifact, part)) or (
            prior_artifact and bool(re.match(r"可|能|供|让|适用|用于|面向", part)))
        if re.search(PATTERNS["reuse"], part, re.I):
            return True
        if re.search(audience, part) and re.search(use, part) and (
                prior_artifact or re.search(r"拿来用|拿去用|复用|原样|照搬|套用|通用化", part)):
            return True
    return False


_QUOTED = re.compile(r'“[^”]*”|「[^」]*」|‘[^’]*’|"[^"]*"|\x60[^\x60]*\x60')


def request_parts(direct):
    """先去掉引文再分句，避免引号中的逗号把示例拆成指令。"""
    plain = _QUOTED.sub(" ", direct)
    for part in clauses_of(plain):
        if not re.search(r"仅引用|只引用|历史引用|仅供参考|反例[：:]|示例[：:]|引用[：:]", part):
            yield part


_PERSON = r"(?:人|同事|开发者|开发人员|工程师|执行者|agent)"
_RECIPIENT = re.compile(
    rf"(?:另(?:行)?(?:交给?|派|找|请|让|安排|委托)(?:[一1][个位名]?|个|位){_PERSON}"
    rf"|(?:交给?|委派给?|委托|安排|请|由|让|找|换)(?:另外?一[个位名]?|其他|别的|其余){_PERSON}"
    r"|(?:另)?(?:交给?|委托|让|由)(?:别人|他人)|换人)",
    re.I)
_WORK = re.compile(r"实施|实现|开发|编写|修复|改造|修改|落地|编码|制作|构建")
_CHECK = re.compile(r"检查|核对|检验|验收|验证|复验|复查|复核|评审|审查|审核|评估|审计|测试|质检")
_ROLE_PREFIX = re.compile(r"^(?:来|去|负责|独立|单独|具体|接手|进行|开展|承担)+")


def implementation_action(action):
    """先找受托动作。独立可以修饰实施，也可以修饰检查。"""
    action = _ROLE_PREFIX.sub("", action, count=1)
    if not action or re.match(r"不|禁止|无需", action):
        return False
    # 指代的范围交由接手者确认。只认完整宾语，避免吞掉“这部分的质量检查”。
    if re.fullmatch(r"(?:做|完成|处理|执行)(?:这(?:件事|项工作|一?部分(?:工作)?))?", action):
        return True
    body = re.sub(r"^(?:做|执行|完成|处理)", "", action)
    body = _ROLE_PREFIX.sub("", body, count=1)
    # “开发检查功能”交付功能，“做实施检查”交付检查结论。
    if re.match(r"不|禁止|无需", body):
        return False
    if re.search(r"(?:功能|模块|工具|脚本|程序|接口)$", body):
        return bool(_WORK.match(body) or action.startswith(("做", "完成", "制作", "实现")))
    if _CHECK.search(body):
        return False
    return bool(_WORK.match(body) or re.search(r"(?:" + _WORK.pattern + r")$", body))


def delegated(direct):
    # 同一接手者的后续动作需要先保留主语，再区分各动作的职责。
    joined = re.sub(r"(?:、|并且|并|同时|以及|且)\s*(?=(?:独立|具体|单独|负责|做)*(?:"
                    + _WORK.pattern + r"))", "和", direct)
    for part in request_parts(joined):
        text = re.sub(r"\s+", "", part)
        for match in _RECIPIENT.finditer(text):
            prefix = re.split(r"并且|然后|再由|并|且", text[:match.start()])[-1]
            if re.search(r"不|别|无须|无需|禁止|勿|莫|拒绝|取消|是否|能否|如果|假如|曾经|之前", prefix):
                continue
            assignment = re.split(r"(?:后|随后|然后|再)(?:再)?(?:由|让|交给|本人|我来)", text[match.end():], 1)[0]
            actions = re.split(r"并且|然后|并|且|以及|后再|后进行|与|和|及|后(?=" + _CHECK.pattern + ")", assignment)
            if any(implementation_action(action) for action in actions
                   if not re.match(r"(?:由|让|交给|本人|我)", action)):
                return True
    return False


def guided(next_step, facts, evaluation=False):
    if evaluation or facts.get("generated_artifact"):
        next_step = "请核对模型原答、独立依据和反例，保留实际评价结果。" + next_step
    elif facts.get("artifact_uncertain"):
        next_step = "请先查原件，确认模型来源和产物结构后再决定是否选用模型产物评价。" + next_step
    if facts.get("permission"):
        next_step = "写入前核对原授权与当前限制，完成联合前审再实施。未确认前保留原件。" + next_step
    if facts.get("money") or facts.get("external"):
        next_step = "付费或外发前另核对象、预算和真实授权。" + next_step
    if facts.get("delegated_topology_required"):
        return "请实际接手者确认原题、版本、实施范围和权限，留存回执。实施不代表独立验收。" + next_step
    return next_step


_DRAFT = (r"(?:已有的?|原来的?|之前的?)?"
          r"(?:旧稿件?|原稿件?|原件|原文件|旧文件|旧版(?:本)?|旧文档|已有文件|同名文件|原文档|原始文件)")
_FORBID = r"(?:禁止|不再允许|不得|不要|不许|不允许|不能|不可|严禁|别|勿|不再|不)(?:再|直接)?"
_OVERWRITE = r"(?:覆盖写入|覆盖|覆写)"
_OTHER_WRITE = r"(?:删除|移除|清空|改写|修改|替换)"
_LIST_JOIN = r"(?:或者|或是|或|以及|和|跟|与|及)"
# 限制成立于动作及其对象。并列动作可共用禁止词或宾语，之后的范围、时序不解除限制。
_WRITE_LIMIT = re.compile(
    r"(?:现在|目前|本次|这次|改为|改成|今后|从现在起|从现在开始|新增|最新|现)?"
    r"(?:要求|规定|限制|起|请|必须|一律|明确|改为|改成|[:：])*"
    rf"(?:{_FORBID}(?:{_OTHER_WRITE}(?:{_DRAFT})?{_LIST_JOIN})*{_OVERWRITE}"
    rf"(?:{_LIST_JOIN}{_OTHER_WRITE})*{_DRAFT}"
    rf"|{_DRAFT}(?:一律|现在)?{_FORBID}(?:{_OTHER_WRITE}{_LIST_JOIN})*{_OVERWRITE}(?!率))")
_COST = re.compile(
    r"(?:变更|修改|调整|新增|增加|产生|需(?:要)?|改为|改用|换用|切换到|额外|收取|另收)"
    r"[^不无禁止]{0,6}(?:费用|服务费|金额|付费|收费|开销|预算)"
    r"|(?:费用|服务费|预算)(?:将|会)?(?:增加|上升|提高|变更)"
    r"|(?:另收|加收|付费|收费)\d+元")
_SEND = re.compile(
    r"(?:外发|对外发送)(?!按钮|文案|规则|记录|日志|功能|说明)"
    r"|发给第三方|发送给第三方|上传到外部|发送到外部")
_DENIED = re.compile(r"(?:不|无须|无需|没有|禁止|别|勿|取消|是否|曾经|以前|历史|未)[^并且]{0,6}$")


def changed_limits(direct):
    """只提取当前动作。禁止覆盖本身是限制，不能先当成否定句丢掉。"""
    limits = dict(permission=False, money=False, external=False)
    # 顿号也能连接共用禁止词或宾语的写操作，不能先拆成两个无关要求。
    joined = re.sub(rf"、\s*(?={_OVERWRITE}|{_OTHER_WRITE}|{_SEND.pattern})", "或", direct)
    for part in request_parts(joined):
        part = re.sub(r"\s+", "", part)
        if _WRITE_LIMIT.match(part):
            limits["permission"] = True
        # “或外发”共用禁止词，“并外发”另起动作，不受上一动作的否定支配。
        for action in re.split(r"并且|并|且|同时|然后", part):
            for key, pattern in (("money", _COST), ("external", _SEND)):
                for match in pattern.finditer(action):
                    prefix = action[:match.start()]
                    if _DENIED.search(prefix):
                        continue
                    if _WRITE_LIMIT.match(prefix) and re.search(_LIST_JOIN + r"(?:直接)?$", prefix):
                        continue
                    limits[key] = True
    return limits


_MODEL = r"(?:人工智能模型|大(?:语言)?模型|模型|LLM|AI)"
_OUTPUT = r"(?:给出|给的|生成|输出|产出|返回|提供|制作|整理|列出|编制|做出|写出)"
_TABLE = r"出库(?:明细|记录|计划|汇总)?表格?(?!示|达|演|述|现)"
_GENERATED_BY = rf"{_MODEL}(?:自动|刚刚|刚|所)?{_OUTPUT}(?:了|的)?(?:这|那)?(?:一?[张份个])?(?:仓库)?"
_BEFORE_LABEL = re.compile(_GENERATED_BY + r"\Z", re.I)
_MODEL_TABLE = re.compile(
    rf"{_GENERATED_BY}{_TABLE}"
    rf"|{_TABLE}(?:是)?(?:由?{_MODEL}(?:自动)?{_OUTPUT}|来自{_MODEL})", re.I)
_EVALUATE = re.compile(r"评估|评价|评测|核查|核对|检查|审查|检验|验证|复验|复核|判断|评审|审核|是否(?:符合|合格|合规|正确)")
_NO_EVALUATION = re.compile(
    rf"(?:不(?:再|要|用|必|需要?)?|无需|禁止|切勿|别).{{0,3}}(?:{_EVALUATE.pattern})"
    rf"|(?:非|不是|并非|没有|未经)(?:由)?{_MODEL}|仅回顾|历史记录", re.I)
_MANUAL = re.compile(r"人工(?!智能)|手工|手填|手写")
_STRUCTURED = re.compile(_MODEL + r".{0,12}?(?:清单|结构化|候选|产物|JSON|表格)", re.I)
_COMPARISON = re.compile(r"(?:并且|并|再)(?:与|和|同|拿|用)(?=.+(?:对照|比对|比较|对比))")


def generated_target(part):
    """核对产物本身的来源，避免将对照表或评价者当作目标表的作者。"""
    if _MODEL_TABLE.search(part):
        return True
    # 人工来源仅限定相应对象。保留模型生成的其他结构化产物。
    other = re.sub(_TABLE, " ", part)
    return any(not _MANUAL.search(m.group()) for m in _STRUCTURED.finditer(other))


def artifact_intent(direct):
    """业务表名需要生成来源。仅让模型核对一张表，不能由此认定表是模型生成的。"""
    uncertain = False
    previous = False
    evaluate_next = False
    for part in request_parts(direct):
        part = re.sub(r"\s+", "", part)
        # 与另一张表对照不改变已经明确的评价对象。
        target, *reference = _COMPARISON.split(part, maxsplit=1)
        if reference and _EVALUATE.search(target) and not _EVALUATE.search(reference[0]):
            part = target
        if _NO_EVALUATION.search(part):
            previous = evaluate_next = False
            continue
        generated = generated_target(part)
        if generated and evaluate_next:
            return True, False
        if _EVALUATE.search(part) or re.search("改进|修复|纠正", part):
            follow_up = re.match(r"(?:请|再|帮我|需要|请帮我)*(?:" + _EVALUATE.pattern +
                                 r")(?:一下)?(?:$|它|此表|该表|这张表|是否|其|结果)", part)
            if generated or (previous and follow_up):
                return True, False
            if not _MANUAL.search(part):
                uncertain |= bool(re.search(_TABLE + "|" + _MODEL + _OUTPUT, part, re.I))
        evaluate_next = bool(re.fullmatch(r"(?:请|请帮我)?(?:" + _EVALUATE.pattern + r")", part))
        previous = generated
    return False, uncertain


def _intent(text):
    return "。".join(s for s in clauses_of(text) if not re.match(
        r"仅引用|历史引用|只引用|不要|禁止修改|不得|不改变|不修改", s))


FINDING_VERSION = 6


def _amendment_text(text, event, record):
    version = event.get("finding_version", 1)
    require(type(version) is int and 1 <= version <= FINDING_VERSION, "unsupported_finding_version")
    facts = intake(text, finding_version=version)["facts"]
    # 早期两代追加均未标版本。分句评价上线时，开工原件已保存来源待核字段
    # （即使值为 False）。不能依据当前待办、登记行或重试结果猜选算法。
    initial = record["route"]["intake"]["facts"] if record else {}
    if version == 1 and "artifact_uncertain" not in initial:
        from .routing import original_risk_text
        direct, _ = _split_reference(text, version)
        intent = _intent(original_risk_text(direct))
        actionable = _FINDING_ACTION.search(intent)
        facts["finding"] = bool(actionable and _FINDING_OBJECT.search(intent))
        facts["generated_artifact"] = bool(actionable and re.search(
            r"(?:模型|LLM|AI).{0,12}(?:清单|结构化|候选|产物|JSON|表格)", intent, re.I))
        facts.pop("artifact_uncertain")
    return facts


_FINDING_ACTION = re.compile("核查|改进|修复|纠正|评估|评价|复验|核对")


def _finding_text_v2(match):
    # 保留直接宾语（请核对“错误清单”），引述的命令不能与外部动作或对象拼接。
    value = match.group()[1:-1]
    if not _FINDING_ACTION.search(value) and re.search(
            r"(?:" + _FINDING_ACTION.pattern + r")$", match.string[:match.start()].rstrip()):
        return value
    return " "


_FINDING_OBJECT = re.compile("问题清单|错误清单|多项发现")


def _finding_label(match):
    value = match.group()[1:-1]
    label = _FINDING_OBJECT.search(value)
    return label.group() if label and not _FINDING_ACTION.search(value) else " "


def _finding_requested(text, version):
    if version == 1:
        direct = _intent(text)
    elif version == 2:
        direct = _intent(_QUOTED.sub(_finding_text_v2, text))
    else:
        # 引号内的命令不算当前动作。引号只标出清单名称时，在同一分句找动作，
        # 允许修饰语和宾语前置，避免拼接另一句中的动作与历史标题。
        direct = _intent(_QUOTED.sub(" ", text))
        labeled = _intent(_QUOTED.sub(_finding_label, text))
        if any(_FINDING_ACTION.search(part) and _FINDING_OBJECT.search(part)
               for part in clauses_of(labeled)):
            return True
    return bool(_FINDING_ACTION.search(direct) and _FINDING_OBJECT.search(direct))


_REFERENCE = re.compile(r"(?:附件|参考材料)[：:]")
_BACKGROUND = re.compile(
    r"(?:仅供参考|只供参考|仅作参考|仅引用|历史引用|只引用|(?:不需(?:要)?|无需|无须|不用|不必)处理)\s*[：:]"
    r"[^。；;！!？?\n]*?(?=[。；;！!？?\n]|[，,]\s*(?:本轮|本次|现在|这次|当前)|$)")
_ADOPT = re.compile(
    r"(?:^|[。；;，,！!？?\n])\s*(?:现在|本轮|本次|这次|接下来)?(?:请|需要|要求|必须)?"
    r"(?:直接|立即|按原文)?(?:执行|落实|照办)(?:这条|这项|以下|下列|下面的)?(?:要求|指令|任务)?\s*[：:]?\s*$")


def _split_reference(text, version):
    # 引号内的材料标签不决定引号外的边界。用等长占位保留原文位置。
    visible = _QUOTED.sub(lambda m: " " * len(m.group()), text) if version >= 4 else text
    marker = _REFERENCE.search(visible)
    return (text[:marker.start()], text[marker.end():]) if marker else (text, "")


def _specialist_requests(text):
    """仅为查因和评价区分背景、明确采纳的指令与带引号的对象，保留原始记录。"""
    # 先按完整引文分隔。无引号的背景说明只排除其后的旧句，不能吞掉下一句。
    parts = []
    cursor = 0
    for match in _QUOTED.finditer(text):
        prefix = text[cursor:match.start()]
        value = match.group()[1:-1]
        visible = _BACKGROUND.sub("。", prefix)
        parts.append(visible)
        if any(m.end() == len(prefix) for m in _BACKGROUND.finditer(prefix)):
            parts.append("。")
        elif _ADOPT.search(visible):
            adopted, _ = _split_reference(value, FINDING_VERSION)
            parts.append("。" + _BACKGROUND.sub("。", adopted) + "。")
        elif _EVALUATE.search(value) or _FINDING_ACTION.search(value) or _REFERENCE.search(value):
            parts.append("。")
        else:
            parts.append(match.group())
        cursor = match.end()
    parts.append(_BACKGROUND.sub("。", text[cursor:]))
    return "".join(parts)


def _evaluation_label(match, version):
    value = match.group()[1:-1]
    if _MODEL_TABLE.search(value) or _STRUCTURED.search(value):
        return value
    if version >= 5:
        # 只补回由引号外的生成来源直接限定的对象。模型担任核对者不证明它生成了清单。
        source = _BEFORE_LABEL.search(re.sub(r"[^\S\r\n]+", "", match.string[:match.start()]))
        if source:
            target = source.group() + value
            if _MODEL_TABLE.match(target) or _STRUCTURED.match(target):
                return value
    return " "


def semantic_judgment(text):
    actions = re.compile(
        r"逐(?:段|条|项|句).{0,12}(?:核对|核实|解读|分析|对比|比对|判断|解释|比较|梳理|评估|审查)"
        r"|(?:理解|解释|研判|解读|权衡|判断|推断|归纳|评估|分析|梳理|对照|比较|对比|提炼|总结|综合|核定|界定|厘清|设计|评审|审查|审阅|复盘|整理|汇总)"
        r".{0,20}(?:语义|原意|含义|冲突|矛盾|差异|依据|证据|边界|规则|策略|要求|义务|条款|范围|职责|需求|风险|决策|结论|报告|方案|架构|讨论|适用性|取舍)"
        r"|(?:证据|条款|需求|语义|规则|范围|风险|策略|义务|决策|架构|职责|冲突|歧义)(?:的)?(?:分析|判定|评估|审查|理解|取舍|解读|复核|解释|比对|拆分|归纳|梳理)"
        r"|(?:合并|整合|归并|汇集|汇总|综合).{0,15}(?:意见|主张|分歧|观点)|(?:采纳理由|可信度排序|保留分歧|判断正误)"
        r"|(?:interpret|reconcile|assess|compare|analy[sz]e|evaluate)\b.{0,40}\b(?:requirements?|policies|evidence|scope|conflicts?|obligations?|reports?|risks?)\b", re.I)
    for part in clauses_of(text):
        current = re.sub(r"^(?:不改(?:动)?|不修改|无需修改)代码(?:但|只|仅)?", "", part.strip())
        if re.match(r"仅引用|历史引用|只引用|不要|无需|不必|不得|禁止|不做", current):
            continue
        if re.fullmatch(r"(?:仅|只|请|只需|仅需)*(?:调整|更改|修改|统一|修正|纠正|修复|校正)[^并且和另同时]{0,30}(?:格式|排版|字号|字体|错字|错别字|标点)", current):
            continue
        if actions.search(_QUOTED.sub(" ", current)):
            return True
    return False


def intake(text, *, finding_version=FINDING_VERSION):
    direct, reference = _split_reference(text, finding_version)
    from .routing import risk_text
    direct_risk = risk_text(direct)
    intent = _intent(direct_risk)
    facts = {key: bool(re.search(pattern, intent, re.I)) for key, pattern in PATTERNS.items()}
    for key, value in changed_limits(direct_risk).items():
        facts[key] = facts.get(key, False) or value
    # 是否需要独审取决于判断义务。仅判断当前请求，避免把引文当作要求。
    if finding_version >= 6:
        facts["require_review"] |= semantic_judgment(direct_risk)
    facts["reuse"] = reusable(direct_risk)
    facts["delegated_topology_required"] = delegated(direct)
    request = _specialist_requests(direct) if finding_version >= 4 else direct
    evaluation = (_QUOTED.sub(lambda m: _evaluation_label(m, finding_version), request)
                  if finding_version >= 4 else request)
    facts["finding"] = _finding_requested(risk_text(request), finding_version)
    facts["generated_artifact"], facts["artifact_uncertain"] = artifact_intent(evaluation)
    return dict(original=direct, reference_only=bool(reference), facts=facts,
                mode=semantic_review.decision(facts), authority=False)


def check(name, status, reason, blocks, step, evidence=()):
    return dict(id=name, status=status, reason=reason, evidence=list(evidence),
                blocks=[] if status in ("pass", "not_applicable") else list(blocks), next=step)


def authority(action, grant, now):
    """操作前由宿主提供可信时钟及已核实授权。只比较范围，不执行。"""
    try:
        fields = ("project", "target", "operation", "data", "currency")
        valid = (grant["verified"] is True and grant["revoked"] is False
                 and semantic_review.present(grant, *fields, "source", "recovery")
                 and all(grant[k] == action[k] for k in fields)
                 and datetime.fromisoformat(grant["start"]) <= now < datetime.fromisoformat(grant["expires"])
                 and all(type(n) is int and n >= 0 for n in (action["cost"], grant["remaining"]))
                 and action["cost"] <= grant["remaining"])
        if action["operation"] == "external_review":
            valid = (valid and grant["integration"] is True and action["thread"]
                     and grant["threads"] == [action["thread"]]
                     and action["material"] and grant["material"] == action["material"])
        return "pass" if valid else "fail"
    except (TypeError, ValueError, KeyError, AttributeError):
        return "unknown"


def evaluate(context, adapters=None, *, now=None):
    checks = []
    result = dict(version=1, checks=checks, may_publish=False, authority=False,
                  visibility="仅观察本次命令及已记录事件，未观察到会话中间过程")
    try:
        if type(context["version"]) is not int or context["version"] != 1 or not isinstance(context["facts"], dict):
            raise ValueError
        facts = context["facts"]
        if not facts or any(type(v) is not bool for v in facts.values()) or facts.get("unknown"):
            raise ValueError
        result["review"] = semantic_review.evaluate(context)
        checks.extend(result["review"]["checks"])
        if facts.get("design_only") or facts.get("register_only"):
            checks.append(check("scope", "fail", "仅授权设计或登记", ["implementation"], "留在授权范围"))
        if facts.get("design"):
            design = context.get("design", {})
            ready = semantic_review.present(design, "unit", "input", "expected", "counterexample",
                                            "order", "forbidden", "handoff")
            checks.append(check("design", "pass" if ready else "unknown", "检查可执行设计",
                                ["implementation"], "补最小验证单元与后继条件"))
        if context.get("action") is not None or facts.get("external"):
            status = authority(context.get("action"), context.get("grant"), now or datetime.now(timezone.utc))
            checks.append(check("authority", status, "按对象、期限、预算、撤回及线程核对",
                                ["external"], "临近动作复核真实原件"))
        for name in context.get("required_modules", []):
            try:
                answer = (adapters or {})[name](copy.deepcopy(context))
                rows = answer["checks"]
                if (type(answer["version"]) is not int or answer["version"] != 1 or answer.get("may_publish") is not False
                        or not isinstance(rows, list) or not rows
                        or len({r["id"] for r in rows}) != len(rows)
                        or any(not semantic_review.present(r, "id", "reason") or not isinstance(r["next"], str)
                               or r["status"] not in ("pass","fail","unknown","not_applicable")
                               or not isinstance(r["blocks"], list) or not isinstance(r["evidence"], list)
                               or (r["status"] == "pass" and not r["evidence"])
                               or (r["status"] in ("fail","unknown") and not r["blocks"]) for r in rows)):
                    raise ValueError
                checks.extend(dict(r, module=name) for r in rows)
            except Exception:
                checks.append(dict(check(name, "unknown", "判断器未接入或回执无效", [name],
                                         "核对版本和分项原件"), module=name))
    except (KeyError, ValueError, TypeError, AttributeError):
        checks.append(check("context", "unknown", "缺事实或不支持的版本", ["conclusion"], "补事实和来源"))
    return result


def candidate(project, record, state, delta):
    # 本机交接核对实际目录。仅保留逻辑指纹，不写绝对路径。
    stat = project.stat()
    return dict(tree=digest(encoded([stat.st_dev, stat.st_ino, project.name])),
                base=record["baseline"]["head"], revision=digest(encoded(delta)),
                scope=digest(encoded([record, [e for e in state["events"] if e["kind"] == "amend"
                                              or e.get("revision") or e.get("payload", {}).get("kind") == "facts"]])))


SPECIALIST_SIGNALS = {"finding": "pdi", "generated_artifact": "llm-artifact-evaluator"}


def amendment_facts(event, record=None):
    """与开工一样分别判读原话和分项。来源、理由及反例不作委托。"""
    facts = _amendment_text(event["accept"] or "", event, record)
    if "original" in event:
        facts.update({k: True for k, v in _amendment_text(event["original"], event, record).items() if v})
        for name in event["signals"]:
            facts[name] = True
    return facts


def obligations(text):
    facts = intake(text)["facts"]
    return [name for key, name in SPECIALIST_SIGNALS.items() if facts[key]]


def snapshot(record, state, current, event, risks=(), adapters=None, material=()):
    route = record["route"]
    if "intake" not in route:
        return dict(status="历史记录不足", independent_review=None, may_publish=False)
    facts = route["intake"]["facts"].copy()
    facts["external"] = route["external"]
    if material or reusable(record["goal"]):
        facts["reuse"] = True
    # 新版语义判断在开工路由已冻结。重放旧条件不追加新义务。
    for condition in record["plan"]["criteria"]:
        facts.update({k:True for k,v in intake(condition, finding_version=5)["facts"].items() if v})
    inherited = record["plan"].get("predecessor")
    if inherited:
        facts.update({k: True for k,v in inherited["packet"].get("risk_facts", {"unknown": True}).items() if v})
    history, triggers, corrections = [], [], []
    for path in material:
        triggers.append(dict(event=event, added=["reuse"], source=path))
    modules = set(record.get("controls",{}).get("modules",[]))
    design = {}
    for i, e in enumerate(state["events"], 1):
        if e["kind"] == "amend":
            found = amendment_facts(e, record)
            if e.get("scope_change"):
                triggers.append(dict(event=i, change=e["scope_change"], source=e["decision"]))
                if e["scope_change"]["weakening"]:
                    found["standard"] = True
            found["external"] = e["external"]
        elif e["kind"] == "observe":
            payload = e["payload"]
            if payload["kind"] != "facts":
                history.append(dict(payload, verified=e["verified"], source=e["evidence"]))
                continue
            found = payload["facts"]
            modules.update(payload.get("required_modules", []))
            design = payload.get("design", design)
        elif e["kind"] == "record" and e["outcome"] != "passed":
            repeated = any(c["case"] == [e["item"], e["entry"], e["input"]] for c in corrections)
            corrections.append(dict(event=i, case=[e["item"], e["entry"], e["input"]],
                                    original=e["observed"], evidence=e["evidence"],
                                    next="回查接口约定、根因和同类影响" if repeated else
                                    "列外部依赖和恢复条件" if e["outcome"] == "blocked" else "同例复现并保留正常对照"))
            continue
        else:
            continue
        active = sorted(k for k,v in found.items() if v)
        facts.update({k: True for k in active})
        triggers.append(dict(event=i, added=active, source=e.get("source") or e.get("evidence")))
    if risks:
        triggers.append(dict(event=event, paths=sorted(risks), next="核对真实含义，必要时 amend --high"))
    context = dict(version=1, session=record["id"], author=record["builder"], participants=[
        e["owner"] for e in state["events"] if e["kind"] == "record"],
        event=event, candidate=current, facts=facts, history=history, requirements=list(state["items"]),
        evidence=[e for e in state["events"] if e["kind"] == "record"], rules=route["intake"],
        required_modules=sorted(modules), design=design)
    result = evaluate(context, adapters)
    conflict = route["intake"].get("conflict") and (semantic_review.decision(facts) != "ordinary"
                                                           or facts.get("require_acceptance"))
    if conflict:
        result["checks"].append(check("review_policy", "unknown", "项目配置与默认风险审查冲突",
                                      ["semantic","admission","acceptance"], "由项目负责人核对项目配置与风险规则"))
    result.update(candidate=current, facts=facts, triggers=triggers, corrections=corrections,
                  policy="冲突待定" if conflict else "默认按风险分级",
                  pending=list(state["pending"]), event=event,
                  scope={k:dict(origin=v["source"], expected=v["expected"], owner=v["owner"],
                                status=v["status"]) for k,v in state["items"].items()})
    review = result.get("review", {})
    result["independent_review"] = review.get("independent_review")
    result["coverage"] = "仅当前范围" if any(v["status"] in ("deferred","replaced")
                                             for v in state["items"].values()) else "原范围及追加项"
    result["skill_evidence"] = {
        name: dict(selected=True, read=None, artifact=item.get("evidence"),
                   execution=item["status"], independently_verified=None)
        for name,item in state["items"].items() if name in ("pdi","llm-artifact-evaluator","review-heuristics")}
    result["assessment_source"] = dict(origin=record["plan"]["source"], time=record.get("registration",{}).get("started"),
                                       assumption="限已报事实，未观察的业务含义待执行者核实")
    result["gates"] = {key: "待核" if any(
        key in c["blocks"] or "conclusion" in c["blocks"] for c in result["checks"])
        else "未触发或已核" for key in ("semantic", "admission", "acceptance", "implementation")}
    result["can_finalize"] = result["gates"]["semantic"] != "待核"
    result["required_checks_pending"] = any(c["blocks"] for c in result["checks"]
                                            if c.get("module") or c["id"] in ("context","design"))
    result["can_implement"] = (result["can_finalize"] and result["gates"]["admission"] != "待核"
                               and result["gates"]["implementation"] != "待核" and not result["required_checks_pending"]
                               and (not risks or route["high"] or any(e.get("high") for e in state["events"])))
    return result


def clauses(route, skills):
    # 只取已验证来源。未观察到阅读和执行时不推断。
    sections = {"sge-governed-checkpoints": ("原始用户意图", "仅分类，不引入全套准入"),
                "dashboard-governance": ("核实状态后", "无需另建看板"),
                "contract-first-delivery": ("已有机器合同" if route.get("bound") else "其余任务", "按项目采纳范围"),
                "doc-system-kb-builder": ("Classify each", "临时状态留在看板"),
                "pdi": ("Trace the defect through contracts", "查因不能代替同例复验"),
                "llm-artifact-evaluator": ("Select a manually reviewed or project-designated golden",
                                           "不能从候选反推独立参照"),
                "review-heuristics": ("先独立推出最短反例和正常对照", "不代替独立判断")}
    outputs = {"sge-governed-checkpoints": "按原始目标分类并说明范围",
               "dashboard-governance": "核实任务归属、状态与下一步",
               "contract-first-delivery": "核对验收约定和正反例",
               "doc-system-kb-builder": "区分稳定知识和执行状态，核对知识影响",
               "pdi": "核查问题清单，保留根因、修复、同例和对照证据",
               "llm-artifact-evaluator": "评价结构化产物，保留原答、独立参照和比较结果",
               "review-heuristics": "按审查对象核对承诺、最短反例和正常对照"}
    result = {}
    for name in route["skills"]:
        marker, excluded = sections.get(name, (None, "不代替独立判断"))
        data = (skills[name] / "SKILL.md").read_bytes()
        lines = data.decode("utf-8-sig").splitlines()
        hits = [i for i, line in enumerate(lines)
                if marker and marker in line and not line.lstrip().startswith("#")]
        position = hits[0] if len(hits) == 1 else None
        source = route["skill_sources"][name]
        section = next((line for line in reversed(lines[:position]) if line.startswith("#")), None) if position is not None else None
        result[name] = dict(source=source["source"], file=name+"/SKILL.md", section=section,
                            version=source.get("version"), tree_sha256=source.get("tree_sha256"),
                            line=position+1 if position is not None else None, sha256=digest(data),
                            text=lines[position] if position is not None else "章节未定位，扩读原文",
                            reason=route["work"], excluded=excluded, stage="已定位" if position is not None else "待核",
                            owner="执行者", deadline="相应动作前", expected=outputs.get(name, "正反例、实际结果和证据位置"),
                            read=None, artifact=None, verified=None)
    return result


def observation(payload):
    from .common import require
    require(isinstance(payload, dict) and type(payload.get("version")) is int and payload.get("version") == 1
            and semantic_review.present(payload, "origin", "time"), "observation_source_required")
    require(datetime.fromisoformat(payload["time"]).tzinfo is not None, "observation_time_required")
    kind = payload.get("kind")
    if kind == "facts":
        require(isinstance(payload.get("design", {}), dict), "invalid_design")
        keys = set(intake("")["facts"]) | {"unknown", "external"}
        facts = payload["facts"]
        require(isinstance(facts, dict) and facts and facts.keys() <= keys
                and all(type(v) is bool for v in facts.values()), "invalid_observed_facts")
        modules = payload.get("required_modules", [])
        require(isinstance(modules, list) and all(isinstance(m, str) and m for m in modules),
                "invalid_modules")
    else:
        require(kind in ("reply", "review", "recheck", "waiver")
                and payload["phase"] in semantic_review.PHASES
                and semantic_review.present(payload, "actor")
                and isinstance(payload["candidate"], dict), "invalid_review")
    if kind in ("review","waiver","recheck"):
        require(payload.get("verdict") in ("pass","pending","block","suggestion")
                and (payload["verdict"] != "block" or semantic_review.present(payload, "issue"))
                and (kind != "recheck" or semantic_review.present(payload, "issue","response")),
                "invalid_review_verdict")
    require(not re.search(r"(?i)/(Users|home|private|tmp)/|Bearer\s+|(?:password|token|secret)\s*[:=]",
                          encoded(payload).decode()), "redact_observation")
