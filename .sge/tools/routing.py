"""Map work facts to independently callable public capabilities."""

import json
import re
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


def risk_text(goal):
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


def route(project, source, skills, work, goal="", high=False, external=False, extra=None):
    table = load(source / ".sge/routing.json")
    require(work and all(w in table for w in work), "unknown_work: " + ", ".join(table))
    kinds = {table[w] for w in work}
    if extra is not None:
        classify(project, skills, extra)
    extra = extra or {}
    external = bool(external or "external" in kinds or extra.get("external_release"))
    high = bool(
        high
        or "high" in kinds
        or extra.get("acceptance_gate_change")
        or (
            "standard" in kinds
            and re.search(
                r"退款|权限|身份|支付|授权|验收标准|状态转换|refund|permission|authenticat|payment|authorization|state transition",
                risk_text(goal),
                re.I,
            )
        )
    )
    deep = bool(
        kinds - {"read", "light"}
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
        independent_validation_required=deep,
        runtime_or_schema_change=bool({"implementation", "repair"} & set(work)),
        persistent_state_change="knowledge" in work,
        acceptance_gate_change="policy" in work,
    )
    for k, v in extra.items():
        facts[k] |= v
    result = classify(project, skills, facts)
    register = result["route"] == "governed_workflow"
    require(register == deep, "classifier_route_conflict")
    required = [CORE] + ([BOARD, CONTRACT, KB] if register else [])
    required.extend(name for kind, name in SPECIALISTS.items() if kind in work)
    require(set(required) <= skills.keys(), "missing_required_skill")
    return dict(
        work=sorted(set(work)),
        register=register,
        high=high,
        external=external,
        may_publish=False,
        facts=facts,
        classification=result["classification"],
        skills=required,
        optional_unavailable=[],  # 兼容旧版输出格式。缺失的随附技能会在解析阶段阻断。
        next=("start or resume" if register else "answer" if readonly else "mechanical check"),
    )


def entries(route, skills):
    return {s: str(skills[s] / "SKILL.md") for s in route["skills"]}
