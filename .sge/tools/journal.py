"""从开工原件与追加记录重建任务。收尾、展示和检查共用同一回放。"""
import re
import os
import html
from pathlib import Path
from urllib.parse import quote

from . import scope as trace_scope
from . import orchestration, board, inventory, routing, changes
from .common import digest, encoded, load, require, safe, write

LEVELS = ("local", "snapshot", "index", "commit", "remote")
PAGES = {"Goal.md", "Execution.md", "Closeout.md", "README.md"}
LABEL = dict(local="本地", snapshot="快照", index="正式索引", commit="提交", remote="远端")
OUTCOME = dict(passed="已执行，报告通过", failed="失败", blocked="受阻", pending="待验证",
               deferred="获准延期，未实现", replaced="已变更")
SYSTEM = PAGES | {"completion.json", "continuation", "start.json", "final.json", "pre.json", "admitted.json", "authorization.json",
                  "pre.request.json", "final.request.json", "events", "review-cards", "feedback"}


def filled(*values):
    return all(isinstance(v, str) and v.strip() and v.strip().casefold() not in
               {"待填", "占位", "todo", "tbd", "...", "…", "-", "无", "n/a"} for v in values)


def evidence(dest, name):
    require(filled(name) and Path(name).parts and Path(name).as_posix() == name
            and Path(name).parts[0].casefold() not in {p.casefold() for p in SYSTEM}
            and not Path(name).parts[0].casefold().startswith(("recovery-",".recovered-"))
            and not name.endswith(".sig"), "execution_evidence_required")
    path = safe(dest, name)
    require(path.is_file() and path.stat().st_nlink == 1, "missing_evidence: " + name)
    raw = path.read_bytes()
    require(raw.strip() and raw.strip() not in (b"{}", b"[]", b"null"), "empty_evidence: " + name)
    if path.suffix.lower() in (".md", ".txt", ".log"):
        lines = [s.strip() for s in raw.decode().splitlines()]
        require(any(filled(s) and not s.startswith(("#", "```", "<!--"))
                    and re.search(r"\w", s) and s.casefold() not in
                    ("pass", "ok", "done", "passed", "通过", "已完成") for s in lines),
                "evidence_body_required: " + name)
    return digest(raw)


def initial(args, route, baseline):
    plan = dict(version=1, case_tracking=True, stage=args.stage, source=args.source, counterexample=args.counterexample,
                level=args.level, criteria=args.accept, predecessor=None,
                authorization=args.authorization, target=args.target)
    require(filled(*args.accept, args.source) and (not args.stage or filled(args.stage)),
            "incomplete_contract")
    require(not args.counterexample or filled(args.counterexample), "invalid_counterexample")
    require(not (route["high"] or route["external"]) or filled(args.counterexample),
            "counterexample_required")
    if args.from_handoff or args.handoff_sha256:
        require(args.from_handoff and args.handoff_sha256, "handoff_digest_required")
        incoming = load(args.from_handoff)
        packet = incoming.get("packet", incoming)
        require(digest(encoded(packet)) == args.handoff_sha256, "handoff_digest_mismatch")
        require(packet["version"] in (1,2) and packet["state"] == "doing" and packet["pending"]
                and packet["base"] == baseline["head"] and baseline["head"]
                and not baseline["existing"], "clean_handoff_base_required")
        if packet["version"] == 1:
            require(not ({"intent","boundary","trace_required"} & packet.keys()),"handoff_scope_mismatch")
        if packet["version"] == 2:
            require(packet["boundary"]["head"] == packet["head"] and packet["boundary"]["scope_root"]
                    == digest(encoded(packet["intent"])) and packet["trace_required"] ==
                    (not packet["intent"].get("inline",False)), "handoff_scope_mismatch")
        require(route["high"] and (not packet["external"] or route["external"]),
                "handoff_risk_required")
        plan["predecessor"] = dict(packet=packet, sha256=args.handoff_sha256)
    return plan


def specialist(record):
    route = record["route"]
    names = [s for s in route["skills"] if s in routing.SPECIALISTS.values()]
    if route.get("review_heuristics", {}).get("requirement") == "required":
        names.append("review-heuristics")
    return names


