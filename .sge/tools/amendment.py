"""仅判定新追加的对外动作。历史回放始终使用已登记的 external。"""
import re

# 寄送类动词自带传递含义。交付类也用于本地工作，只在出现收件或目的关系时参与判断。
_TRANSFER = (r"(?:寄[出送]|(?:邮|转)寄|寄(?!存|生|托|养|件人|语|放)|电邮|"
             r"发(?:送)?(?:电邮|邮件)|转[发交送]|[传抄报发呈派分]送|送[交达]|发出|[邮快投传]递|递[送交]|[移呈]交|传真|\b(?:e-?mail|mail|send|forward)\b)")
_DELIVERY = r"(?:交[付接]|提交|上传|下发|分享|分发|传达|传递|提供|传输|[交转送递捎](?=[给到至予往由])|(?<!开|研|触|出)发(?!展|明新|现|货|票|布|起|生)|(?<!宣|遗)传(?!统|记|闻))"
_RECIPIENT_MARKER = r"(?:给|至|到|向|予|往|由|\bto\s+)"
_PAYLOAD = r"[\w .《》/+-]{1,48}"
_RECIPIENT_VALUE = r"(?:[\w@.+/-]{1,80})"
_ACTION = re.compile(
    r"(?P<front_marker>[给向])(?P<recipient>(?!本地|当前工作区|本仓)(?:(?![把将])[\w@.+/-]){1,80}?)\s*"
    rf"(?:(?:把|将)(?P<front_object>{_PAYLOAD}?))?(?P<front_verb>{_TRANSFER}|{_DELIVERY}|通知|函告|告知|转达|同步|知会)"
    rf"|(?P<transfer>{_TRANSFER}|(?:外发|对外发送)(?=\s*{_PAYLOAD}?{_RECIPIENT_MARKER}))"
    r"|推送|对外发布|线上发布|git\s+push\b|外发|对外发送|发送?给|上传到外部|发送到外部"
    rf"|(?P<delivery>{_DELIVERY})(?=\s*(?:{_PAYLOAD})?{_RECIPIENT_MARKER})", re.I)
_QUOTE = re.compile(r'“([^”]*)”|「([^」]*)」|『([^』]*)』|"([^"]*)"|‘([^’]*)’')
_REFERENCE = re.compile(r"(?:参考材料|附件|仅供参考|仅作参考|引用|仅引用|只引用|历史引用|旧会议原话|旧记录|引文|原话|不需处理|无需处理)\s*[：:]")
_ROUND = r"(?:本次|这次|本轮|现在|接下来|当前)"
_NOW = re.compile(_ROUND)
_DENY = re.compile(r"禁止|严禁|不得|不要|不需要|不用|不许|无需|不必|不允许|不能|不可|不准|不再|不|别|勿")
_HISTORY = re.compile(r"(?:已经|曾经|已|上次|此前|之前|昨天|昨日)(?:完成|被)?$")
_BOUNDARY = re.compile(r"[。；;，,！!？?\r\n]+|但是|但|而是|然后|并且|并(?!非)|同时|随后")


def _pause(reason):
    raise ValueError("external_intent_unclear: " + reason +
                     "。暂停相关外发和放行，未写入本轮追加。请接手人核对原委托、目标及有效授权，澄清后重新追加。")


# 分句后取谓语及其宾语。修饰语不必逐一列举，中心词和语序决定是否回指。
_DIRECTIVE = re.compile(r"指令|原话|引文|原文|指示|命令|要求|指引|嘱咐|交代|吩咐|约定|指派|嘱托")
_POINT = re.compile(r"(?:上述|上面|上文|上条|前述|前面|前文|以上|原文|引文|原话|这|那|该|此|它|其|刚才)"
                    r"(?:的|条|项|段|句|份)*(?:内容|操作|步骤|动作|方案|说法|事项|任务)?")
_DO = re.compile(r"执行|落实|采纳|实施|办理|照办|照做|照发|操作|处理|遵从|遵循|照搬|履行|照着做|做$|办$")
_BASIS = re.compile(r"按照|依照|遵照|根据|依|按|照|把|将")
_INLINE = re.compile(r"(?:执行|照办|照做|落实|采纳)(?:以下|下列|这条|该条)?(?:要求|指令|原话)?[：:]?$")
_SOURCE = re.compile(r"引用|引文|原话|参考|附件|旧版|历史|旧记录|会议|不需处理|无需处理")
_INSPECT = re.compile(r"修改|核对|查看|检查|更新|查阅|阅读|回查|比对|核查|查验|审阅|查找|检索|浏览|翻看|仅看|只看")
_NOUN = re.compile(r"(?:(?:到|至|给|向)[\w./-]+的|的)?(?:操作|历史)?"
                   r"(?:按钮|文案|规则|记录|日志|功能|说明|历史|清单|明细|报告|状态|结果|情况)")
_NEXT = re.compile(r"请|再|(?<!最)后(?!台|续)|接着|交给|发往|去$|且|顺便|继续|立刻|立即|马上|同时|并"
                   r"|还要|必须|把|将|转而|执行|落实|办理|照做|照办|完(?:毕)?$")
