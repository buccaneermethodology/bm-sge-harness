"""Harness 按受信项目锁签发审查任务卡。只复用 SGE 的包校验，不使用独立选包入口。"""

import json
import re
import runpy
from . import skills
from .common import digest, encoded, require, safe, unique, write

NAME = "review-heuristics"
ROLES = ("semantic", "design", "validation")
TARGETS = {
    "behavior": r"用户行为|用户操作|交互|点击|双击|粘贴|撤销|重做|user (?:action|behavior)|interaction",
    "state": r"状态(?:变更|变化|转换|迁移)|持久化|保存后|state (?:change|transition)|persistence",
    "result": r"结果(?:有效|正确|一致)|数据丢失|遗漏|漏行|计算错误|result (?:validity|correctness)",
}


def verify_package(source, folder, pin):
    # 根目录完全由宿主决定。绝对路径仅传入官方校验器，不写入可迁移的卡片。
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


def _cards(record):
    binding = record["route"].get("review_heuristics")
    if not binding:
        return {}
    return {
        role: encoded(dict(schema_version="harness_review_card_v1", session_id=record["id"],
                           task_id=record["id"] + "-" + role, role=role, goal=record["goal"],
                           accept=record["accept"], scope=record["scope"], rules=record["rules"],
                           review_heuristics=binding))
        for role in ROLES
    }


def prepare(record):
    cards = _cards(record)
    if cards:
        record["review_cards"] = {role: digest(raw) for role, raw in cards.items()}
    return cards


def save(dest, cards):
    if cards:
        folder = dest / "review-cards"
        folder.mkdir()
        for role, raw in cards.items():
            write(folder / (role + ".json"), raw)


def verify(project, source, dest, record, resolved, identities):
    cards = _cards(record)
    directory = safe(dest, "review-cards")
    if not cards:
        require(not directory.exists() and "review_cards" not in record
                and NAME not in record["route"]["skills"], "review_cards_detached")
        return
    require(directory.is_dir() and {p.name for p in directory.iterdir()} ==
            {role + ".json" for role in ROLES}, "review_card_set_changed")
    require(record.get("review_cards") == {role: digest(raw) for role, raw in cards.items()},
            "review_digest_changed")
    for role, raw in cards.items():
        path = safe(directory, role + ".json")
        require(path.is_file() and path.stat().st_nlink == 1 and path.read_bytes() == raw,
                "review_card_changed: " + role)
    binding = record["route"]["review_heuristics"]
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


def receive(record, args):
    require(record.get("review_cards", {}).get(args.role) == args.expected_sha256,
            "review_expected_digest_mismatch")
    return json.loads(_cards(record)[args.role])