def item(expected, source, owner, level, example, status="pending", external=False):
    require(filled(expected, source, owner) and level in LEVELS, "invalid_requirement")
    return dict(expected=expected, source=source, owner=owner, level=level,
                counterexample=example, status=status, external=external or level == "remote")


def scope(record):
    plan = record["plan"]
    if "scope_version" in record or "intent" in record or "scope_root" in record or plan["version"]==2:
        require(record.get("scope_version")==2 and plan["version"]==2 and
                record["scope_root"]==digest(encoded(record["intent"])), "scope_version_required")
    require(plan["version"] in (1,2) and plan["criteria"]
            and "\n".join(plan["criteria"]) == record["accept"], "original_requirements_changed")
    require((plan["level"] not in ("index", "commit", "remote") or record["route"]["high"])
            and (plan["level"] != "remote" or record["route"]["external"]), "incorrect_risk_level")
    items = {f"R{i}": item(v, plan["source"], record["builder"], plan["level"], plan["counterexample"], external=record["route"]["external"])
             for i, v in enumerate(plan["criteria"], 1)}
    if record.get("origin_kind") == "manual":
        for key, group in (("M", "checks"), ("F", "failures")):
            for i, required in enumerate(record[group],1):
                fact = item(required["expected"], required["source"], record["builder"],
                            "local", plan["counterexample"])
                fact.update(entry=required["entry"], input=required["input"], parent=required["parent"])
                items[key+str(i)] = fact
    parent = plan["predecessor"]
    if parent:
        packet = parent["packet"]
        require(digest(encoded(packet)) == parent["sha256"] and packet["pending"]
                and record["route"]["high"] and (not packet["external"] or record["route"]["external"])
                and packet["base"] == record["baseline"]["head"] and not record["baseline"]["existing"],
                "handoff_binding_mismatch")
        for key, old in packet["pending"].items():
            require(re.fullmatch(r"(?:P-)*R[1-9][0-9]*", key), "invalid_inherited_item")
            items["P-" + key] = item(old["expected"], "接续 " + packet["id"] + " / " + key,
                                     record["builder"], old["level"], old["counterexample"], external=old["external"])
    for name in specialist(record):
        purpose = {"pdi": "核查问题、根因与复验", "llm-artifact-evaluator": "比较样本、依据和反例",
                   "review-heuristics": "核对用户承诺、反例和对照"}
        items[name] = item(purpose[name], "技能专项动作", record["builder"], "local",
                           "只读技能说明不能证明执行")
    for entry in items.values():
        if entry["external"]:
            entry.update(authorization=plan.get("authorization"), target=plan.get("target"))
    return items


def authority(dest, record, items, key):
    entry = items[key]
    if filled(entry.get("authorization"), entry.get("target")):
        return dict(source=entry["authorization"], target=entry["target"])
    path = safe(dest, "authorization.json")
    require(path.is_file(), "external_authority_missing: " + key)
    data = load(path)
    require(filled(*(data.get(k) for k in ("owner", "action", "target", "scope", "validity", "source"))),
            "incomplete_authority_reference")
    return dict(source=digest(path.read_bytes()), target=data["target"])


