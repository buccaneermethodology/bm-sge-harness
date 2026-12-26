"""历史原件只读。核对仓外保存的旧快照、升级清单和当前适用条件。"""
import os
from . import changes, board, journal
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


def host_data(root):
    return ledger(root) if os.getenv("SGE_COMPAT_LEDGER") else {}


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


def origin(root, host, sid, row, record, candidate):
    archive = host.get("history",{}).get(sid)
    require(archive, "rules_changed: missing_trusted_history: "+sid)
    independent(archive, [record["builder"]])
    require(archive["repo"] == host["repo"] and archive["rules"] == record["rules"]
            and archive["snapshot"] == snapshot(root,sid,row)
            and archive["candidate"] == candidate and archive["verified"] is True
            and archive["base"] == record["baseline"]["head"]
            and all(archive[k].strip() for k in ("tool","version","evidence","index")),
            "history_snapshot_mismatch: "+sid)
    require(archive["rules"] == pin(archive["configuration"])
            and set(archive["configuration"]) == {"project.json","skills.lock.json","routing.json"},
            "unknown_historical_rules: "+sid)
    if host.get("install") and archive["version"] == host["install"]["before_version"]:
        require(archive["tool"] == host["install"]["before_tool"], "historical_tool_mismatch")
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


def successor(root, host, sid, path, value, rows):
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
    independent(edge,[record["builder"]])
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
    old = (record["rules"] != lifecycle.rule_hash(source) or sid in host.get("history",{})
           or ("policy" in record and record["policy"] != policy(root)))
    if old:
        archive = origin(root,host,sid,row,record,candidate)
        review_current(root,host,sid,record,archive,candidate)
    journal.validate_targets(root,dest,record,state,historical=True)
    lifecycle.limits(root,config,record,candidate,final["kb"],state)
    lifecycle.validate_contract(root,skills,record)
    observed = changes.task_delta(root, record)
    owned = []
    successors = []
    for path, value in candidate.items():
        if path in upgrades and upgrades[path][0] == value:
            successors.append(path)
        elif path not in observed or observed[path] != value or changes.identity(root,path) != value:
            successor(root,host,sid,path,value,rows)
            successors.append(path)
        else:
            owned.append(path)
    return dict(history="verified", historical_rules=record["rules"], current="clear",
                historical_version=archive["version"] if old else "current",
                successors=successors, owned=owned, may_publish=False)


def unrelated(host, sid, other, paths, epoch_id):
    proof = host.get("isolation",{}).get(sid,{}).get(other)
    if not proof:
        return False
    independent(proof, proof["participants"])
    return (proof["epoch"] == epoch_id and proof["task"] == sid and proof["other"] == other
            and proof["complete"] is True and proof["shared_base_verified"] is True
            and proof["candidate"] == pin(paths) and proof["evidence"].strip()
            and set(paths) <= set(proof["local"])
            and not set(proof["local"]).intersection(proof["remote"])
            and not set(proof["local_dependencies"]).intersection(proof["remote_dependencies"]))


def local(root, source, skills, config, sid, rows, delta):
    """做单项决定前，区分已证无关与未知，故障不能在任务收尾时消失。"""
    from . import lifecycle
    host = host_data(root)
    upgrades = check_install(root,host)
    gaps = {}
    for other, (_,row) in rows.items():
        if other == sid or row[3] != "done":
            continue
        dest, rec = lifecycle.record_for(root,other,row)
        if "plan" not in rec:
            continue
        if (rec["rules"] == lifecycle.rule_hash(source) and other not in host.get("history",{})
                and ("policy" not in rec or rec["policy"] == policy(root))):
            continue
        try:
            state, final = lifecycle.verify_pages(dest,rec,row)
            verify(root,source,skills,config,rows,other,host,upgrades,state,final,rec,row,dest)
        except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
            require(host and unrelated(host,sid,other,delta,epoch(root,host))
                    and not set(delta).intersection(load(safe(dest,"completion.json"))["candidate"]),
                    "related_history_unresolved: "+other+" "+str(exc))
            gaps[other] = str(exc)
    return gaps


def authorize_active(root, source, rec, state, delta, operation):
    """重评绑定真实当前输入，每个动作重新核准，不改已有事件或角色。"""
    from . import lifecycle
    if (rec["rules"] == lifecycle.rule_hash(source)
            and ("policy" not in rec or rec["policy"] == policy(root))):
        return
    host = host_data(root)
    require(host, "rules_changed: current_review_required")
    check_install(root,host)
    key = pin([rec,state["head"],delta,operation,epoch(root,host)])
    proof = host.get("reassessment",{}).get(key)
    require(proof and proof["task"] == rec["id"] and proof["operation"] == operation
            and proof["verified"] is True and not proof["missing"]
            and proof["evidence"].strip(), "rules_changed: current_review_required: "+key)
    independent(proof,[rec["builder"]]+[ev["owner"] for ev in state["events"]])
