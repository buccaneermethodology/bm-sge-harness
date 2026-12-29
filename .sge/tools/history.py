"""历史原件只读。核对仓外保存的旧快照、升级清单和当前适用条件。"""
import os
import re
from . import changes, board, journal, scope
from .common import load, require, safe
from .verification import independent, inventory, ledger, epoch, pin, policy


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


def host_data(root):
    return ledger(root) if os.getenv("SGE_COMPAT_LEDGER") else {}


def missing(host, rows):
    # 包含从未提交的任务。不能因当前主表和目录同时消失而缩小核验范围。
    expected = set(host.get("manual", {})) | set(host.get("history", {})) | set(host.get("current", {}))
    gaps = {}
    for sid in sorted(expected):
        if sid not in rows or (sid in host.get("history", {}) and rows[sid][1][3] != "done"):
            gaps[sid] = "missing_historical_task: " + sid
    return gaps


def check_install(root, host):
    if not host.get("install"):
        return {}
    doc = host["install"]
    independent(doc, doc["participants"])
    require(doc["after_tool"] == policy(root), "installed_tool_mismatch")
    require(doc["repo"] == host["repo"] and doc["epoch"] == epoch(root, host)
            and doc["after_version"] == load(safe(root,".sge/project.json"))["version"]
            and doc["verified"] is True and doc["operation"] in ("upgrade","rollback")
            and all(doc[k].strip() for k in ("before_tool","after_tool","transaction","evidence","before_version")),
            "unverified_installation")
    head = safe(root,".sge-adoption/HEAD")
    if head.exists():
        require(head.read_text() == doc["transaction"], "installation_transaction_mismatch")

    def version(key):
        return tuple(map(int,doc[key].split(".")))
    old, new = version("before_version"), version("after_version")
    require((new >= old and doc["operation"] == "upgrade") or
            (doc["operation"] == "rollback" and doc.get("rollback_authorized") is True),
            "unauthorized_downgrade")
    from .adoption import _allowed
    for name, pair in doc["changes"].items():
        require(_allowed(name) and len(pair)==2 and pair[0]!=pair[1]
                and changes.identity(root,name) == pair[1], "upgrade_drift: "+name)
    return doc["changes"]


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


def independent_failure(root, host, sid, other, paths, state, participants):
    """独立意见须明确指向仍未解决的那一版事件、候选及共享依赖。"""
    proof = host.get("isolation", {}).get(sid, {}).get(other)
    if not proof or proof.get("other_head") != state["head"]:
        return False
    # 分项与父项各自核实失败候选及依赖，不能互相替代。
    if scope.open_failures(state) and not scope.isolated(
            root, host, sid, other, paths, state, participants):
        return False
    samples = proof.get("failed_candidates", {})
    remote = set()
    for event in state["events"]:
        if event["kind"] != "record" or event["outcome"] == "passed":
            continue
        pinned = samples.get(event["candidate"])
        if not isinstance(pinned, dict) or pin(pinned) != event["candidate"]:
            return False
        remote.update(pinned)
    return unrelated(host, sid, other, paths, epoch(root, host), remote, participants)


def origin(root, host, sid, row, record, candidate):
    archive = host.get("history",{}).get(sid)
    require(archive, "rules_changed: missing_trusted_history: "+sid)
    independent(archive, [record["builder"]])
    require(archive["index"] == record["baseline"]["index"],"history_index_mismatch")
    require(archive["repo"] == host["repo"] and archive["rules"] == record["rules"]
            and archive["snapshot"] == snapshot(root,sid,row)
            and archive["candidate"] == candidate and archive["verified"] is True
            and archive["base"] == record["baseline"]["head"]
            and all(archive[k].strip() for k in ("tool","version","evidence","index")),
            "history_snapshot_mismatch: "+sid)
    require(archive["rules"] == pin(archive["configuration"])
            and set(archive["configuration"]) == {"project.json","skills.lock.json","routing.json"},
            "unknown_historical_rules: "+sid)
    if archive["tool"] != policy(root):
        require(host.get("install"), "missing_upgrade_receipt")
    if record["rules"] != pin({name:changes.identity(root, ".sge/"+name).split(":")[-1]
                               for name in archive["configuration"]}):
        require(host.get("install"), "missing_upgrade_receipt")
    if host.get("install"):
        install = host["install"]
        require(archive["version"] == install["before_version"]
                and archive["tool"] == install["before_tool"], "historical_tool_mismatch")
        for name, original in archive["configuration"].items():
            path = ".sge/" + name
            after = changes.identity(root, path)
            if after != "f:" + original:
                require(install["changes"].get(path) == ["f:" + original, after],
                        "unrecorded_config_transition: " + path)
    return archive