def apply(dest, record, items, event, root=None):
    kind = event["kind"]
    require(filled(event["owner"]), "owner_required")
    if "sha256" in event and "verifier" in record:
        path = safe(dest, event.get("evidence") or event["decision"])
        require(path.is_file() and event.get("executable") is bool(path.stat().st_mode & 0o111),
                "evidence_drift: mode " + path.name)
    if "intake" in record["route"] and kind in ("amend", "observe"):
        facts = (orchestration.intake(event["accept"] or "")["facts"] if kind == "amend"
                 else event["payload"].get("facts", {}))
        for trigger, name in (("finding", "pdi"), ("generated_artifact", "llm-artifact-evaluator")):
            if facts.get(trigger):
                previous_cases = items.get(name,{}).get("unresolved_cases")
                items[name] = item("补核问题、根因、同例及对照" if trigger == "finding" else "冻结模型原答和独立参照",
                                   event.get("source") or event["evidence"], event["owner"], "local",
                                   "选择技能不能证明执行")
                if previous_cases:
                    items[name]["unresolved_cases"] = previous_cases
    if kind == "observe":
        require("intake" in record["route"], "legacy_observation_unsupported")
        require(evidence(dest, event["evidence"]) == event["sha256"]
                and load(safe(dest, event["evidence"])) == event["payload"], "observation_drift")
        orchestration.observation(event["payload"])
    elif kind == "trace":
        require(record.get("scope_version")==2 and isinstance(event["data"],dict),"scope_v2_required")
    elif kind == "note":
        require(filled(event["next"]), "next_required")
    elif kind == "amend":
        key = event["replaces"] or event["defer"]
        require(filled(event["because"], event["source"]) and not
                (event["replaces"] and event["defer"]), "change_reason_required")
        if key:
            require(key in items and key not in specialist(record) and key not in routing.SPECIALISTS.values()
                    and items[key]["status"] not in ("replaced", "deferred"),
                    "invalid_scope_change")
            require(event["decision"] and evidence(dest, event["decision"]) == event["sha256"],
                    "scope_decision_required")
            items[key].update(status="deferred" if event["defer"] else "replaced", owner=event["owner"])
        if not event["defer"]:
            require(filled(event["counterexample"]), "counterexample_required")
            number = 1 + sum(k.startswith("R") for k in items)
            items[f"R{number}"] = item(event["accept"], event["source"], event["owner"],
                                       event["level"], event["counterexample"],
                                       external=event["external"])
            if items[f"R{number}"]["external"]:
                items[f"R{number}"].update(authorization=event["authorization"], target=event["target"])
    elif kind == "record":
        key = event["item"]
        require(key in items and items[key]["status"] not in ("replaced", "deferred"),
                "inactive_requirement: " + key)
        target = items[key]
        if record.get("origin_kind") == "manual":
            require(not Path(event["evidence"]).parts[0].casefold().startswith(".recovered-")
                    and Path(event["evidence"]).parts[0].casefold() not in ("original","accession.json","recovery.json"),
                    "manual_external_evidence_required")
            if "entry" in target:
                require((target["entry"],target["input"]) == (event["entry"],event["input"]),
                        "manual_case_mismatch")
                if key.startswith("F") and event["outcome"] == "passed":
                    require(filled(event["before"]), "reproduction_or_control_required: "+key)
        require(event["outcome"] in ("passed", "failed", "blocked")
                and filled(event["entry"], event["input"], event["observed"],
                           target["counterexample"] or event["counterexample"]),
                "execution_facts_or_counterexample_required: " + key)
        name = event["evidence"]
        if record["plan"].get("case_tracking"):
            require(Path(name).parts and Path(name).parts[0] not in {"Progress.md","registration.json","cancel.json"},
                    "execution_evidence_required")
            cases = target.setdefault("unresolved_cases", [])
            same = [c for c in cases if (c["entry"], c["input"]) == (event["entry"], event["input"])]
            if event["outcome"] == "passed" and cases:
                require(same, "unmatched_retest: "+key)
                require(filled(event["before"]), "reproduction_or_control_required: "+key)
                require(not any(c["sha256"] == event["sha256"] or c["evidence"] == name for c in cases),
                        "retest_evidence_reuse: "+key)
                cases[:] = [c for c in cases if c not in same]
            elif event["outcome"] != "passed":
                cases.append({k:event[k] for k in ("entry","input","evidence","sha256","observed")})
        require(evidence(dest, name) == event["sha256"], "evidence_drift: " + name)
        if event["outcome"] == "passed":
            if key not in specialist(record) and set(record["route"]["work"]) & {"repair", "experiment"}:
                require(filled(event["before"]), "reproduction_or_control_required: " + key)
            level = target["level"]
            if target["external"]:
                require(event.get("authority") == authority(dest, record, items, key),
                        "authority_reference_changed")
            if level in ("index", "commit"):
                inventory.verify(root, safe(dest, name), level, record["baseline"]["head"])
            if level == "remote":
                inventory.remote(root, event["authority"]["target"], safe(dest, name))
        target.update(status=event["outcome"], evidence=name, owner=event["owner"],
                      counterexample=target["counterexample"] or event["counterexample"],
                      observed=event["observed"])
        if target.get("unresolved_cases") and event["outcome"] == "passed":
            target.update(status="failed",observed="另有未复验样本，见逐次记录")
    else:
        raise ValueError("unknown_event")


