"""离线核对随包能力。调用方提供受信项目根、当次授权及已核实合同，候选不能自行指定。"""
from pathlib import Path
import re

from . import skills


RESOURCES = {
    "sge-governed-checkpoints": ("scripts/task_classifier.py", "references/checklists.md"),
    "dashboard-governance": ("scripts/validate_dashboard.py", "references/dashboard-method.md"),
    "contract-first-delivery": ("scripts/validate_contract_package.py",
                                "examples/minimal-contract/module-contract.json",
                                "examples/minimal-contract/example.valid.json"),
    "doc-system-kb-builder": ("scripts/check_kb_delta.py",),
    "pdi": (),
    "llm-artifact-evaluator": ("scripts/evaluate_artifacts.py", "scripts/candidate_detectors.py",
                               "scripts/source_registry.py", "scripts/typed_comparators.py",
                               "references/REFERENCE.md"),
    "review-heuristics": ("references/index.md",),
}


def example():
    """返回相对 examples/minimal-evaluation 的夹具；由调用者在空临时目录展开。"""
    return {
        "contract.json": {"schema": "schema.json", "required_source_ids": ["order"]},
        "schema.json": {"type": "object", "required": ["source_ids"],
                        "properties": {"source_ids": {"type": "array"}}},
        "candidates/candidate-pass.json": {"source_ids": ["order"]},
        "candidates/candidate-fail.json": {"source_ids": []},
    }


def _strings(values):
    return isinstance(values, list) and all(isinstance(x, str) and x.strip() for x in values)


def _route(context, extraction):
    route = dict(stages=[], exclusions=[], observations=[], interpretations=[], approved=[])
    for key in ("observations", "interpretations"):
        if _strings(context.get(key)):
            route[key] = context[key].copy()
    if context["work"] != "extract":
        return route, "not_applicable", "普通任务保留项目路线，不引入抽取阶段"
    if (not isinstance(extraction, dict) or not extraction.get("stages")
            or not all(_strings(extraction.get(k)) for k in ("stages", "exclusions"))
            or len(set(extraction["stages"])) != len(extraction["stages"])
            or set(extraction["stages"]).intersection(extraction["exclusions"])):
        return route, "unknown", "需维护者提供已核实的抽取阶段和排除项"
    route.update(stages=extraction["stages"].copy(), exclusions=extraction["exclusions"].copy())
    return route, "pass", "仅映射合同，不推断业务结论"


def _snapshot(value):
    if not isinstance(value, dict) or value.keys() != RESOURCES.keys():
        return False
    for name, pin in value.items():
        if not isinstance(pin, dict) or pin.get("source") not in ("project", "global"):
            return False
        if not _strings([pin.get("version")]) or not re.fullmatch("[0-9a-f]{64}", str(pin.get("tree_sha256"))):
            return False
        if pin["source"] == "project":
            if not re.fullmatch("[0-9a-f]{40}", str(pin.get("commit"))):
                return False
        elif name == skills.REVIEW:
            return False
    return True


def evaluate(context, *, root, global_skills=(), previous=None, extraction=None, target=None):
    """install 建立来源快照；resume 对照之前记录；upgrade/rollback 对照受信目标清单。

    只读检查当前磁盘，不写入记录或替换项目。来源变化时不得把旧任务证据转为新证据。
    """
    out = dict(version=1, checks=[], may_publish=False, sources={}, capabilities={})

    def check(code, status, reason, evidence=()):
        blocked = status in ("unknown", "fail")
        out["checks"].append(dict(id=code, status=status, reason=reason, evidence=list(evidence),
                                  blocks=[code] if blocked else [], next=reason if blocked else ""))

    if (not isinstance(context, dict) or type(context.get("version")) is not int
            or context["version"] != 1 or not _strings([context.get("work")])
            or context.get("event") not in ("install", "resume", "upgrade", "rollback")):
        for code in ("A30", "A31", "A33"):
            check(code, "unknown", "核对版本、事件和任务类型")
        return out

    route, state, reason = _route(context, extraction)
    out["route"] = route
    check("A33", state, reason)
    try:
        root = Path(root)
        if (not isinstance(global_skills, (tuple, list)) or skills.REVIEW in global_skills
                or root.is_symlink() or not root.is_absolute()):
            raise ValueError
        local = skills.resolve(root, offline=True)
        folders, sources = skills.select(root, local, global_skills)
        if set(folders) != set(RESOURCES):
            raise ValueError
        entries = {}
        for name, resources in RESOURCES.items():
            required = ["SKILL.md", *resources]
            if not all((folders[name] / path).is_file() and (folders[name] / path).stat().st_size
                       for path in required):
                raise ValueError
            entries[name] = required
    except (ValueError, TypeError, OSError, RuntimeError):
        check("A31", "fail", "核对锁、实际来源、必需资源和当次全局授权")
        check("A30", "unknown", "恢复完整资源再核对，不自动换源")
        return out

    event = context["event"]
    expected = previous if event == "resume" else target
    if event == "install" and previous is not None:
        check("A31", "fail", "已有来源记录，应按恢复或升级核验")
    elif event != "install" and (not _snapshot(previous) or not expected):
        check("A31", "unknown", "补齐此前来源及本次目标清单")
    elif expected is not None and expected != sources:
        check("A31", "fail", "来源与受信清单不符，保留旧记录并重新核验")
    else:
        out.update(sources=sources, capabilities=entries, changed=previous is not None and previous != sources)
        check("A31", "pass", "已核实当前技能来源", [".sge/skills.lock.json"])
        check("A30", "pass", "随附入口和资源可定位", entries)
        return out
    check("A30", "unknown", "来源未核实，暂停使用清单")
    return out


def pins(data):
    """从写入前的来源包或备份中的锁提取目标，不能改用安装后现场。"""
    import json
    from .common import unique, require
    value = json.loads(data, object_pairs_hook=unique)
    require(skills._digest(value) in skills._TRUSTED_LOCKS, "untrusted_destination_lock")
    entries = {k:dict(source="project", version=v["tag"], tree_sha256=v["tree_sha256"],
                      commit=v["commit"]) for k,v in value["skills"].items()}
    require(_snapshot(entries), "incomplete_destination_lock")
    return entries


def verify(root, event, previous=None, target=None):
    from .common import require
    status = evaluate(dict(version=1, event=event, work="install"),root=root,
                      previous=previous,target=target)
    require(status["sources"] and not any(c["blocks"] for c in status["checks"]),
            "portable_sources_mismatch")
    return status


def extraction(root, goal, expected=None):
    """仅为显式抽取任务读取仓库外的项目合同，重新核对首版绑定。"""
    from . import controls
    from .common import digest, encoded, require
    source = controls.original(controls.folder(root), "extraction.json")
    require(source["version"] == 1 and goal.strip() and source["goal"] == goal,
            "wrong_extraction_contract")
    route, state, _ = _route(dict(work="extract"), source)
    require(state == "pass", "invalid_extraction_contract")
    result = dict(binding=digest(encoded(source)), route=route, may_publish=False)
    require(expected is None or result == expected, "extraction_contract_changed")
    return result