def review_current(root, host, sid, record, archive, candidate):
    opinion = host.get("current",{}).get(sid)
    require(opinion, "current_review_required: "+sid)
    independent(opinion,[record["builder"]])
    require(opinion["epoch"] == epoch(root,host) and opinion["archive"] == pin(archive)
            and opinion["candidate"] == pin(candidate) and opinion["task"] == sid
            and opinion["clear"] is True and not opinion["missing"]
            and all(opinion[k].strip() for k in ("permissions","contracts","risk","acceptance","dependencies")),
            "current_risk_unresolved: "+sid)
    return opinion


def successor(root, host, sid, path, value, rows, builder):
    """只接受能回到旧值、已完成并有独立回执的明确后继。"""
    from . import lifecycle
    edge = host.get("successors",{}).get(sid,{}).get(path)
    require(edge and edge["owner"] != sid and edge["before"] == value
            and edge["after"] == changes.identity(root,path)
            and edge["epoch"] == epoch(root,host) and edge["evidence"].strip(), "candidate_drift: "+path)
    other = edge["owner"]
    row = rows[other][1]
    folder, record = lifecycle.record_for(root,other,row)
    require(row[3] == "done" and "plan" in record, "incomplete_successor")
    independent(edge,[builder,record["builder"]])
    _, final = lifecycle.verify_pages(folder,record,row)
    require(path in final["candidate"] and final["candidate"][path] == edge["after"]
            and pin(final) == edge["completion"],"successor_mismatch")
    before = record["baseline"]
    if path in before["existing"]:
        actual = before["existing"][path]
    else:
        from .successor import tree
        actual = tree(root,before["head"]).get(path)
    require(actual == value and edge["after"] != value,"missing_prior_snapshot: "+path)


def verify(root, source, skills, config, rows, sid, host, upgrades, state, final, record, row, dest):
    from . import lifecycle
    candidate = final["candidate"]
    old = sid in host.get("history", {}) or not current_tool(root, source, record)
    if old and previous(record, host):
        return dict(history="recorded", historical_rules=record["rules"], current="not_reverified",
                    historical_version=RELEASES[record["rules"]], successors=[], owned=[],
                    reason="旧版已关单，未按新版重验。原交付不能作为本次变更依据。", may_publish=False)
    if old:
        archive = origin(root,host,sid,row,record,candidate)
        review_current(root,host,sid,record,archive,candidate)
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
            successor(root,host,sid,path,value,rows,record["builder"])
            successors.append(path)
        else:
            owned.append(path)
    return dict(history="verified", historical_rules=record["rules"], current="clear",
                historical_version=archive["version"] if old else "current",
                successors=successors, owned=owned, may_publish=False)


def unrelated(host, sid, other, paths, epoch_id, remote, participants):
    proof = host.get("isolation",{}).get(sid,{}).get(other)
    if not proof:
        return False
    independent(proof, [*proof["participants"], *participants])
    return (proof["epoch"] == epoch_id and proof["task"] == sid and proof["other"] == other
            and proof["complete"] is True and proof["shared_base_verified"] is True
            and proof["candidate"] == pin(paths) and proof["evidence"].strip()
            and set(paths) <= set(proof["local"]) and set(remote) <= set(proof["remote"])
            and not (set(proof["local"]) | set(proof["local_dependencies"])).intersection(
                set(proof["remote"]) | set(proof["remote_dependencies"])))


def dependency_text(current, events):
    # 核对原始范围、逐项条件、追加和修订。一般交接备注不是新义务。
    parts = [current.get(k) for k in ("goal", "accept", "contract", "intent", "plan")]
    parts.append(current.get("registration", {}).get("row", [])[-1:])
    parts.extend(e for e in events if e["kind"] == "amend" or e.get("revision"))
    return " ".join(map(str, parts))


def agreed(reason):
    # 本参数由执行者据用户当次原话填写，仅筛查明显冲突，不验证身份。
    text = re.sub(r"\s", "", reason)
    return (bool(re.search(r"(?:用户|授权人|负责人|我)(?:已|明确|口头|书面|直接|确认)*(?:同意|批准|允许|接受|授权)", text))
            and not re.search(r"拒绝|不同意|反对|尚未|未获|未同意|未授权|撤回|撤销|暂缓|待定|待确认|待批准|待用户|不批准|不允许|不接受|不授权|否决|[？?]|请问|如果|假如|是否", text))


