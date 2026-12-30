"""历史原件只读。文件现状供执行者核对，不推断任务间约束。"""
import re
from . import changes, board, journal, scope
from .common import load, require, safe
from .verification import inventory, pin, policy


def snapshot(root, sid, row):
    # 仅供受信宿主在原始版本上采集。采集结果自身没有批准效力。
    folder = board.batch(root, sid)
    raw = safe(root,changes.SESSION).read_bytes().splitlines(keepends=True)
    rows = [raw[i] for i,fields in board.table([r.decode().rstrip("\r\n") for r in raw],8,"S")
            if fields[0] == sid]
    require(len(rows) == 1, "history_row_missing")
    return dict(row=row, raw=pin(rows[0].hex()), files=inventory(folder), task=sid)


def layers(root, base):
    def names(*args):
        return sorted(changes.names(changes.git(root,*args)))
    diff = ("--no-ext-diff","--no-renames","--name-only","-z")
    data = dict(committed=names("diff",*diff,base,"HEAD","--"),
                staged=names("diff",*diff,"--cached","--"),
                unstaged=names("diff",*diff,"--"),
                untracked=names("ls-files","--others","--exclude-standard","-z"))
    middle = changes.git(root,"log","--format=","--no-renames","--name-only","-z",base+"..HEAD","--")
    data["intermediate_protected"] = sorted(p for p in changes.names(middle) if changes.protected(p))
    return data


def untracked_history(candidates, layers, snapshot, baselines=None):
    """核对同路径回执与开工时的文件状态。仅解释工作区留存，不建立交付归属。"""
    files = set(layers["untracked"])
    for name in ("committed", "staged", "unstaged", "intermediate_protected"):
        files.difference_update(layers[name])
    by_path = {}
    for sid in sorted(candidates, key=lambda key: int(key[2:])):
        for path in candidates[sid].keys() & snapshot.keys():
            by_path.setdefault(path, []).append(sid)
    retained, conflicts = {}, {}
    for path, ids in sorted(by_path.items()):
        # 只接受唯一值或可由开工摘要连续串起的单链，不推测并行任务先后。
        values = {candidates[i][path] for i in ids}
        remaining = set(values)
        for sid in ids:
            old = (baselines or {}).get(sid,{}).get(path)
            if old != candidates[sid][path]:
                remaining.discard(old)
        latest = next((i for i in ids if candidates[i][path] in remaining),None)
        cursor = candidates[latest][path] if latest else None
        seen = set()
        unique = len(values)==1
        while cursor in values:
            seen.add(cursor)
            values.remove(cursor)
            parents = {(baselines or {}).get(i,{}).get(path) for i in ids if candidates[i][path]==cursor}
            if len(parents)!=1:
                if not unique:
                    latest = None
                break
            cursor = parents.pop()
            if not unique and cursor in seen:
                latest = None
                break
        value = snapshot[path]
        if (latest and len(remaining)==1 and not values and path in files and not changes.protected(path) and isinstance(value, str)
                and value.startswith(("f:", "x:")) and candidates[latest][path] == value):
            retained[path] = dict(matched=latest, history=ids, identity=value)
        else:
            for sid in ids:
                conflicts.setdefault(sid, []).append(path)
    return retained, conflicts


def verifier(source):
    """同时固定受信调用入口和实际项目。不能由同版号或规则文件推定工具相同。"""
    from .adoption import TEMPLATE_ONLY
    tools = inventory(safe(source, ".sge/tools"), ("__pycache__",))
    # 官方模板的发行辅助脚本不分发到已接入项目，也不参与任务判定。
    runtime = {name: value for name, value in tools.items()
               if ".sge/tools/" + name not in TEMPLATE_ONLY}
    return pin([changes.identity(source, ".sge/sge.py"), runtime])


# 已发行规则组合，只用于辨识旧记录，不授予当前验收或路径所有权。
PATCH_RULES = "0af066b825f6ea2b90dbd110f4bc3384100e04c49f31d1594a56b7838905dabb"
PATCH_VERIFIER = "d72538a75dfd04b0b3137da8891437b0560e0e6e989778fbf862d47bb6e95158"
RELEASES = {'1b8e33aaa18e7343d252d0919399c178896d366629d58f9e075ff2681ac49605': '0.5.0',
 '850e89e4ce6706e77140fc0d5143b374d414b6654d168daae68b94d3744681a3': '0.6.0',
 '9beacd78e8624a9f959a6f62f0e38d377be35995e5a060b78c21c1d669443bd8': '0.10.0',
 'b0fb73f4328813093b5932c513577bd3eaa879276f300995a049350c5a6cd315': '0.7.0',
 'd0997e8e7641a9650121aaef13d072385b4c22d70d638f1e5228d814eaa5ab03': '0.8.0',
 'dc5c852afbaa83b43d6e84ba5525949ca58faf7ee792893ad28ca14451580f0d': '0.9.0',
 PATCH_RULES: '0.10.1'}
PREVIOUS = "5ab554840f78aae95657c66570879483308d621f8be6f2405976468cb789febd"


def previous(record, host):
    if record["rules"] == PATCH_RULES and record.get("verifier") != PATCH_VERIFIER:
        return False
    return record["id"] not in host.get("history", {}) and record["rules"] in RELEASES


def current_tool(root, source, record):
    from . import lifecycle
    return (record["rules"] == lifecycle.rule_hash(source)
            and record.get("policy") == policy(root)
            and record.get("verifier") == verifier(source))


def unresolved(state):
    return scope.open_failures(state) + sorted(key for key, item in state["items"].items()
                  if item["status"] in ("failed", "blocked") or item.get("unresolved_cases"))


def failure_reason(sid, state, failed):
    prefix = "unresolved_scope_failures" if scope.open_failures(state) else "unresolved_failures"
    return prefix + ": " + sid + " " + ", ".join(failed)


def verify(root, source, skills, config, rows, sid, host, upgrades, state, final, record, row, dest, *, in_range=False):
    from . import lifecycle
    candidate = final["candidate"]
    old = sid in host.get("history", {}) or not current_tool(root, source, record)
    if old and not in_range:
        return dict(history="recorded", historical_rules=record["rules"], current="not_reverified",
                    historical_version=RELEASES.get(record["rules"],"unknown"), successors=[], owned=[],
                    reason="旧版已关单，未按新版重验。原交付不能作为本次变更依据。", may_publish=False)
    if "boundary" in state and not scope.current_scope(record,state["events"]).get("inline"):
        b = scope.live(root,dest,record,state)
        require(b["can_finish"],"current_scope_invalid: "+sid)
    journal.validate_targets(root,dest,record,state,historical=True)
    lifecycle.limits(root,config,record,candidate,final["kb"],state,historical=True)
    lifecycle.validate_contract(root,skills,record)
    observed = changes.task_delta(root, record)
    owned = []
    successors = []
    for path, value in candidate.items():
        if path in upgrades and upgrades[path][0] == value:
            successors.append(path)
        elif path not in observed or observed[path] != value or changes.identity(root,path) != value:
            successors.append(path)
        else:
            owned.append(path)
    return dict(history="verified", historical_rules=record["rules"], current="changed_since_completion" if successors else "clear",
                historical_version=RELEASES.get(record["rules"],"unknown") if old else "current",
                successors=successors, owned=owned, may_publish=False)
