"""只读过程观察：只把本地可复核事实标为实见。"""
import hashlib
import json
import re
import subprocess
from pathlib import Path

from .common import require, safe


def _sha(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _git(root, *args, allow_no_match=False):
    result = subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args],
                            capture_output=True, check=False)
    if result.returncode != 0 and not (allow_no_match and result.returncode == 1):
        raise ValueError("git_observation_failed: " + (result.stderr.decode("utf-8", "replace")[:400] or str(result.returncode)))
    return result.stdout.decode("utf-8", "replace").strip()


def _task(root, sid):
    require(re.fullmatch(r"S-[0-9]{3,}", sid or "") is not None, "invalid_session")
    folder = safe(root, "Dashboard/Artifacts/Goal-" + sid)
    require(folder.is_dir(), "missing_task_directory")
    return folder


def _evidence(root, evidence):
    if evidence is None:
        return {"status": "unknown", "items": [], "reason": "未提供绑定摘要的证据 JSON"}
    p = Path(evidence)
    if not p.is_absolute():
        p = root / p
    require(p.resolve().is_relative_to(root.resolve()) and p.is_file() and not p.is_symlink(),
            "evidence_outside_project_or_unsafe")
    doc = json.loads(p.read_bytes())
    require(doc.get("version") == 1 and isinstance(doc.get("items"), list), "invalid_process_evidence")
    items = []
    for item in doc["items"]:
        rel = item.get("path", "")
        source = safe(root, rel)
        expected = item.get("sha256", "")
        actual = _sha(source) if source.is_file() and not source.is_symlink() else None
        matched = bool(re.fullmatch(r"[0-9a-f]{64}", expected) and actual == expected)
        items.append({"path": rel, "claim": item.get("claim", ""), "claimed_source": item.get("source", "unknown"),
                      "binding": "matched" if matched else "mismatch_or_missing",
                      "observation": "file_bytes_observed" if matched else "unknown"})
    return {"status": "read_only", "items": items,
            "declared_paths": doc.get("declared_paths"),
            "limit": "摘要只绑定当前字节；claim/source 仍是提供者自述，不能证明主体、语义或业务通过"}


def _obligations(task):
    """保留来源原文；拆分只是供人核对的候选，不判定等价或完整。"""
    sources = []
    accepts = []
    goal = ""
    start = task / "start.json"
    if start.is_file() and not start.is_symlink():
        try:
            doc = json.loads(start.read_bytes())
            goal = doc.get("goal", "") if isinstance(doc.get("goal", ""), str) else ""
            values = doc.get("accept", [])
            if isinstance(values, str):
                values = values.splitlines()
            if isinstance(values, list):
                accepts = [str(value) for value in values]
            sources.append({"path": "start.json", "original_goal": goal, "accept": accepts,
                            "literal_coverage": "candidate_only"})
        except (ValueError, TypeError):
            sources.append({"path": "start.json", "literal_coverage": "unknown_invalid_json"})
    if goal:
        clauses = []
        for sentence in re.split(r"[，,；;。\n]+", goal):
            clauses.extend(part.strip() for part in re.split(r"以及|并且|(?<!合)(?<!兼)并(?=保存|记录|生成|验证|检查|同步|输出|提交|复核|执行|删除|保留|更新|修复)", sentence) if part.strip())
        sources.append({"path": "start.json", "goal_clauses": clauses,
                        "uncovered_verbatim": [part for part in clauses if part not in accepts],
                        "restrictions_verbatim": [part for part in clauses if re.search(r"不得|禁止|不要|仅限|不可", part)],
                        "limit": "逐字候选比较，不判断同义表达"})
    for name in ("ProcessGoal.md", "README.md", "registration.json"):
        p = task / name
        if not p.is_file() or p.is_symlink():
            continue
        raw = p.read_text(encoding="utf-8")
        if name.endswith(".json"):
            try:
                doc = json.loads(raw)
                values = doc.get("criteria", doc.get("accept", []))
                if isinstance(values, str):
                    values = values.splitlines()
                if isinstance(values, list):
                    sources.extend({"path": name, "original": str(value), "candidate": True} for value in values)
            except (ValueError, TypeError):
                pass
        else:
            for line in raw.splitlines():
                clean = line.strip()
                if clean.startswith(("- ", "|")) and clean not in ("|---|", "|---|---|"):
                    sources.append({"path": name, "original": clean, "candidate": True})
    return sources