def read(dest, record, *, final=False):
    items = scope(record)
    events = []
    previous = digest(encoded(record))
    folder = safe(dest, "events")
    if folder.exists():
        for n, path in enumerate(sorted(folder.iterdir()), 1):
            require(path.name == f"{n:06d}.json", "event_sequence_changed")
            event = load(path)
            require(event["previous"] == previous and path.read_bytes() == encoded(event),
                    "event_chain_changed")
            apply(dest, record, items, event)
            previous = digest(encoded(event))
            events.append(event)
    pending = {k: v for k, v in items.items() if v["status"] not in ("passed", "deferred", "replaced")}
    if final:
        require(not pending, "unresolved_requirements: " + ", ".join(pending))
        require(any(v["status"] == "passed" for k, v in items.items() if k not in specialist(record) and k not in routing.SPECIALISTS.values()),
                "no_verified_requirement")
    return trace_scope.attach(dest,record,dict(pending=pending, items=items, events=events, head=previous))


def trusted_receipt(root, event):
    # 宿主在候选树外核对参与者、来源和原件，按原件摘要提供独立者身份。
    path = os.getenv("SGE_REVIEW_LEDGER")
    if not path or event["payload"]["kind"] in ("facts", "reply"):
        return False
    ledger = Path(path)
    require(ledger.is_absolute() and ledger.resolve() == ledger and root not in ledger.parents,
            "external_ledger_required")
    receipt = load(ledger).get(event["sha256"], {})
    return (receipt.get("independent") is True and receipt.get("actor") == event["payload"]["actor"]
            and receipt.get("origin") == event["payload"]["origin"])


def append(root, dest, record, args, state):
    fields = dict(observe="evidence", note="next", amend="source because replaces defer decision accept counterexample level high external authorization target",
                  record="item entry input observed outcome evidence before counterexample")
    event = (trace_scope.trace(root,dest,record,state,args) if args.command=="trace" else
             {k: getattr(args, k) for k in fields[args.command].split()})
    if event is None:
        return state
    event.update(kind=args.command, owner=args.owner or record["builder"], previous=state["head"])
    if args.command == "observe":
        event["sha256"] = evidence(dest, args.evidence)
        payload = load(safe(dest, args.evidence))
        orchestration.observation(payload)
        if payload["kind"] != "facts":
            current = orchestration.candidate(root, record, state, changes.task_delta(root, record))
            require(payload["candidate"] == current, "review_candidate_mismatch")
        event["payload"] = payload
        event["verified"] = trusted_receipt(root, event)
    if args.command == "record":
        event["sha256"] = evidence(dest, args.evidence)
        event["candidate"] = digest(encoded(changes.task_delta(root, record)))
        if "controls" in record:
            from datetime import datetime, timezone
            event["time"] = datetime.now(timezone.utc).isoformat()
        if args.outcome == "passed" and state["items"].get(args.item, {}).get("external"):
            event["authority"] = authority(dest, record, state["items"], args.item)
    if args.command == "amend":
        if args.replaces or args.defer:
            require(args.decision, "scope_decision_required")
            event["sha256"] = evidence(dest, args.decision)
            if "intake" in record["route"]:
                previous = state["items"][args.replaces or args.defer]["expected"]
                weaker = (("保存" in previous or "重开" in previous) and "预览" in (args.accept or "")
                          and "重开" not in args.accept)
                event["scope_change"] = dict(old=previous, new=args.accept, reason=args.because,
                    loss=args.loss or previous, successor=args.successor, responsible=event["owner"],
                    approval_required=True, decision=event["decision"], weakening=weaker)
        if args.level == "remote":
            event["external"] = True
        if args.accept and routing.high_risk(args.accept):
            event["high"] = True
        if args.accept and re.search(r"推送|对外发布|线上发布|\bgit push\b", args.accept, re.I):
            event["external"] = True
    if "sha256" in event and "verifier" in record:
        name = event.get("evidence") or event["decision"]
        event["executable"] = bool(safe(dest, name).stat().st_mode & 0o111)
    if record.get("scope_version")==2:
        if event["kind"]=="amend" and (event["replaces"] or event["defer"]):
            require(record["intent"].get("inline") and not any(e.get("revision") for e in state["events"]),
                    "scope_decision_required: trace --sync")
        trace_scope.stamp(root,record,event,state["events"])
    apply(dest, record, state["items"], event, root)
    if record.get("scope_version")==2:
        updated = dict(items=state["items"],events=state["events"]+[event],head=digest(encoded(event)),
                       pending={k:v for k,v in state["items"].items() if v["status"] not in ("passed","deferred","replaced")})
        return trace_scope.attach(dest,record,updated)
    if record.get("origin_kind") == "manual":
        require(event["kind"] != "amend" or not (event["replaces"] or event["defer"]), "manual_scope_change_requires_review")
        events = state["events"] + [event]
        return dict(items=state["items"], events=events, head=digest(encoded(event)),
                    pending={k:v for k,v in state["items"].items() if v["status"] != "passed"})
    folder = safe(dest, "events")
    folder.mkdir(exist_ok=True)
    with (folder / f"{len(state['events']) + 1:06d}.json").open("xb") as out:
        out.write(encoded(event))
    return read(dest, record)


