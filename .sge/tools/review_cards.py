"""按项目锁选用本地审查方法。只复用 SGE 的包校验，不使用独立选包入口。"""

import json
import re
import runpy
from . import skills
from .common import require, safe, unique

NAME = "review-heuristics"
TARGETS = {
    "behavior": r"用户行为|用户操作|交互|点击|双击|粘贴|撤销|重做|user (?:action|behavior)|interaction",
    "state": r"状态(?:变更|变化|转换|迁移)|持久化|保存后|state (?:change|transition)|persistence",
    "result": r"结果(?:有效|正确|一致)|数据丢失|遗漏|漏行|计算错误|result (?:validity|correctness)",
}


def verify_package(source, folder, pin):
    # 根目录完全由宿主决定。绝对路径仅传入官方校验器，不写入可迁移的任务。
    require(folder == safe(source, ".sge/skills/" + NAME), "review_source_conflict")
    helper = safe(source, ".sge/skills/sge-governed-checkpoints/scripts/review_heuristics.py")
    selection = dict(source="local_candidate", root=str(folder), version=pin["tag"].removeprefix("v"),
                     contract_version="v1", entry=NAME + "/SKILL.md",
                     tree_algorithm="sha256-sorted-json-rows-v1", tree_sha256=pin["tree_sha256"])
    entry = runpy.run_path(str(helper))["verify_package"](
        selection, lambda data: json.loads(data, object_pairs_hook=unique)
    )
    require(entry == str(folder / "SKILL.md"), "review_entry_conflict")
    return dict(source="project", repo=pin["repo"], commit=pin["commit"], version=pin["tag"],
                contract_version="v1", entry=".sge/skills/" + NAME + "/SKILL.md",
                tree_sha256=pin["tree_sha256"])


def check_target(project, source, selected):
    if project == source:
        return
    # 用宿主的受信锁校验目标，不导入目标中的任何程序。
    require(skills._read_lock(project) == skills._read_lock(source), "review_lock_conflict")
    folder = safe(project, ".sge/skills/" + NAME)
    if folder.exists():
        skills._verify(folder, skills._read_lock(source)[NAME])
    require(folder.is_dir() == selected, "review_target_package_mismatch")


def choose(project, source, resolved, route, args):
    targets = set(args.review_target)
    if route["register"]:
        targets.update(k for k, expr in TARGETS.items() if re.search(expr, args.goal, re.I))
    require(not targets or route["register"], "review_requires_governed_work")
    if not targets:
        require(args.heuristics != "required", "review_target_required")
        return
    check_target(project, source, NAME in resolved)
    binding = dict(targets=sorted(targets), requirement=args.heuristics, selection=None)
    if NAME in resolved:
        binding["selection"] = verify_package(source, resolved[NAME], skills._read_lock(source)[NAME])
        route["skills"].append(NAME)
        binding["state"] = "ready"
    else:
        require(args.heuristics == "optional", "required_review_package_missing")
        route["optional_unavailable"].append(NAME)
        binding["state"] = "optional_unavailable"
    route["review_heuristics"] = binding


def verify(project, source, dest, record, resolved, identities):
    route = record["route"]
    binding = route.get("review_heuristics")
    if not binding:
        require(NAME not in route["skills"], "review_selection_missing")
        return
    require(binding["requirement"] in ("required", "optional") and binding["targets"]
            and set(binding["targets"]) <= TARGETS.keys(), "invalid_review_policy")
    if binding["selection"] is None:
        require(binding["state"] == "optional_unavailable" and binding["requirement"] == "optional"
                and NAME not in record["route"]["skills"], "review_downgrade")
        return  # 初次未选包的任务不会在恢复时静默加入新包。
    require(NAME in resolved and binding["state"] == "ready"
            and NAME in record["route"]["skills"], "selected_review_package_missing")
    check_target(project, source, True)
    require(record["route"]["skill_sources"][NAME] == identities[NAME], "review_source_changed")
    require(binding["selection"] == verify_package(
        source, resolved[NAME], skills._read_lock(source)[NAME]), "review_package_changed")