def inspect(root, sid=None, symbol=None, caller=None, evidence=None):
    root = root.resolve()
    task = _task(root, sid) if sid else None
    facts = []
    reminders = [
        {"when": "受理", "check": "逐项对照原话和验收项，保留否定限制；未覆盖项待人工判断"},
        {"when": "恢复", "check": "回查同一任务和未决项；历史信号不冒充当前未决"},
        {"when": "失败记录", "check": "保留失败输入、入口和原件摘要，修复后同例复验"},
        {"when": "变更或交接", "check": "核对新增依赖、责任与复查动作，并触发受影响项重判"},
        {"when": "gate 提示", "check": "提示只给出检查动作，不授予权限、不替代验收"},
    ]
    if task:
        for p in sorted(task.rglob("*")):
            if p.is_file() and not p.is_symlink():
                rel = str(p.relative_to(root))
                facts.append({"kind": "local_file", "path": rel, "sha256": _sha(p),
                              "observation": "file_bytes_observed",
                              "meaning": "内容可能包含自述；存在与摘要不证明事实真实性"})
        events = []
        event_dir = task / "events"
        if event_dir.is_dir() and not event_dir.is_symlink():
            for p in sorted(event_dir.glob("*.json")):
                if p.is_symlink() or not p.is_file():
                    continue
                try:
                    event = json.loads(p.read_bytes())
                except (ValueError, TypeError):
                    events.append({"path": str(p.relative_to(root)), "kind": "unknown", "status": "invalid_json"})
                    continue
                kind = event.get("kind") if isinstance(event, dict) else None
                events.append({"path": str(p.relative_to(root)), "sha256": _sha(p),
                               "kind": kind if isinstance(kind, str) else "unknown",
                               "outcome": event.get("outcome") if isinstance(event, dict) else None,
                               "observation": "event_file_bytes_observed",
                               "claim_limit": "事件内容未做身份认证，按记录信号触发复查，不证明行动真实性"})
        for event in events:
            kind = event.get("kind")
            mapping = {"intake": "受理", "accepted": "受理", "start": "受理", "resume": "恢复",
                       "record_failed": "失败记录", "failure": "失败记录", "change": "变更或交接",
                       "amend": "变更或交接", "note": "变更或交接", "handoff": "变更或交接",
                       "dependency_added": "变更或交接", "new_dependency": "变更或交接", "gate": "gate 提示"}
            if kind == "record" and event.get("outcome") == "failed":
                event["triggers"] = ["失败记录"]
                event["action"] = "保留同一验收项、入口、输入和失败证据；修复后新证据同例复验"
            elif kind == "record" and event.get("outcome") == "passed":
                event["triggers"] = ["同例复验"]
                event["action"] = "核对是否绑定原失败任务、验收项、入口、输入和证据摘要"
            elif kind in mapping:
                event["triggers"] = [mapping[kind]]
                event["action"] = {"amend": "重读原要求、限制和受影响验收项，回查责任人及适用技能",
                                    "note": "回查当前接手人、未决项和恢复条件",
                                    "handoff": "核对唯一接手人、未决项和下一步复查",
                                    "dependency_added": "按新依赖重查调用方、责任及受影响验收项",
                                    "new_dependency": "按新依赖重查调用方、责任及受影响验收项"}.get(
                                        kind, "重查受影响验收项、责任人和复核动作")
        facts.append({"kind": "original_obligation_candidates", "items": _obligations(task),
                      "observation": "source_text_read", "limit": "拆分候选不能声称覆盖、等价或人工判断完成"})
        facts.append({"kind": "task_event_inventory", "events": events,
                      "observation": "directory_inventory_observed", "limit": "不是完整会话事件流"})
    status = _git(root, "status", "--short", "--branch")
    facts.append({"kind": "git_worktree", "observation": "command_output_observed" if status else "unknown",
                  "value": status})
    symbol_paths = None
    if symbol:
        code_globs = ("*.py", "*.js", "*.jsx", "*.mjs", "*.cjs", "*.ts", "*.tsx", "*.vue", "*.java", "*.go", "*.rs", "*.rb", "*.php", "*.c", "*.h", "*.cpp", "*.cs")
        matches = _git(root, "grep", "-n", "-F", "-I", "-e", symbol, "--", *code_globs, allow_no_match=True)
        parsed = []
        for line in matches.splitlines():
            parts = line.split(":", 2)
            if len(parts) >= 2 and parts[1].isdigit():
                parsed.append(parts[0] + ":" + parts[1])
        symbol_paths = sorted({line.split(":", 1)[0] for line in parsed})
        facts.append({"kind": "symbol_search", "symbol": symbol, "scope": "tracked sources in selected languages",
                      "matches": sorted(set(parsed)), "actual_paths": symbol_paths,
                       "observation": "command_output_observed", "limit": "dynamic dispatch and untracked files not covered"})
        declared = _evidence(root, evidence).get("declared_paths") if evidence else None
        if isinstance(declared, list) and all(isinstance(x, str) for x in declared):
            facts.append({"kind": "declared_vs_observed_paths", "declared": sorted(set(declared)),
                          "observed": symbol_paths, "missing": sorted(set(declared) - set(symbol_paths)),
                          "undeclared": sorted(set(symbol_paths) - set(declared)),
                          "observation": "set_comparison", "limit": "声明来源仍未认证，匹配不证明运行时调用"})
        else:
            facts.append({"kind": "declared_vs_observed_paths", "status": "unknown",
                          "reason": "证据 JSON 未提供 declared_paths"})
    if caller:
        matches = _git(root, "grep", "-n", "-F", "-I", "-e", caller, "--",
                       "*.py", "*.js", "*.jsx", "*.mjs", "*.cjs", "*.ts", "*.tsx", "*.vue", "*.java", "*.go", "*.rs", "*.rb", "*.php", "*.c", "*.h", "*.cpp", "*.cs", allow_no_match=True)
        parsed = []
        for line in matches.splitlines():
            parts = line.split(":", 2)
            if len(parts) >= 2 and parts[1].isdigit():
                parsed.append(parts[0] + ":" + parts[1])
        facts.append({"kind": "caller_search", "caller": caller, "scope": "tracked source files",
                      "matches": sorted(set(parsed)),
                      "observation": "command_output_observed", "limit": "search hit does not prove runtime invocation"})
    result = {"status": "read_only", "task": sid, "authority": False, "may_publish": False,
            "default_checks": reminders, "facts": facts, "evidence": _evidence(root, evidence),
            "unknown": ["未跟踪文件中的调用方", "动态调用路径", "未提供的事件和中间过程", "自述真实性", "业务验收"],
            "claim_ceiling": "只报告本地命令、字节和 Git 结果；不判断操作者身份、真实执行意图或业务通过"}
    for check in facts:
        if check.get("kind") == "declared_vs_observed_paths" and check.get("undeclared"):
            result["impact_review"] = dict(
                paths=check["undeclared"], reconsider=["contract-first-delivery", "sge-governed-checkpoints"],
                action="核实额外命中是否为消费者，重查依赖、责任和回归范围；保留反证。")
    if task:
        from . import replay_binding
        result["replay"] = replay_binding.inspect(task)
    return result