def validate_targets(root, dest, record, state, historical=False):
    # 历史只核收尾时所指提交，允许随后另有合规提交。验收前仍需匹配现场。
    for key, target in state["items"].items():
        level = target["level"]
        if target["status"] != "passed" or level not in ("index", "commit", "remote"):
            continue
        path = safe(dest, target["evidence"])
        baseline = record["baseline"]["head"]
        if level == "remote":
            inventory.remote(None if historical else root, authority(dest, record, state["items"], key)["target"], path)
            if historical:
                changes.git(root, "merge-base", "--is-ancestor", load(path)["commit"], "HEAD")
        else:
            inventory.verify(root, path, level, baseline, historical=historical)


def packet(record, state, report=None):
    pending = {k: v for k, v in state["pending"].items() if k not in specialist(record) and k not in routing.SPECIALISTS.values()}
    if not pending and report and not report.get("can_finalize", True):
        # 仅审查未完成时允许交接。继承原条件，不继承已通过的结论。
        pending = {k:v for k,v in state["items"].items() if k.startswith(("R","P-"))
                   and v["status"] == "passed"}
    extra = {}
    if "boundary" in state:
        b = state["boundary"]
        doc = trace_scope.current_scope(record,state["events"])
        if b["blockers"] and not doc.get("inline"):
            pending.update({k:v for k,v in state["items"].items() if k.startswith(("R","P-"))})
        extra = dict(intent=doc, boundary=b, trace_required=not doc.get("inline",False))
    require(pending, "no_pending_requirements")
    return dict(version=2 if extra else 1, **extra, id=record["id"], base=record["baseline"]["head"], state="doing",
                goal=record["goal"], original=digest(encoded(record)), head=state["head"],
                pending=pending, external=record["route"]["external"] or any(
                    e.get("external") for e in state["events"]),
                prior_evidence={e["evidence"]: e["sha256"] for e in state["events"] if "evidence" in e})


def pointer(record, state, done):
    stage = record["plan"]["stage"]
    edits = sum(e["kind"] == "amend" for e in state["events"])
    status = "已按证据收尾" if done else "进行中"
    if stage:
        status += " · " + board.cell(stage)
    if edits:
        status += f" · 范围变更 {edits} 次，详见记录"
    if state["pending"]:
        status += " · 待办 " + "、".join(state["pending"])
    if record.get("origin_kind") == "manual":
        status += " · 人工接续"
    elif record["plan"].get("case_tracking"):
        status += " · " + record["registration"]["row"][7]
        if not done and any(v["status"] in ("failed","blocked") for v in state["pending"].values()):
            status += " · 有失败或受阻，查执行页"
    if "boundary" in state:
        b=state["boundary"]
        status = board.cell(trace_scope.summary(b))+" · "+status+" <!-- "+b["scope_root"]+" "+b["decision_sha"]+" -->"
    return status + " <!-- " + state["head"] + " -->"