def local(root, source, skills, config, sid, rows, delta, exceptions=()):
    """做单项决定前，区分已证无关与未知，故障不能在任务收尾时消失。"""
    from . import lifecycle
    host = host_data(root)
    upgrades = check_install(root,host)
    absent = missing(host, rows)
    require(not absent, "missing_historical_task: " + ", ".join(absent))
    gaps = {}
    consent = {}
    dest, current = lifecycle.record_for(root,sid,rows[sid][1])
    events = journal.read(dest, current)["events"]
    dependency = dependency_text(current, events)

    def linked(other, paths=()):
        return (bool(re.search(r"(?<![A-Za-z0-9])"+re.escape(other)+r"(?![0-9])", dependency, re.I))
                or any(name in dependency for name in paths))

    for key, reason in exceptions:
        require(key != sid and key not in consent and agreed(reason), "bad_history_exception: 仅记录用户已明确同意的本次例外")
        consent[key] = reason.strip()
    for other, (_,row) in rows.items():
        if other == sid or row[3] not in ("doing", "done"):
            continue
        dest, rec = lifecycle.record_for(root,other,row)
        if "plan" not in rec:
            continue
        if row[3] == "doing":
            state, _ = lifecycle.verify_pages(dest, rec, row)
            failed = unresolved(state)
            if failed:
                reason = failure_reason(other, state, failed)
                if previous(rec, host) and not delta and not linked(other) and not scope.open_failures(state):
                    # 仅本号工作记录，无产品差异。仍在全局保留旧失败。
                    gaps[other] = reason + "。旧任务仍未解决，本项无产品差异且未声明依赖"
                    continue
                participants = [rec["builder"], lifecycle.record_for(root,sid,rows[sid][1])[1]["builder"]]
                require(independent_failure(root,host,sid,other,delta,state,participants), reason)
                gaps[other] = reason
            continue
        older = load(safe(dest,"completion.json"))["candidate"]
        shared = set(older).intersection(delta)
        if not shared and previous(rec, host):
            # 只读核对历史自身的原件和回执。后续版本可已另行修改其产品文件。
            lifecycle.verify_pages(dest,rec,row)
            if linked(other, older):
                require(other in consent, "history_dependency: "+other+"，请核对依赖或由用户同意本次例外")
            reason = consent.pop(other, None)
            gaps[other] = ("用户同意本次例外，" + reason if reason else "未发现本项直接关联") + "。旧版已结项，未按新版重验"
            continue
        if shared:
            require(host, "successor_authorization_required: "+other)
            for path in shared:
                edge = host.get("successors",{}).get(other,{}).get(path)
                require(edge and edge["owner"] == sid and edge["before"] == older[path]
                        and edge["after"] == delta[path] and edge["after"] != edge["before"]
                        and edge["epoch"] == epoch(root,host) and edge["evidence"].strip(),
                        "successor_authorization_required: "+path)
                new_record = lifecycle.record_for(root,sid,rows[sid][1])[1]
                independent(edge,[new_record["builder"],rec["builder"]])
                start = new_record["baseline"]
                if path in start["existing"]:
                    prior = start["existing"][path]
                else:
                    from .successor import tree
                    prior = tree(root,start["head"]).get(path)
                require(prior == older[path],"missing_prior_snapshot: "+path)
            state, final = lifecycle.verify_pages(dest,rec,row)
            if other in host.get("history", {}) or not current_tool(root, source, rec):
                arc = origin(root,host,other,row,rec,older)
                review_current(root,host,other,rec,arc,older)
            journal.validate_targets(root,dest,rec,state,historical=True)
            lifecycle.limits(root,config,rec,older,final["kb"],state,historical=True)
            lifecycle.validate_contract(root,skills,rec)
            require(all(changes.identity(root,p) == value or p in shared for p,value in older.items()),
                    "other_candidate_drift")
            continue
        try:
            state, final = lifecycle.verify_pages(dest,rec,row)
            verify(root,source,skills,config,rows,other,host,upgrades,state,final,rec,row,dest)
        except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
            participants = [rec["builder"], lifecycle.record_for(root,sid,rows[sid][1])[1]["builder"]]
            require(host and unrelated(host,sid,other,delta,epoch(root,host),older,participants)
                    and not set(delta).intersection(load(safe(dest,"completion.json"))["candidate"]),
                    "related_history_unresolved: "+other+" "+str(exc))
            gaps[other] = str(exc)
    require(not consent, "unused_history_exception")
    return gaps


def authorize_active(root, source, rec, state, delta, operation):
    """重评绑定真实当前输入，每个动作重新核准，不改已有事件或角色。"""
    if current_tool(root, source, rec):
        return
    # 可用新版工具从项目外处理上一补丁版本的在途任务。项目本身必须仍与开工完全一致。
    if (source != root and rec.get("verifier") == PREVIOUS and
            RELEASES.get(rec["rules"]) == "0.10.0" and current_tool(root, root, rec)):
        return
    host = host_data(root)
    require(host, "rules_changed: current_review_required")
    check_install(root,host)
    key = pin([rec,state["head"],delta,operation,epoch(root,host)])
    if "boundary" in state and not scope.current_scope(rec,state["events"]).get("inline"):
        key=pin([key,state["boundary"]["decision_sha"],scope.host(root,rec["id"])[0]])
    proof = host.get("reassessment",{}).get(key)
    require(proof and proof["task"] == rec["id"] and proof["operation"] == operation
            and proof["verified"] is True and not proof["missing"]
            and proof["evidence"].strip(), "rules_changed: current_review_required: "+key)
    independent(proof,[rec["builder"]]+[ev["owner"] for ev in state["events"]])
    if not rec.get("policy") or not rec.get("verifier"):
        prior = proof.get("previous_tool")
        require(prior and prior == host.get("install", {}).get("before_tool", policy(root)),
                "missing_active_tool_origin")