def checkpoint(project, sid, command, outcome):
    """轻量节点检查。命令已执行，报告读取失败不改变它的结果。"""
    skills = {
        "governance": "sge-governed-checkpoints", "contract": "contract-first-delivery",
        "dashboard": "dashboard-governance", "knowledge": "doc-system-kb-builder",
    }
    checks = {
        "finish": ("contract dashboard", "收尾状态和复验输入一致性分别核实"),
        "start": ("contract governance", "分开能独立失败的结果，核实原意及限制"),
        "amend": ("governance contract knowledge", "重新核对范围、责任、受影响验收项与知识来源"),
        "note": ("dashboard governance", "核对接手人、遗留风险与恢复条件"),
        "handoff": ("dashboard governance", "交接时重核原义务、授权与唯一接手人"),
        "gate": ("contract governance", "验收前核实原例与实际影响范围"),
        "resume": ("dashboard contract", "重新核对当前要求、依赖和未完成原例"),
        "record": ("contract dashboard", "检查失败原因，按原输入另存复验材料"
                   if outcome in ("failed","blocked") else "核对本次证据是否覆盖原例"),
    }
    names, description = checks[command]
    hint = dict(task=sid, at=command, authority=False, action=description,
                reconsider=[skills[n] for n in names.split()],
                next="process-check --id " + sid + "；发现新依赖时补充 --symbol 和 --evidence 核查影响")
    try:
        task = _task(project, sid)
        if command in ("start", "resume", "amend"):
            hint["original_scope"] = [item for item in _obligations(task) if "goal_clauses" in item]
        if command in ("record", "gate", "resume", "finish"):
            from . import replay_binding
            check = replay_binding.inspect(task)
            hint["replay"] = {key: check[key] for key in ("unresolved", "visibility", "unreadable")}
            hint["replay"]["last"] = check["comparisons"][-1:]
            if check["unresolved"] or check["unreadable"]:
                hint["warning"] = "原例尚未核实。请单独核对输入与原件，不得据登记状态宣称同例通过。"
    except (ValueError, TypeError, AttributeError, KeyError, RuntimeError, OSError, IndexError):
        hint["visibility"] = "unknown"
    return hint