def next_cell(record,state,done):
    if not done:
        return board.cell(handover(record,state))
    if "boundary" in state:
        return board.cell(state["boundary"]["owner"]+" · 按需跟进")
    return "按需跟进"


def handover(record, state):
    prefix = ("对外动作先核对授权。" if any(v["external"] for v in state["pending"].values()) else "")
    if state["events"] and state["events"][-1]["kind"] == "note":
        last = state["events"][-1]
        return prefix + last["owner"] + " · " + last["next"]
    if state["pending"]:
        if record["plan"].get("case_tracking"):
            if not state["events"] and record.get("origin_kind") != "manual":
                return prefix + html.unescape(record["registration"]["row"][6])
            key, item = next(iter(state["pending"].items()))
            cases = item.get("unresolved_cases")
            return prefix + item["owner"] + (" 复验 "+key+" "+cases[0]["input"] if cases
                                             else " 核对 "+key+" "+item["expected"])
        return prefix + "核对 " + "、".join(state["pending"])
    if state.get("boundary",{}).get("blockers"):
        b=state["boundary"]
        return prefix+b["owner"]+" · "+b["next"]
    return "核对证据后执行 finish"


def link(name):
    return f"[{board.cell(name)}]({quote(name, safe='/')})"


def actions(record, state, final=None):
    # 只陈述真正执行过的检查。声明了严格合同才有合同包检查。
    route = record["route"]
    facts = {
        routing.CORE: ("scripts/task_classifier.py", "分类为 " + route["classification"]),
        routing.BOARD: ("scripts/validate_dashboard.py", "已核对登记表，任务 " + record["id"]),
        routing.CONTRACT: ("scripts/validate_contract_package.py" if record["contract"] else "轻量约定",
                           ("已核合同包 " + record["contract"]) if record["contract"] else
                           ("逐项证据已核对" if final else "验收条件见目标，收尾待核")),
        routing.KB: ("render --check", ("阅读页已核，知识源 " + final["kb"]) if final else "收尾待核"),
    }
    if "review-heuristics" in route["skills"] and "review-heuristics" not in specialist(record):
        facts["review-heuristics"] = ("SKILL.md", "可选参考，选择不代表执行")
    for name in specialist(record):
        entry = state["items"][name]
        facts[name] = (entry.get("evidence", "已选，待记录"), OUTCOME[entry["status"]])
    for name in routing.SPECIALISTS.values():
        if name in state["items"] and name not in route["skills"]:
            entry = state["items"][name]
            facts[name] = (entry.get("evidence", "动态增选，待记录"), OUTCOME[entry["status"]])
    if record["plan"].get("case_tracking"):
        facts[routing.BOARD] = ("scripts/validate_dashboard.py","表结构检查，不证明内容验收或人工阅读")
    return {key: dict(entry=value[0], result=value[1], source=route["skill_sources"].get(key, {"source":"project"})["source"])
            for key, value in facts.items() if key in route["skills"] or "intake" not in route or key in state["items"]}