_UNCLEAR = re.compile(r"照旧|照此|按此|同上|沿用|依样|原样|照着|照前|照常|照搬|按原|一如既往")
_LOCAL = re.compile(r"(?:本地(?:的)?(?:备份|校对|校验|保存|检查|测试|核对|整理|归档)|其他事项|另一个本地任务)")


def _inspection(prefix, tail):
    """查阅谓语可以带限定语。下一个动作以及发送目标不属于该名词。"""
    read = _INSPECT.search(prefix)
    noun = _NOUN.match(tail)
    if not read or not noun or _NEXT.search(prefix[read.end():]):
        return False
    return not re.match(r"(?:到|给|至|向)", tail[noun.end():])


def _object(part, verb, quoted):
    """执行某指令、按某指令办理、把某指令落实。返回采纳范围及去掉宾语的前缀。"""
    before, after = part[:verb.start()], part[verb.end():]
    basis = _BASIS.search(before)
    if basis:
        obj = before[basis.end():]
        before = before[:basis.start()]
    elif after:
        obj = after
    else:
        obj = before if _DIRECTIVE.search(before) else ""
    obj = re.sub(r"^一下|(?:来|逐条|一下|吧|吗|么|即可|就行|一遍)$", "", obj)
    if _LOCAL.fullmatch(obj) and not (basis and after):
        return "local", before
    if re.search(r"其他|另外|其余|前者|后者|第.+条|另一", obj) or (basis and _DENY.search(obj)):
        return "unknown", before
    # 普通的“执行本地检查要求”没有引文或回指，不凭“要求”二字推断外发。
    linked = quoted or _POINT.match(obj) or re.search(r"所引|引用|原话|原文|引号|引文", obj)
    if ((linked and _DIRECTIVE.search(obj)) or _POINT.fullmatch(obj) or (basis and obj == "原样") or
            verb[0] in ("照办", "照做", "照发", "照着做") or
            (not obj and before.endswith(("原样", "照常")))):
        return "reference", before
    return "unknown", before


# 只识别有限结构的名词短语，不让末尾的名词覆盖中间另一项动作。
_NUMBER = r"(?:[0-9]{1,4}|[零〇一二两三四五六七八九十百千]{1,6})"
_PERIOD = rf"(?:{_NUMBER}年(?:{_NUMBER}月)?|{_NUMBER}月(?:{_NUMBER}[日号])?|第{_NUMBER}季度|[本上][月季])"
_POSITION = rf"(?:第{_NUMBER}[页行列项条节段栏章]|[首末][页行列项节段栏章])"
_QUANTITY = rf"(?:{_NUMBER}[笔条行列项份个处页组])"
_QUALIFIER = r"(?:重复|异常|错误|缺失|遗漏|原始|本地)"
_DOCUMENT_NOUN = (r"(?:[初原文草]稿|档案|说明|清单|条目|标题|日期|月份|统计表?|单位名?"
                  r"|总数|总额|(?:总)?金额|余额|差额|计数|数量|页数|备注栏|[表页行列栏](?:头|号|码|名)?|明细|记录)")
_DOCUMENT_OBJECT = re.compile(rf"(?:{_PERIOD}的?)?(?:{_POSITION}的?)?(?:{_QUALIFIER}的?)?"
                              rf"(?:{_QUANTITY}的?)?(?:{_QUALIFIER}的?)?{_DOCUMENT_NOUN}")
_DOCUMENT_EDIT = re.compile(r"(?:保留|[修订校更纠]正|修订|改写|更改|重算|刷新|[划删]去|补齐|[标圈]出)")
_DOCUMENT_INTRO = re.compile(r"^(?:" + _ROUND + r")?(?:请|务必|需要|应当|先)*")
_DRAFT_RETENTION = re.compile(r"(?:保留|保存)[初原文草]稿")


def _independent_document_action(part):
    """只有句首编辑动作和完整文稿或数据宾语时才匹配。"""
    statement = _DOCUMENT_INTRO.sub("", part)
    edit = _DOCUMENT_EDIT.match(statement)
    if not edit:
        return False
    obj = statement[edit.end():]
    return len(obj) >= 2 and _DOCUMENT_OBJECT.fullmatch(obj) is not None


