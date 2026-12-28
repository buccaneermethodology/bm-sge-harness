"""宿主提供独立原件，项目只留关联摘要。预算写入不执行外部动作。"""
import json
import os
from pathlib import Path
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from . import candidate_audit, evidence_checks, experiment_budget as budget, reader_checks
from .common import digest, encoded, load, require, safe, write
from .orchestration import authority


def folder(root):
    base = Path(os.environ.get("SGE_CONTROL_ROOT", ""))
    require(base.is_absolute() and base.resolve() == base and base.is_dir()
            and not base.is_relative_to(root) and not root.is_relative_to(base),
            "external_control_root_required")
    return base


def original(base, name):
    path = safe(base, name)
    require(path.is_file() and path.stat().st_nlink == 1, "missing_control_original")
    return load(path)


def freeze(root, rec):
    base = folder(root)
    spec = original(base, "contract.json")
    modules = spec["modules"]
    require(spec["version"] == 1 and spec["session"] == rec["id"]
            and spec["base"] == rec["baseline"]["head"] and spec["goal"] == rec["goal"]
            and spec["criteria"] == rec["plan"]["criteria"]
            and isinstance(modules, dict) and modules
            and modules.keys() <= {"behavior", "trial", "reader", "handoff"}, "control_binding")
    if "behavior" in modules:
        rules = modules["behavior"]["rules"]
        require(set(rules) == {"R%d" % (i+1) for i in range(len(spec["criteria"]))},
                "control_requirements")
        for rule in rules.values():
            require(evidence_checks.oracle_digest(rule["oracle"]) == rule["oracle_digest"],
                    "oracle_not_frozen")
    return dict(binding=digest(encoded(spec)), modules=sorted(modules))


def read(root, rec):
    base = folder(root)
    spec = original(base, "contract.json")
    require(digest(encoded(spec)) == rec["controls"]["binding"], "control_contract_changed")
    return base, spec["modules"]


def init_ledger(base, rules):
    # 只在受信宿主显式初始化时建账。恢复及普通读取不创建目录或数据库。
    store = safe(base, "ledger")
    store.mkdir(mode=0o700)
    with closing(sqlite3.connect(store / "budget.db")) as db, db:
        db.execute("CREATE TABLE events(seq INTEGER PRIMARY KEY, event TEXT NOT NULL)")
        db.execute("CREATE TABLE anchor(scope TEXT PRIMARY KEY, head TEXT NOT NULL)")
        db.execute("INSERT INTO anchor VALUES(?,?)", (rules["scope"], budget.fingerprint([rules, []])))


