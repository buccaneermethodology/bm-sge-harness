"""Map work facts to independently callable public capabilities."""

import json
import re
from . import amendment, orchestration
from .common import encoded, load, require, script

CORE = "sge-governed-checkpoints"
BOARD = "dashboard-governance"
KB = "doc-system-kb-builder"
CONTRACT = "contract-first-delivery"
SPECIALISTS = {"pdi": "pdi", "evaluation": "llm-artifact-evaluator"}
KEYS = {
    "tracked_work",
    "multi_repository_change",
    "runtime_or_schema_change",
    "acceptance_gate_change",
    "persistent_state_change",
    "external_release",
    "independent_validation_required",
    "delegated_topology_required",
    "read_only",
}


def classify(project, skills, facts):
    require(
        set(facts) == KEYS and all(type(v) is bool for v in facts.values()),
        "unknown_or_invalid_facts",
    )
    require(
        not (
            facts["read_only"]
            and any(
                facts[k]
                for k in [
                    "runtime_or_schema_change",
                    "persistent_state_change",
                    "external_release",
                    "acceptance_gate_change",
                ]
            )
        ),
        "contradictory_facts",
    )
    result = json.loads(
        script(
            project,
            skills[CORE] / "scripts/task_classifier.py",
            "-",
            data=encoded({"input_version": "v2", "task_facts": facts}),
        )
    )
    require(
        result.get("schema_version") == "sge_task_classification_v2"
        and result["classification"] != "unknown",
        "unsupported_classifier",
    )
    return result


def original_risk_text(goal):
    """Ignore a narrow prohibition on changing permissions, never other risk facts."""
    # Retain the original request in the record. Unknown forms stay conservative.
    negative = re.compile(
        r"(?P<start>^|[。！？.!?；;，,\n])\s*(?:请)?(?:不要|不得|不可|禁止|不允许)"
        r"(?:(?:联网|委派|提交|发布|部署|使用凭据|安装软件|删除文件)[、或和])*"
        r"(?:更改|修改|调整|变更)(?:文件|目录)?权限(?=\s*(?:$|[。，；！？、\n]))"
        r"|\b(?:do not|don't|never) (?:change|modify|alter) (?:file )?permissions?(?=\s*(?:$|[.,;!\n]))",
        re.I,
    )
    return negative.sub(" ", goal)


def risk_text(goal):
    # 只消去完整的维持原状说明。其他分句、显式标记和受保护路径仍独立核对。
    unchanged = re.compile(
        r"(^|[。；;，,、\n])\s*(?:请)?(?:(?:保持|维持)?(?:原有?|现有|已有)?(?:授权|权限)(?:范围)?"
        r"(?:保持|维持)?不变|不(?:改变|变更|调整|更改)(?:原有?|现有|已有)?(?:授权|权限)(?:范围)?)"
        r"(?=\s*(?:$|[。；;，,、\n]|仅|只|但|并))")
    return unchanged.sub(r"\1 ", original_risk_text(goal))


def high_risk(goal):
    return bool(re.search(
        r"退款|权限|身份|支付|授权|验收标准|状态转换|refund|permission|authenticat|payment|authorization|state transition",
        risk_text(goal), re.I))