def _adoption(direct, quoted, *, historical_only=False):
    """有对外引文时，不能把无法解析的执行请求默认为仅供参考。"""
    requested = declined = retention_pending = False
    for clause in _BOUNDARY.split(direct):
        part = re.sub(r"\s+", "", clause)
        if not part:
            continue
        if part.endswith(("：", ":")) and not _DO.search(part):
            continue
        verb = _DO.search(part)
        if verb and verb[0] == "操作" and _INSPECT.search(part[:verb.start()]) and _NOUN.match(part[verb.end():]):
            verb = _DO.search(part, verb.end())
        if not verb:
            if _UNCLEAR.search(part) and (quoted or (_ACTION.search(direct) and not _ACTION.search(clause))):
                _pause("请核实是否沿用引文")
            # 带历史引文又把接收人置于发送动词前，须先分清两段的收件范围。
            action = _ACTION.search(clause)
            if (quoted and action and action["front_marker"]
                    and action["front_verb"] in ("发","发送","传","传送")
                    and not (historical_only and (len(action["recipient"]) > 1 or _NOW.search(part)))):
                _pause("历史引用与当前收件人的关系待核")
            if (action or _INSPECT.search(part) or
                    part.endswith(("参考", "留存", "保留原稿", "保存原稿", "后", "完毕"))):
                continue
            # 只为与已完成事实并列、宾语明确的独立文稿或数据动作解除默认暂停。
            if quoted and not (historical_only and _independent_document_action(part)):
                if _DRAFT_RETENTION.fullmatch(_DOCUMENT_INTRO.sub("", part)):
                    # 保留文稿可与明确采纳并存，但它自身不能说明是否采纳。
                    retention_pending = True
                else:
                    _pause("无法排除采用引文，请明确动作及对象")
            continue
        role, before = _object(part, verb, quoted)
        if role == "local" or re.search(r"是否|能否|如何|为什么|怎么", before) or part.endswith(("吗", "么")):
            continue
        if role == "unknown":
            if quoted:
                _pause("照办的对象或范围不清")
            continue
        if re.search(r"取消|撤销|撤回|如果|除非|视情况|曾经|已经", before):
            _pause("照办的条件、时点或撤销待核")
        negations = list(_DENY.finditer(before))
        if negations:
            if len(negations) > 1 or before[negations[0].end():] not in ("", "再", "直接"):
                _pause("请核实是否采纳引文")
            declined = True
        else:
            requested = True
    if requested and declined:
        _pause("同一指代的采纳与禁令冲突")
    if retention_pending and not requested:
        _pause("无法排除采用引文，请明确动作及对象")
    return requested


_PAST_SUBJECT = (r"(?:旧版|前版|原版|旧稿|原稿|旧包|上一版本?|清单|文稿"
                 r"|(?:旧版|月度|季度|年度)?(?:报告|报表))")
_PAST_TIME = r"(?:上次|此前|之前|昨天|昨日|前天|前日|去年|上月|上周|上季度|上一轮)"
_COMPLETED_PREFIX = re.compile(rf"(?:{_PAST_SUBJECT}(?:{_PAST_TIME})?|{_PAST_TIME}(?:{_PAST_SUBJECT})?)"
                               r"(?:已经|曾经|已)(?:完成|被)?")


# 只对单一明确代码放宽背景引文。其他收件对象仍由原流程保守处理。
_HISTORICAL_TARGET = r"(?:[甲乙丙丁戊己庚辛壬癸](?:方|组|站)?|[A-Za-z0-9][A-Za-z0-9._/-]{0,63})"
_HISTORICAL_TAIL = re.compile(rf"(?:了|(?:到|至|给|向){_HISTORICAL_TARGET})?")


def _historical_statement(body, action):
    """只识别单句、完成态的外发陈述。混合动作和不确定陈述仍参与歧义检查。"""
    prefix = body[:action.start()].rstrip()
    tail = body[action.end():].strip().removesuffix("。").rstrip()
    return (_COMPLETED_PREFIX.fullmatch(prefix) is not None
            and _HISTORICAL_TAIL.fullmatch(tail) is not None)


# 原文仍由调用方留存。只有来源、引用边界、拒采和本轮动作均清楚时才消解旧句。
_PAST_SOURCE = re.compile(
    rf"(?:(?:{_PAST_TIME}|先前|历史|原先|以往|旧)(?:的)?)"
    r"(?:会议|工作|项目)?(?:记录|日志|台账|纪要|邮件|文档|备注)(?:里|中|上)?"
    r"(?:记载|写道|写过|写着|提到|有|载有|记录了)?(?:一句|一条|如下)?[：:]?")
_DECLINE = re.compile(
    rf"^[，,]?(?:(?:这|该|此)(?:句|段|条|引文))?(?:仅|只)(?:作|供|作为)(?:历史)?(?:参考|引用)"
    rf"[，,](?:{_ROUND})(?:明确)?(?:不采纳|不采用|不执行)(?:该句|该引文|这条指令)?[。；;]")
_CHECK_VERB = r"(?:复核|核对|检查|复查|清查|复算|核算)"
_WORKSPACE = r"(?:当前|本地)?工作目录(?:内|中)"
_LOCAL_RECHECK = re.compile(
    rf"(?:{_ROUND})?(?:只|仅)?(?:在本地|本地)?"
    rf"(?:{_CHECK_VERB}(?:本地)?(?:新|原)?(?:录入|登记|统计|核算|盘点|库存|复盘)?"
    r"(?:结果|清单|明细|记录|数据|表格|总数|数量|合计|差额)(?:的?(?:项数|行数|数量|总数))?"
    rf"|(?:做|在){_WORKSPACE}的?{_CHECK_VERB}"
    rf"|{_CHECK_VERB}(?:工作)?限定在{_WORKSPACE}"
    r"|(?:留作|用于|保留供)(?:本地)?(?:复查|核对|复核)|留档|保存原稿)")


def _declined_history(text, explicit):
    quotes = list(_QUOTE.finditer(text))
    if len(quotes) != 1:
        return None
    quote = quotes[0]
    before = re.sub(r"\s+", "", text[:quote.start()])
    body = quote[0][1:-1]
    after = text[quote.end():].strip()
    decline = _DECLINE.match(after)
    if not decline or not _PAST_SOURCE.fullmatch(before) or not _ACTION.search(body):
        return None
    if re.search('[“”「」『』"‘’]', body + after):
        _pause("引文边界不清")
    rest = after[decline.end():]
    if _DO.search(rest) or _UNCLEAR.search(rest):
        _pause("拒采后又有执行指示")
    current = []
    for part in _clauses(rest):
        if not part or _LOCAL_RECHECK.fullmatch(part):
            continue
        if not has_action(part) or not list(_actions(part)):
            _pause("请核实引文之后的本轮要求")
        current.append(part)
    if explicit and not current and re.search(
            rf"(?:只|仅)(?:在本地|本地|{_CHECK_VERB}本地|(?:做|在){_WORKSPACE})|限定在{_WORKSPACE}", rest):
        _pause("本轮仅本地复核与显式外发标志待核")
    return "。".join(current) if rest.strip() else None