def pages(record, state, final=None):
    clean = board.cell
    plan = record["plan"]
    events, items = state["events"], state["items"]
    expanded = (record["route"]["high"] or record["route"]["external"] or plan["stage"] or "legacy_start" in record or len(items) > 1 or plan["predecessor"]
                or any(e["kind"] != "record" or e["outcome"] != "passed" for e in events))
    intro = [f"# {record['id']} · {clean(record['goal'])}", "",
             f"主线 {clean(record['track'])} · 阶段 {clean(plan['stage'] or '单项任务')} · "
             f"实施 {clean(record['builder'])} · [登记](../../Sessions.md) · [跨任务决定](../../Decisions.md)"]
    if "boundary" in state:
        b=state["boundary"]
        intro += ["",clean(trace_scope.summary(b)), "", "缺口 "+clean("、".join(b["blockers"]) or "另核原准入条件"),
                  "", "判断 "+b["decision_sha"]]
    if record.get("origin_kind") == "manual":
        intro = [line.replace("../../", "../../../") for line in intro]
        intro += ["", "原开工时间未知。接续时间 "+clean(record["continued_at"])+" · [原登记](../README.md) · [接续原件](accession.json)"]
    elif plan.get("case_tracking"):
        row = record["registration"]["row"]
        intro += ["", "首次登记范围及依赖 · "+row[7], "", "登记首步见本页末尾的首次登记。",
                  "", "仅按所列证据判断。外部操作、业务批准和独立复核须分别查证。"]
    if "legacy_start" in record:
        intro[-1] = intro[-1].replace("../../", "../../../")
    goal = ["## 目标和验收条件", "", "[开工原件](start.json) · " + clean(record["accept"])]
    if record.get("origin_kind") == "manual":
        goal[2] = "[接续原件](accession.json) · "+clean(record["accept"])
    if "legacy_start" in record:
        goal += ["", "沿用[旧登记](../start.json)与[旧记录](../README.md)，原签署不覆盖本次接续。"]
    if record.get("upgrade_head"):
        goal += ["", "工具迁移已另行提交，边界为 `" + record["upgrade_head"] + "`。产品差异仍按原起点核对。"]
    if plan["predecessor"]:
        old = plan["predecessor"]["packet"]
        goal += ["", f"接续 {clean(old['id'])}，原任务仍待处理。交接摘要 `{plan['predecessor']['sha256']}`。"]
    for key, v in items.items():
        goal += ["", f"**{key}** · {OUTCOME[v['status']]} · {LABEL[v['level']]} · {clean(v['owner'])} · {clean(v['source'])}",
                 "", clean(v["expected"]), "", "反例或限制为 " + clean(v["counterexample"] or "待补")]
    execution = ["## 实际执行、失败与复验", "",
                 ("接续基线 `" if record.get("origin_kind") == "manual" else "开工基线 `") + (record["baseline"]["head"] or "未建立") + "`。下列动作来自任务规则。"]
    for key, action in sorted(record["route"]["actions"].items()):
        execution += ["", f"- `{key}` {clean(action)}"]
    execution += ["", "### 技能和已核对的动作", ""]
    for name, row in actions(record, state, final).items():
        execution += [f"- `{name}` · {clean(row['source'])} · {clean(row['entry'])} · {clean(row['result'])}"]
    execution += ["", "### 逐次记录"]
    if plan.get("case_tracking"):
        execution += ["", "从验收项反查原件。下列编号对应事件，失败后须保留修复说明和原输入。"]
        for key in items:
            refs = [f"[{n}](events/{n:06d}.json)" for n, e in enumerate(events,1)
                    if e.get("item")==key]
            execution += ["", key+" · "+(" → ".join(refs) if refs else "未执行")]
    failures = {}
    for n, e in enumerate(events, 1):
        title = f"[第 {n} 条](events/{n:06d}.json) · {clean(e['owner'])} · "
        if e["kind"] == "trace":
            text = "按原件核对范围与逐项观察，详见本次事件"
        elif e["kind"] == "observe":
            text = "重判断据 " + link(e["evidence"]) + " · " + clean(e["payload"]["kind"])
        elif e["kind"] == "note":
            text = "交接 " + clean(e["next"])
        elif e["kind"] == "amend":
            text = ("变更 " + clean(e["source"]) + " · " + clean(e["because"]) + " · "
                    + clean(e["accept"] or ("延期 " + e["defer"])))
            if e["replaces"] or e["defer"]:
                text += " · 涉及 " + (e["replaces"] or e["defer"]) + " · 决定 " + link(e["decision"])
        else:
            text = (e["item"] + " · " + OUTCOME[e["outcome"]] + " · " + clean(e["entry"])
                    + " · 输入 " + clean(e["input"])
                    + ((" · 原现象或对照 " + clean(e["before"])) if e["before"] else "")
                    + " · 观察 " + clean(e["observed"]) + " · " + link(e["evidence"]))
            if plan.get("case_tracking"):
                case = (e["item"], e["entry"], e["input"])
                if e["outcome"] != "passed":
                    failures.setdefault(case, []).append(n)
                elif case in failures:
                    text += " · 复验对应 " + "、".join(f"[第 {i} 条](events/{i:06d}.json)"
                                                     for i in failures.pop(case))
        execution += ["", "- " + title + text]
    if "boundary" in state:
        doc=trace_scope.current_scope(record,events)
        for seg in doc.get("segments",[]):
            goal += ["", clean(seg["id"]+" · "+seg["source_id"]+" · "+seg["locator"]+" · "+
                               seg["disposition"]+" · "+seg["reason"]+" · "+"、".join(seg["assertion_ids"]))]
        for a in doc.get("requirements",[]):
            goal += ["",clean(a["id"]+" · "+a["scenario"]+" · "+a["expected"]+" · 反例 "+a["negative"])]
        for key,v in b["evidence_index"].items():
            if isinstance(v,list):
                execution += ["",clean(key+" · "+v[0]+" · "+v[3])+" · "+link(v[1])+" · "+clean(v[2])]
    if not events:
        execution += ["", "尚无执行证据。"]
    end = ["## 收尾与结论边界" if final else "## 阶段小结 · 尚未关单", ""]
    if "boundary" in state:
        end += [clean(trace_scope.summary(b)), "", "判断 "+b["decision_sha"],""]
        for key,v in b["results"].items():
            end.append("- "+clean(key+" · "+v.get("status",v.get("task"))))
    for key, v in items.items():
        end += [f"- {key} · {OUTCOME[v['status']]} · {clean(v['owner'])}"
                + (" · " + link(v["evidence"]) if "evidence" in v else "")]
    if final:
        end += ["", f"按证据收尾 · [收尾原件](completion.json) · 知识源 `{final['kb']}`。",
                "", "仅覆盖列出的结果。此处不声明独立验收或业务批准。"]
        if any(v["status"] == "deferred" for v in items.values()):
            end += ["", "延期内容仍未实现，详见执行页的决定。"]
    else:
        end += ["", "当前仍在进行中。下一步 " + clean(handover(record, state)).rstrip("。") + "。"]
    end += ["", "本页不授予对外操作权限。临时索引、本地提交、远端回读分别核对。"]
    if "intake" in record["route"]:
        end += ["", "审查状态以当前候选为准，恢复时用 resume 重核工作树和范围。"]
        if final:
            for check in final["assessment"]["checks"]:
                end += ["", clean(check["id"]) + " · " + clean(check["reason"])]
    if expanded:
        intro += ["", "## 当前要求", ""]
        for key, v in items.items():
            if v["status"] != "replaced":
                intro.append(f"- {key} · {OUTCOME[v['status']]} · {clean(v['owner'])} · {clean(v['expected'])}")
        if any(v["status"] == "replaced" for v in items.values()):
            intro += ["", "已替换的原要求见目标页，变更理由及决定见执行页。"]
        intro += ["", "[目标和要求](Goal.md) · [实际执行和证据](Execution.md) · [阶段小结与收尾](Closeout.md)",
                  "", "已按证据收尾。" if final else "进行中。下一步 " + clean(handover(record, state))]
        files = {name: ["[返回任务首页](README.md)", ""] + body for name, body in
                 (("Goal.md", goal), ("Execution.md", execution), ("Closeout.md", end))}
    else:
        intro += [""] + goal + [""] + execution + [""] + end
        files = {}
    files["README.md"] = intro
    return {name: ("\n".join(lines) + "\n").encode() for name, lines in files.items()}


def render(dest, record, state, final=None, *, check=False):
    result = pages(record, state, final)
    for name in PAGES:
        path = safe(dest, name)
        if name not in result:
            require(not path.exists(), "unexpected_projection: " + name)
        elif check:
            require(path.is_file() and path.read_bytes() == result[name], "task_page_drift: " + name)
        else:
            write(path, result[name])
