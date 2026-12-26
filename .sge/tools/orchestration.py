"""由可见事件重建义务。外部判断器仅由受信调用方提供。"""
import copy
import re
from datetime import datetime, timezone
from . import semantic_review
from .common import digest, encoded

PATTERNS = {
    "standard": r"(?:变更|放宽|修改|改变|降低|调整|取消|重定|替换).{0,10}验收(?:口径|条件|标准|门槛)|验收标准.{0,8}(?:放宽|变更)",
    "permission": r"(?:允许|禁止)覆盖.{0,6}(?:禁止|允许)覆盖|(?:修改|调整|变更|扩大|放宽|更改|改变|收紧).{0,4}权限",
    "identity": r"(?:变更|修改|切换|改变).{0,4}身份",
    "money": r"(?:变更|修改|调整|新增).{0,4}(?:金额|付费|预算)",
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


def intake(text):
    direct, _, reference = re.split(r"(附件[：:]|参考材料[：:])", text, 1) if re.search(
        r"附件[：:]|参考材料[：:]", text) else (text, "", "")
    from .routing import risk_text
    direct_risk = risk_text(direct)
    clauses = [s for s in clauses_of(direct_risk)
               if not re.match(r"\s*(?:仅引用|历史引用|只引用|不要|禁止修改|不得|不改变|不修改)", s)]
    intent = "。".join(clauses)
    facts = {key: bool(re.search(pattern, intent, re.I)) for key, pattern in PATTERNS.items()}
    facts["reuse"] = reusable(direct_risk)
    actionable = re.search("核查|改进|修复|纠正|评估|评价|复验|核对", intent)
    facts["finding"] = bool(actionable and re.search("问题清单|错误清单|多项发现", intent))
    facts["generated_artifact"] = bool(actionable and re.search(
        r"(?:模型|LLM|AI).{0,12}(?:清单|结构化|候选|产物|JSON|表格)", intent, re.I))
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


def obligations(text):
    facts = intake(text)["facts"]
    return [name for key, name in (("finding", "pdi"), ("generated_artifact", "llm-artifact-evaluator"))
            if facts[key]]


def snapshot(record, state, current, event, risks=(), adapters=None, material=()):
    route = record["route"]
    if "intake" not in route:
        return dict(status="历史记录不足", independent_review=None, may_publish=False)
    facts = route["intake"]["facts"].copy()
    facts["external"] = route["external"]
    if material or reusable(record["goal"]):
        facts["reuse"] = True
    for condition in record["plan"]["criteria"]:
        facts.update({k:True for k,v in intake(condition)["facts"].items() if v})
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
            found = intake(e["accept"] or "")["facts"]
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
                "doc-system-kb-builder": ("Classify each", "临时状态留在看板")}
    result = {}
    for name in route["skills"]:
        marker, excluded = sections.get(name, ("## ", "不代替独立判断"))
        data = (skills[name] / "SKILL.md").read_bytes()
        lines = data.decode("utf-8-sig").splitlines()
        position = next((i for i,s in enumerate(lines) if marker in s), None)
        result[name] = dict(source=route["skill_sources"][name]["source"], file=name+"/SKILL.md",
                            line=position+1 if position is not None else None, sha256=digest(data),
                            text=lines[position] if position is not None else "章节未定位，扩读原文",
                            reason=route["work"], excluded=excluded, stage="已定位" if position is not None else "待核",
                            owner="执行者", deadline="相应动作前", expected="正反例、实际结果和证据位置",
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