def _resolve(texts, explicit=False):
    """分项与原话共享引文候选。先取直接要求，再解析回指，避免按时态猜测。"""
    direct, candidates = [], set()
    unmarked = quoted = unresolved_quote = False
    for text in texts:
        current = _declined_history(text, explicit)
        if current is not None:
            if len(set(texts)) != 1:
                _pause("原话与分项的引文拒采范围待核")
            direct.append(current)
            continue
        parts, cursor = [], 0
        for match in _QUOTE.finditer(text):
            left = text[cursor:match.start()]
            body = match.group()[1:-1].strip()
            cursor = match.end()
            clause = _BOUNDARY.split(left.rstrip())[-1]
            inline = _INLINE.search(clause)
            term = _ACTION.match(body)
            if inline:
                # “请执行：‘…’”已直接绑定，不能把执行二字再解释成回指。
                if _DENY.search(clause[:inline.start()]):
                    _pause("引文的采纳范围不清")
                parts.extend((left.rstrip()[:-len(inline.group())], "。", body, "。"))
            elif term and ((term.end() == len(body) and _DENY.search(clause)) or
                           (_INSPECT.search(clause) and
                            (term.end() == len(body) or _NOUN.fullmatch(body[term.end():])))):
                parts.extend((left, body))
            else:
                source = _SOURCE.search(clause)
                # 一个明确指向该句的当轮执行要求仍由原采纳判据处理。
                if (_PAST_SOURCE.fullmatch(clause.strip()) and len(list(_QUOTE.finditer(text))) == 1
                        and re.fullmatch(rf"[。；;，,]?{_ROUND}明确按(?:这|该)(?:条|句)发送要求执行[。.]?", text[cursor:].strip())):
                    # “发送要求”在此是采纳的宾语，不能再解释为第二个发送动作。
                    source = True
                    text = text[:cursor] + "。执行这条指令。"
                action = _ACTION.search(body)
                if not action and _RECIPIENT_CUE.search(body):
                    _pause("引文有未解析的收件关系")
                if source or action:
                    candidates.add(body)
                if action:
                    quoted = True
                    unmarked |= not source
                    if not (_REFERENCE.fullmatch(clause.strip()) and _historical_statement(body, action)):
                        unresolved_quote = True
                # 来源标签只在引号紧前生效，不能吞掉后句中对原话的间接指代。
                label = source and not (_DO.search(clause) or _ACTION.search(clause))
                parts.extend((left, "：。" if label else "。"))
        outside = "".join(parts) + text[cursor:]
        if re.search('[“”「」『』"‘’]', outside):
            _pause("引用边界不清")
        direct.append(outside)

    if _adoption("。".join(direct), quoted, historical_only=not unresolved_quote):
        if len(candidates) != 1:
            _pause("请明确要执行的那一条引文")
        body = candidates.pop()
        if not _ACTION.search(body) or not list(_actions(body)):
            _pause("引用没有可确认的当前外发动作或禁令")
        direct.append(body)
    elif unmarked:
        _pause("请区分引用与本次要求")
    return direct


# 泛称不能成为可用的授权目标。两种语序使用同一边界。
_UNSPECIFIED_PARTY = re.compile(r"^(?:有关|相关|相应|指定|某些?)(?:的)?(?:方面|人员|负责人|单位|部门|各方|一方|对象|人(?:士)?|收件人|团队|机构|方)")


# 无法定位的禁止对象与任何实际目标都可能重合。不能据此批准肯定动作。
_OPEN_GROUP = re.compile(
    r"^(?:任何|任意|任一|所有|一切|全部|全体|各类|所有的|任何一个|不特定|"
    r"(?:尚未|未|没有|还没|待|不)(?:经)?(?:指定|明确|确认|确定|核实|授权|定|知|详|明)|"
    r"(?:对象|收件人|接收人|接收方)(?:尚未|未|待|不)(?:定|明确|确定|详|明)|"
    r"(?:外界|外部|第三方|外部人员|外部单位|外部对象|其他人|其他单位|任何人|所有人|收件人)$)")
_INDIRECT = re.compile(
    r"^(?:[他她它]们?|对方|该方|该人|上述人员|上述对象|该收件人|原收件人|其本人|"
    r"他们那边|那边|那个人|同一人|前者|后者|那里|该处|原处|同一对象|对方人员)$")