def transact(base, spec, revision, request=None):
    rules, plan = spec["rules"], spec["plan"]
    path = safe(base, "ledger/budget.db")
    require(path.is_file() and path.stat().st_nlink == 1, "budget_missing")
    try:
        with closing(sqlite3.connect(path.as_uri()+"?mode=rw", uri=True, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT seq,event FROM events ORDER BY seq").fetchall()
            require([r[0] for r in rows] == list(range(1, len(rows)+1)), "budget_gap")
            history = [json.loads(r[1]) for r in rows]
            head = budget.fingerprint([rules, history])
            require(db.execute("SELECT scope,head FROM anchor").fetchall() ==
                    [(rules["scope"], head)], "budget_history_drift")
            ctx = dict(version=1, candidate=revision, rules=rules, plan=plan,
                       history=history, head=head, request=[], frozen=spec["frozen"],
                       samples=[], replay=spec["replay"], replay_digest=spec["replay_digest"])
            if request is None:
                return ctx
            require(request["head"] == head, "budget_stale")
            if request["kind"] == "reserve":
                grant = original(base, "grant.json")
                item = {k:request[k] for k in ("id","object","cap")}
                action = dict(spec["action"], cost=item["cap"])
                require(grant["scope"] == rules["scope"] and grant["source"] == rules["source"]
                        and item["object"] == action["target"]
                        and authority(action,grant,datetime.now(timezone.utc)) == "pass",
                        "budget_authority")
                answer = budget.evaluate(dict(ctx, request=[item]))
                require(len(answer["reservations"]) == 1, "budget_denied")
                event = answer["reservations"][0]
            else:
                require(request["kind"] == "receipt", "budget_operation")
                event = original(base, "receipt.json")
                require(event["kind"] == "receipt" and event["id"] == request["id"]
                        and event["scope"] == rules["scope"] and event["head"] == head,
                        "receipt_binding")
            after = history + [event]
            new = budget.fingerprint([rules, after])
            report = budget.evaluate(dict(ctx, history=after, head=new))
            require("remaining" in report, "invalid_budget_event")
            db.execute("INSERT INTO events VALUES(?,?)", (len(after), json.dumps(event)))
            db.execute("UPDATE anchor SET head=?", (new,))
            return dict(head=new, pending=report["pending"], remaining=report["remaining"],
                        check=report["checks"][1], may_publish=False, may_call=False)
    except sqlite3.Error as exc:
        raise ValueError("budget_storage_error") from exc


def process(root, rec, current, request):
    base, modules = read(root, rec)
    spec = modules["trial"]
    if request == {"kind":"init"}:
        init_ledger(base, spec["rules"])
        request = None
    result = transact(base, spec, current["revision"], request)
    return dict(head=result["head"], may_publish=False) if request is None else result


def evaluate(root, rec, current, name, *, closing=None):
    base, modules = read(root, rec)
    spec = modules[name]
    revision = current["revision"]
    if name == "trial":
        ctx = transact(base, spec, revision)
        ctx["samples"] = original(base, "samples.json")
        result = budget.evaluate(ctx)
    elif name == "behavior":
        observed = original(base, "observations.json")
        require(observed["candidate"] == current, "observation_candidate_drift")
        ctx = dict(spec, version=1, candidate=dict(base=current["base"], tree=current["tree"],
                   path=spec["path"], digest=revision), evidence=observed["evidence"],
                   history=observed["history"], facts=observed.get("facts", {}))
        for key in ("scenarios","manual","decision"):
            if key in observed:
                ctx[key] = observed[key]
        result = evidence_checks.evaluate(ctx)
    elif name == "reader":
        receipts = original(base, "reader-receipts.json") if (base/"reader-receipts.json").exists() else {}
        result = reader_checks.evaluate(dict(spec, receipts=receipts),
                                        root=safe(root, spec["directory"]), project=root)
    else:
        require(name == "handoff", "unknown_module")
        packet = original(base,"packet.json")
        require(packet["base"] == current["base"], "handoff_base")
        ctx = dict(spec, version=1, candidate=packet)
        receipt = original(base,"received.json")
        require(receipt["actor"] == spec["receiver"] and receipt["binding"] == rec["controls"]["binding"],
                "receiver_mismatch")
        result = candidate_audit.evaluate(dict(ctx,receipt=receipt["receipt"]),root=root,closing=closing)
    for row in result["checks"]:
        if row["status"] == "pass":
            row["evidence"] = [rec["controls"]["binding"], *row["evidence"]]
    return result


def receive(root, rec, actor):
    base, modules = read(root, rec)
    spec = modules["handoff"]
    require(spec["receiver"] == actor and actor != rec["builder"], "receiver_mismatch")
    ctx = dict(spec, version=1, candidate=original(base,"packet.json"))
    require(ctx["candidate"]["base"] == rec["baseline"]["head"], "handoff_base")
    ctx["receipt"] = candidate_audit.receive(root,ctx)
    require(candidate_audit.evaluate(ctx,root=root)["status"]=="pass", "handoff_failed")
    receipt = dict(actor=actor, time=datetime.now(timezone.utc).isoformat(),
                   binding=rec["controls"]["binding"],receipt=ctx["receipt"])
    with safe(base,"received.json").open("xb") as f:
        f.write(encoded(receipt))
    return dict(received=True, independent=False, may_publish=False)


def adapters(root, rec, current, *, closing=None):
    return {n:lambda _, name=n: evaluate(root,rec,current,name,closing=closing)
            for n in rec.get("controls",{}).get("modules",[])}


def audit(root, rec, state):
    base, _ = read(root, rec)
    rows = []
    for event in state["events"]:
        if event["kind"] != "record":
            continue
        rows.append(dict(id=len(rows)+1, time=event["time"], version=event["candidate"],
                         input=event["input"], entry=event["entry"], access=event["owner"],
                         result="通过" if event["outcome"]=="passed" else "失败"))
    require(rows, "audit_empty")
    report = dict(records=candidate_audit.public_log(rows), head=state["head"], may_publish=False)
    path = safe(base, "audit-"+state["head"]+".json")
    if path.exists():
        require(load(path)==report,"audit_drift")
    else:
        write(path,encoded(report))
    return report