def route(project, source, skills, work, goal="", high=False, external=False, extra=None, signals=(), criteria=(),
          inherited=None):
    policy = load(source / ".sge/routing.json")
    table = policy["work"]
    intent = orchestration.intake(goal)
    facts = intent["facts"]
    for criterion in criteria:
        facts.update({k:True for k,v in orchestration.intake(criterion)["facts"].items() if v})
    # 按接收端判据逐项核对交接原文。只补本地专项，不复用发送方的选择、权限或通过结论。
    for text in inherited or ():
        observed = orchestration.intake(text)["facts"]
        for key in ("finding", "generated_artifact"):
            facts[key] |= observed[key]
    if criteria and orchestration.reusable("，".join([intent["original"], *criteria])):
        facts["reuse"] = True
    intent["mode"] = orchestration.semantic_review.decision(facts)
    signals = sorted(set(signals) | {k for k in ("finding", "generated_artifact") if facts[k]})
    if facts["tracked"] or intent["mode"] != "ordinary":
        if set(work) <= {"copy", "consult"}:
            work = ["research"]
    if facts["knowledge"]:
        work = [*work, "knowledge"]
    high = high or intent["mode"] == "joint"
    work = list(work) + [policy["triggers"][s]["work"] for s in signals]
    require(work and all(w in table for w in work), "unknown_work: " + ", ".join(table))
    kinds = {table[w]["risk"] for w in work}
    require(kinds <= {"read", "light", "standard", "high", "external"}
            and table["policy"]["risk"] == table["import_tree"]["risk"] == "high"
            and table["release"]["risk"] == "external"
            and all(table[k]["skill"] == v for k, v in SPECIALISTS.items()),
            "invalid_routing_policy")
    if extra is not None:
        classify(project, skills, extra)
    extra = extra or {}
    delegate = facts["delegated_topology_required"] or extra.get("delegated_topology_required", False)
    facts["delegated_topology_required"] = delegate
    external_flag = external
    external = bool(external or facts["external"] or "external" in kinds or extra.get("external_release"))
    # 对新委托与原号追加使用同一外发判据。缺少外发线索时，普通指代仍按原入口处理。
    # 新委托入口显式传入交接清单（可为空）。旧任务接续不重新解释已登记的标志。
    if inherited is not None:
        requested = amendment.request_external((goal, *criteria), bool(external_flag))
        external = requested or external
    else:
        for text in dict.fromkeys((goal, *criteria)):
            if text and amendment.has_action(text):
                external = amendment.external(text, "", False) or external
    facts["external"] = external
    high = bool(
        high
        or "high" in kinds
        or extra.get("acceptance_gate_change")
        or (
            "standard" in kinds
            and high_risk(intent["original"])
        )
    )
    deep = bool(
        kinds - {"read", "light"}
        or delegate
        or high
        or external
        or any(extra.get(k) for k in KEYS - {"read_only"})
    )
    readonly = kinds == {"read"} and not deep
    if extra:
        require(
            extra["read_only"] == readonly
            or (extra["read_only"] and kinds == {"read"} and deep and not external),
            "contradictory_facts",
        )
    facts = {k: False for k in KEYS}
    facts.update(
        read_only=readonly,
        external_release=external,
        tracked_work=deep,
        delegated_topology_required=delegate,
        runtime_or_schema_change=bool({"implementation", "repair", "import_tree"} & set(work)),
        persistent_state_change="knowledge" in work,
        acceptance_gate_change="policy" in work,
    )
    for k, v in extra.items():
        facts[k] |= v
    result = classify(project, skills, facts)
    register = result["route"] == "governed_workflow"
    require(register == deep, "classifier_route_conflict")
    required = [CORE] + ([BOARD] if register else [])
    if register and (high or external or set(work) & {"implementation","repair","import_tree","policy","experiment"}):
        required.append(CONTRACT)
    if set(work) & {"knowledge","policy","implementation","repair"}:
        required.append(KB)
    intent["facts"]["require_acceptance"] |= facts["independent_validation_required"]
    intent["facts"]["standard"] |= bool(extra.get("acceptance_gate_change"))
    intent["facts"]["ambiguous"] |= high_risk(intent["original"]) and "standard" in kinds
    intent["policy_sources"] = ["风险分级默认规则", ".sge/project.json"]
    intent["conflict"] = any(load(root / ".sge/project.json").get("semantic_review", "risk") not in
                             ("risk", "candidate") for root in {project, source})
    intent["enforce"] = True
    intent["mode"] = orchestration.semantic_review.decision(intent["facts"])
    required.extend(table[k]["skill"] for k in SPECIALISTS if k in work)
    require(set(required) <= skills.keys(), "missing_required_skill")
    step = ("先核对主线与主表，已有任务 resume，缺项 register 后读回，获准才 start --id。批次见 .sge/DASHBOARD.md"
            if register else "answer" if readonly else "mechanical check")
    return dict(
        work=sorted(set(work)),
        signals=signals, intake=intent,
        actions={w: table[w]["action"] for w in sorted(set(work))},
        register=register,
        high=high,
        external=external,
        may_publish=False,
        facts=facts,
        classification=result["classification"],
        skills=required,
        optional_unavailable=[],  # 兼容旧版输出格式。缺失的随附技能会在解析阶段阻断。
        next=orchestration.guided(step, intent["facts"], "evaluation" in work),
    )


def entries(route, skills):
    return {s: str(skills[s] / "SKILL.md") for s in route["skills"]}