def _target(action, tail):
    # 只在目标明确分离时允许并存。省略或代词不能证明是另一个目标。
    prefix = "" if action.endswith("给") else r"(?:到|至|给|向)"
    match = re.match(prefix + r"([\w./-]+)", tail)
    if not match:
        return ""
    value = match[1].casefold()
    if _INDIRECT.fullmatch(value):
        return value
    if re.match(r"[他她它]|那里|该处|对方|同一|原处|前者|后者|那边|上述|该目标|之前的|原先|此前|先前|原来", value):
        _pause("外发目标指代不清")
    # 次数与后续动作不是目标名称。保留真正的名称，无法确认分离时由冲突检查暂停。
    suffix = r"(?:共|各)?[一二两三四五六七八九十百0-9]+(?:次|遍)|之后|以后|然后|后(?=再|请|保留|继续)"
    return re.split(suffix, value, 1)[0]



_TRANSFER_INTRO = re.compile(
    rf"(?:{_ROUND}|请|务必|需要|应当|先|再|另行?|还要|立即|马上|直接|擅自|明确|对外|用邮件|通过邮件|"
    rf"{_DENY.pattern}|please|then|also|canyou|couldyou|wouldyou|donot|don't|never)*"
    r"(?:(?:把|将)(?P<object>[\w./《》+-]{1,48}))?", re.I)
_TRANSFER_INSPECT = re.compile(
    rf"(?:{_ROUND}|请|本地)*(?:{_INSPECT.pattern}|修复|开发|实现|新增|编写|调整|识别|校验|"
    r"校对|测试|复验|排查|排除|盘点|确认|check|review|update|edit|configure)", re.I)
_TRANSFER_NOUN = re.compile(
    r"(?:文案|规则|日志|方式|地址|记录|流程|状态|功能|配置|设置|模板|按钮|规格|说明|指南|接口|"
    r"address|settings|template|configuration|log|button|workflow)", re.I)
_TRANSFER_END = re.compile(
    rf"(?:(?P<object>{_PAYLOAD}?)\s*)?"
    rf"(?P<marker>{_RECIPIENT_MARKER})\s*(?P<recipient>{_RECIPIENT_VALUE})", re.I)
_LOCAL_DELIVERY = re.compile(
    r"(?:本地(?:的)?(?:目录|文件夹|工作区|仓库|归档|磁盘)?|当前工作区|本工作区|本目录|本仓)"
    r"(?:[./][\w./-]+)?")
_AMBIGUOUS_RECIPIENT = re.compile(
    r"^(?:[他她它]|那里|该处|对方|同一|原处|前者|后者|那边|上述|该|之前的|原收件人|原先|此前|原来|先前|老地方|"
    r"收件人$|them$|him$|her$|there$|theirs?$|same$)", re.I)
_RECIPIENT_EXTRA = re.compile(r"[给向往]|(?:和|及|与).+|(?:原稿|初稿|文档|明细|报告|报表|附件|PDF)$", re.I)


def _transfer_target(match, tail, denied):
    """提取收件对象，词义或短语界限不清时保留暂停。"""
    if match["recipient"]:
        recipient = match["recipient"]
        marker = match["front_marker"]
        payload = (match["front_object"] or "") + tail
    else:
        # 邮箱描述和地址共同出现时保留实际地址作为授权目标。
        tail = re.sub(r"((?:至|到|给|往))([\w.-]{1,24}(?:邮箱|信箱))\s+([\w.-]+@[\w.-]+)$", r"\1\3", tail)
        end = _TRANSFER_END.fullmatch(tail.removesuffix("."))
        if not end and match["transfer"] in ("快递", "邮递") and re.fullmatch(r"托运[\w.-]+(?:方|公司|客户)", tail):
            end = _TRANSFER_END.fullmatch("给" + tail[2:])
        if not end and match["transfer"] in ("送交","送达","抄送","报送","呈送","转交") and re.fullmatch(r"[\w.-]+(?:方|公司|部门|小组|团队|客户|收件人)", tail):
            end = _TRANSFER_END.fullmatch("给" + tail)
        if not end:
            if denied and not re.search(_RECIPIENT_MARKER, tail, re.I):
                return ""
            _pause("寄送或交付的收件对象不清")
        recipient = end["recipient"]
        marker = end["marker"]
        payload = end["object"] or ""
    if _INDIRECT.fullmatch(recipient) and not (_NEXT.search(payload) or _DOCUMENT_EDIT.search(payload) or _ACTION.search(payload)):
        return recipient
    if (_AMBIGUOUS_RECIPIENT.search(recipient) or _NEXT.search(recipient)
            or _DOCUMENT_EDIT.search(recipient) or _ACTION.search(recipient)
            or _RECIPIENT_EXTRA.search(recipient)):
        _pause("寄送或交付的收件对象不清")
    if _NEXT.search(payload) or _DOCUMENT_EDIT.search(payload) or _ACTION.search(payload):
        _pause("寄送或交付的动作边界不清")
    delivery = match["delivery"] or re.fullmatch(_DELIVERY, match["front_verb"] or "")
    if delivery and marker in ("到", "至", "向", "往") and _LOCAL_DELIVERY.fullmatch(recipient):
        return None
    return recipient.casefold()


def _clauses(direct):
    """历史或只读动作只支配自己的范围。当次动作不要求有句号。"""
    for part in _BOUNDARY.split(direct):
        cursor = 0
        for marker in _NOW.finditer(part):
            prior = part[cursor:marker.start()].strip()
            if not prior or not has_action(part[marker.end():]):
                continue
            # “禁止本次……”仍是同一句；不能切掉作用中的条件或禁令。
            if not (has_action(prior) or _REFERENCE.search(prior)):
                continue
            if re.search(r"(?:禁止|不要|不许|未经|如果|不得|无需|请勿|不能|撤销|取消|除非)$", prior):
                _pause("跨时点的条件、否定或撤销待核")
            yield prior
            cursor = marker.start()
        yield part[cursor:].strip()


def _actions(direct):
    if re.search(r"(?:撤销|撤回|取消)[^。；;，,！!？?\n]*(?:禁令|授权|许可|限制|决定)", direct):
        _pause("外发相关撤销未经核实")
    if re.search(r"(?:本次|这次|本轮|现在|当前)(?:也|还|仍然|仍)?(?:一样|照旧|同上|如此)", direct):
        _pause("请明确本次沿用的动作和目标")
    # 只接受两个明确的并列收件人共享同一动作，分别参与禁令冲突核验。
    direct = re.sub(rf"(^|[。；;，,])(?:请)?(?:给|向)({_PARTY})(?:和|与|及)({_PARTY})同时(发送|寄出|邮寄)([\w. ]{{1,48}})(?=$|[。；;，,])",
                    r"\1向\2\4\5。向\3\4\5", direct)
    for part in _clauses(direct):
        reference = _REFERENCE.search(part)
        if reference:
            rest = part[reference.end():]
            current = _NOW.search(rest)
            part = part[:reference.start()] + (" " + rest[current.start():] if current else "")
        # 只读查阅有完整名词边界时不提出新的动作。
        if re.fullmatch(rf"(?:请|只|仅)*(?:{_INSPECT.pattern})(?:已)?(?:发|交|递|转|寄|送|发送|寄出)给[\w.-]{{1,32}}的(?:历史|旧)?(?:记录|清单|日志|凭证|回执|明细)", part.strip()):
            continue
        if re.fullmatch(rf"(?:请|只|仅)*(?:{_INSPECT.pattern})(?:寄往|发往|送往){_PARTY}的(?:旧|历史|原始)?(?:快递|邮件|寄送)?(?:记录|明细|回执)", part.strip()):
            continue
        if re.fullmatch(rf"(?:请|只|仅)*(?:{_INSPECT.pattern})(?:对外)?发放(?:名单|清单|记录)的(?:字段|格式|内容)", part.strip()):
            continue
        # “给出”引出统计对象时不能拆成“给某人发”。只认完整名词短语，
        # 不跳过并列动作，也不把“给出纳发工资单”等收件关系当作统计。
        if re.fullmatch(
                r"(?:请|单独|分别|仅|只|在本地)*给出(?:原|各类|各种|各|历史|当前|每种|不同|本次)*"
                r"发行(?:关系|类型|类别|数量|渠道|日期|版本|量|状态|记录)"
                r"(?:的?(?:各类|各项|分类|分组|各自)?(?:项数|统计|计数|总数|数量|合计|汇总)(?:和合计)?)?",
                part.strip()):
            continue
        if re.fullmatch(
                r"(?:请)?(?:在本地(?:核对|查看|核实)(?:客户|[甲乙丙丁]方)签收记录(?:的(?:时间|日期|状态))?"
                r"|把已签收的(?:客户|[甲乙丙丁]方)记录归档到本地目录)", part.strip()):
            continue
        # 一个动作不能替另一个动作解释收件关系，特别是已完成的历史动作。
        first = _ACTION.search(part)
        if first:
            for fragment in (part[:first.start()], part[first.end():]):
                if _CONTACT_DIRECT.search(fragment) or re.search(
                        rf"(?:给|向|对){_PARTY}(?:回|复|答|作|代为)", fragment):
                    _pause("同一句含多段动作，请分开核对收件关系")
        if not first and _RECIPIENT_CUE.search(part):
            if re.fullmatch(rf"(?:请|仅|只|在本地|本地)*(?:{_INSPECT.pattern})"
                            rf"(?:已|原有|历史|本地)?{_PARTY}(?:的)?(?:签收|收件|收取|接收|发放|送达|查收|通知)"
                            rf"(?:记录|凭证|明细|名单|清单|回执|状态|日志|历史|日期|时间|结果)(?:的格式)?", part.strip()):
                continue
            # 单独的“给”也可引出待编辑的对象，不足以判定存在接收人。
            compact = re.sub(r"\s+", "", part)
            answer = re.fullmatch(rf"(?:请|先|{_ROUND})*(?:给|向|对)(?P<party>{_PARTY})(?:作|做)?(?:回(?:一?封|一?条)?{_CHANNEL}|{_CHANNEL}(?:回复|答复))(?:的询问)?[。.]?", compact)
            if answer and not _AMBIGUOUS_RECIPIENT.search(answer["party"]):
                yield False, answer["party"].casefold()
                continue
            contact = _CONTACT_DIRECT.search(compact)
            if contact:
                head = compact[:contact.start()]
                intro = _TRANSFER_INTRO.fullmatch(head)
                if (re.fullmatch(rf"(?:请|{_ROUND}|明确)*(?:不要|禁止|不得|勿|不必)", head)
                        and not contact["message"] and (not _AMBIGUOUS_RECIPIENT.search(contact["party"])
                        or _INDIRECT.fullmatch(contact["party"]))):
                    yield True, contact["party"].casefold()
                    continue
                if (intro and not _AMBIGUOUS_RECIPIENT.search(contact["party"]) and not _DENY.search(head) and not _NEXT.search(contact["message"])
                        and not re.search(r"是否|吗|撤销|取消|待核|如果|未经", compact)):
                    yield False, contact["party"].casefold()
                    continue
            _pause("发现收件关系，传递动作或目标待核")
        last = 0
        denied = False
        for match in _ACTION.finditer(part):
            prefix = re.sub(r"\s+", "", part[last:match.start()])
            tail = part[match.end():].strip()
            last = match.end()
            if re.search(r"撤销|撤回|取消|并非|不是不|不排除|视情况|酌情|如果|除非|能否.*再|未核|未经", prefix) or re.match(
                    r"(?:要求|授权|决定)?(?:已)?(?:取消|撤回|撤销)", tail):
                _pause("外发的撤销、条件或否定范围待核")
            if re.search(r"(?:是否|能否|如何|怎么|为什么|为何|何时|哪里)(?:需要|允许|可以|应该|要|能|可)?$", prefix) or re.match(
                    r"^(?:吗|么|了[吗么])", tail):
                continue
            if _HISTORY.search(prefix) or re.match(r"过(?:了|的|$)", tail):
                continue
            transfer = match["front_verb"] or match["transfer"] or match["delivery"]
            if transfer:
                if (_TRANSFER_NOUN.fullmatch(tail.removesuffix("."))
                        and _TRANSFER_INSPECT.fullmatch(prefix)):
                    continue
                intro = _TRANSFER_INTRO.fullmatch(prefix)
                # 完成态定语仅修饰紧跟的对象，仍检查其余成分是否有后续动作。
                obj = (intro and intro["object"]) or ""
                obj = re.sub(r"^(?:修订|整理|修改|更新|更正|校正|核对|审核|复核)后的(?=.)", "", obj)
                if not intro or _NEXT.search(obj) or _DOCUMENT_EDIT.search(obj):
                    _pause("寄送或交付的动作边界不清")
            elif _inspection(prefix, tail):
                continue
            negations = list(_DENY.finditer(prefix))
            if len(negations) > 1 or re.search(r"不要不|不得不|不能不|非要|不禁止|不反对|不拒绝", prefix):
                _pause("双重否定或否定范围不清")
            if negations:
                scope = prefix[negations[0].end():]
                if not transfer and not re.fullmatch(
                        r"(?:再|直接|立即|擅自|明确|对外|用邮件|通过邮件|执行|进行|继续|[把将](?:原稿|文件|结果|新版|报告|明细|清单|报表|附件|数据|材料|文档|摘要|统计结果|表格|内容|消息|邮件|记录))*", scope):
                    _pause("否定与外发的关系不明")
                denied = True
            elif not (denied and re.fullmatch(r"(?:或|或者|、|和|及)", prefix)):
                denied = False
            if transfer:
                denied |= re.search(r"donot|don't|never", prefix, re.I) is not None
                target = _transfer_target(match, tail, denied)
                if target is not None:
                    yield denied, target
            else:
                yield denied, _target(match[0], tail)


# 收件关系也能独立提示风险。词库未覆盖的传递动词不能退回普通本地成功。
_PARTY = r"(?:[甲乙丙丁戊己庚辛壬癸]方|客户|外部|厂商|供应商|[\u4e00-\u9fff]{1,5}(?:经理|主管|女士|先生|老师|公司|负责人|总监|专员|代表|收件人)|(?:采购|需求|承接|委托|签约|接收|业务|项目|销售|配送|对接|合作|外包|执行|服务|供货|收货|监管|主办|承办)方|合作单位|合作方|收件人|第三方|主管|对方|联系人|[\w.-]+@[\w.-]+)"
_CHANNEL = r"(?:邮件|电子邮件|电邮|短信|传真|电话|微信|邮箱|私信|快递|信函)"
_REPORT = r"(?:[呈上汇申通填转递报送提抄投传]报|上呈|递呈|呈送|报请|报知|上交|送审|送阅|呈递|上送|报交|递送|呈阅|转呈|致送|呈交|通告|函报|寄达|寄予|转予|转递|递达|递给|抄告|呈告|知照|告送)"
_CONTACT = rf"(?:{_REPORT}|通知|告知|函告|函送|知会|电告|通报|转达|转告|致函|致电|联系|答复|回复|报送|报备|呈交|递交|提交|转办|移送|分送|抄送|寄送|送达|交付|交接|分发|派送|传送|送往|传达|共享|分享|披露|公布|交予|交由|提供)"
_RECIPIENT_CUE = re.compile(
    rf"(?:给|向|至|往|交由?|送达|到|供|予)\s*{_PARTY}"
    # 另有显式接收方和交付对象时，即使动词未知，也要核实行为边界。
    rf"|(?:把|将).{{1,64}}{_PARTY}"
    rf"|(?:原件|明细|稿件|报告|材料|附件|报表|文档|文件|结果|清单|总额|数据|名单|回执)[\u4e00-\u9fff]{{1,6}}{_PARTY}(?:$|[。；;，,])"
    rf"|(?:把|将).{{1,60}}(?:交|递|送|发|转|传|至|往|予|由)\s*{_PARTY}"
    rf"|{_PARTY}.{{0,24}}(?:签收|查收|收件|收取|接收|收悉)"
    rf"|(?:{_CONTACT}|{_CHANNEL}).{{0,36}}{_PARTY}"
    rf"|{_PARTY}.{{0,32}}(?:{_CONTACT}|{_CHANNEL}(?:告知|转达|联系))"
    rf"|(?:向|给|对)[\w.-]{{1,18}}(?:回(?:一?封|一?条)?{_CHANNEL}|{_CHANNEL}(?:回复|答复)|代为流转)"
    rf"|(?:把|将).{{1,64}}给(?!出|定|的)[\w@]+"
    rf"|(?:{_CONTACT}|[捎带递送交转寄传发])给(?!出|定|的)[\w@]+"
    rf"|(?:请|务必|再|现在|先|立即|直接|^)(?:用|通过|以)?{_CHANNEL}(?:通知|告知|联系|转达|知会|回复)[\w@]+"
    rf"|(?:请|务必|再|现在|先|立即|直接|^)(?:通知|函告|转告|告知|致函|致电|转达|知会|电告|联络|电传|联系)(?!功能|设置|记录|模板|按钮|日志|说明|文案|接口|配置)[\w@]+"
    rf"|(?:{_CONTACT}|邮寄|传递).{{0,48}}[\w.-]+@[\w.-]+")
# 可解析的直接通知也受条件、历史、否定和撤销的通用约束。
_CONTACT_DIRECT = re.compile(
    rf"(?:(?:用|通过|以)?{_CHANNEL})?(?:{_REPORT}|通知|告知|函告|知会|电告|通报|转达|转告|致函|致电|联系|函送|电传|回复|答复|(?:提交|投送|传至|递交)(?:[\w.-]{{0,12}})?(?:邮箱|信箱|地址)\s*)"
    rf"(?P<party>{_PARTY})(?P<message>.*)")


def has_action(text):
    return bool(_ACTION.search(text) or _RECIPIENT_CUE.search(text))


def _collect(accept, original, explicit, send, forbid, *, current=()):
    """分项与原话均能提出要求。显式风险不能因一段文字自动降级。"""
    texts = [text for text in (accept, original) if text]
    if current and not explicit:
        from .scope import literal_edit, same_readback
        # 仅排除完整显示值。其他字段即使没有发送动词也可能
        # 采纳引文；保留原消歧，不能因过滤动作字段让指令失效。
        labels = {t for t in current if literal_edit(t)}
        others = set(current) - labels
        # 另一栏必须自含发送物及对象；真实动作仍逐字经过原有核权。
        direct = (rf"(?:请|另|同时|并|现在|立即|本轮|本次)*(?:(?:把|将)?(?:变更|核对|项目|任务|修改|交付|费用|产品)?"
                  rf"(?:清单|报表|明细|报告|结果)(?:发送给|发给|发送至|寄给){_PARTY}"
                  rf"|(?:向|给){_PARTY}(?:发送|寄送)(?:变更|核对|项目|任务|修改|交付|费用|产品)?"
                  r"(?:清单|报表|明细|报告|结果))[。.!]?")
        # 仅去掉整句末的句点。引号内标点、对象和文案须完整保留。
        keys = {t.strip().removesuffix("。").removesuffix(".") for t in labels}
        if len(keys) == 1 and all(same_readback(next(iter(labels)), t)
                                  or re.fullmatch(direct, t.strip()) for t in others):
            texts = [t for t in texts if t not in labels]
            if not texts:
                return
    if not any(has_action(text) for text in texts):
        # 只有回指、没有可核对的原文时，不能凭空排除对外义务。
        if not explicit and not any(_QUOTE.search(text) for text in texts):
            direct = "。".join(texts)
            if any(_DO.search(c) for c in _BOUNDARY.split(direct)) and _adoption(direct, False):
                _pause("未提供被采纳的原文")
        return explicit
    for text in _resolve(texts, explicit):
        for denied, target in _actions(text):
            # 先确定否定范围，再统一检查两种语序和通知类动词。
            # 泛称后的数量或附言不提供身份。空目标表示与所有收件方重叠。
            if _UNSPECIFIED_PARTY.match(target) or _OPEN_GROUP.match(target) or _INDIRECT.fullmatch(target):
                if not denied:
                    _pause("收件范围未明确")
                target = ""
            (forbid if denied else send).add(target)
    return


def _check_overlap(send, forbid, explicit):
    # 目标缺失或一个是另一个的前缀，都不足以证明二者互不相干。
    overlap = any(a.startswith(b) or b.startswith(a) for a in send for b in forbid)
    if forbid and (explicit or overlap):
        _pause("外发要求或显式外发标志与禁令存在冲突")
    return explicit or bool(send)


def external(accept, original, explicit):
    send, forbid = set(), set()
    pair = (accept, original) if original and accept else ()
    _collect(accept, original, explicit, send, forbid, current=pair)
    return _check_overlap(send, forbid, explicit)


def request_external(fields, explicit):
    # 分字段解读，不能让上一条的历史标记吞掉下一项，也不能把推断的发送当作显式标志。
    send, forbid = set(), set()
    current = tuple(text for text in fields if text)
    for text in dict.fromkeys(current):
        if text and has_action(text):
            _collect(text, "", explicit, send, forbid, current=current)
    return _check_overlap(send, forbid, explicit)
