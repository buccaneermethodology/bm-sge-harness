"""从开工原件与追加记录重建任务。收尾、展示和检查共用同一回放。"""
import json
import re
import html
from pathlib import Path
from urllib.parse import quote

from . import scope as trace_scope, fact_review
from . import skills as skill_catalog
from . import github_delivery, action_proof, amendment, orchestration, board, inventory, routing, changes, cleanup_classification
from .common import digest, encoded, load, require, safe, unique, write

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


def handoff_input(args):
    """选择专项与登记使用同一份校验过摘要的内容。基线、范围和风险仍在 initial 核对。"""
    if not (args.from_handoff or args.handoff_sha256):
        return None
    require(args.from_handoff and args.handoff_sha256, "handoff_digest_required")
    incoming = load(args.from_handoff)
    packet = incoming.get("packet", incoming)
    require(digest(encoded(packet)) == args.handoff_sha256, "handoff_digest_mismatch")
    require(isinstance(packet.get("pending"), dict) and all(
        isinstance(item, dict) and filled(item.get("expected")) for item in packet["pending"].values()
    ), "invalid_inherited_item")
    return packet


def initial(args, route, baseline):
    plan = dict(version=1, case_tracking=True, stage=args.stage, source=args.source, counterexample=args.counterexample,
                level=args.level, criteria=args.accept, predecessor=None,
                authorization=args.authorization, target=args.target)
    if getattr(args,"local_item",None):
        require(not args.from_handoff,"local_items_not_for_handoff")
        plan["local_items"] = args.local_item
        github_delivery.local_items(plan,route["external"])
    require(filled(*args.accept, args.source) and (not args.stage or filled(args.stage)),
            "incomplete_contract")
    require(not args.counterexample or filled(args.counterexample), "invalid_counterexample")
    require(not (route["high"] or route["external"]) or filled(args.counterexample),
            "counterexample_required")
    if args.from_handoff or args.handoff_sha256:
        packet = args.handoff_packet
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
    local = github_delivery.local_items(plan,record["route"]["external"])
    items = {f"R{i}": item(v, plan["source"], record["builder"], plan["level"], plan["counterexample"], external=record["route"]["external"] and f"R{i}" not in local)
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


def result_reference(dest, target):
    address = target.get("target")
    if target["level"] == "remote" and not filled(address):
        # 旧接续任务有时只在此文件保留远端名称，仅读取目标。
        legacy = safe(dest, "authorization.json")
        if legacy.is_file():
            address = load(legacy).get("target")
        require(filled(address), "remote_target_required")
    return dict(source=target.get("authorization"), target=address)


def apply(dest, record, items, event, root=None):
    kind = event["kind"]
    if "auxiliary_use" in event:
        require(kind == "record" and event["auxiliary_use"] is not None, "invalid_auxiliary_event")
        skill_catalog.validate_auxiliary(record["route"].get("auxiliary_skills", {}),event["auxiliary_use"])
    if "result_only" in event:
        require(event["result_only"] is True and kind == "record" and event["outcome"] == "passed"
                and items.get(event["item"], {}).get("external") and action_proof.KEY not in event,
                "unexpected_result_record")
    if github_delivery.KEY in event:
        require(kind=="record" and event["outcome"]=="passed" and action_proof.KEY not in event
                and items.get(event["item"],{}).get("external"),"github_readback_unexpected")
    if action_proof.KEY in event:
        require(kind == "record" and event["outcome"] == "passed"
                and items.get(event["item"], {}).get("external"), "action_proof_unexpected")
    require(filled(event["owner"]), "owner_required")
    if "sha256" in event and "verifier" in record:
        path = safe(dest, event.get("evidence") or event["decision"])
        require(path.is_file() and event.get("executable") is bool(path.stat().st_mode & 0o111),
                "evidence_drift: mode " + path.name)
    selected = []
    if "intake" in record["route"] and kind in ("amend", "observe"):
        if kind == "amend" and "original" in event:
            require(filled(event["original"]) and event["accept"] and not event["replaces"]
                    and not event["defer"] and isinstance(event["signals"], list)
                    and set(event["signals"]) <= orchestration.SPECIALIST_SIGNALS.keys(),
                    "invalid_amendment_origin")
        facts = (orchestration.amendment_facts(event, record) if kind == "amend"
                 else event["payload"].get("facts", {}))
        for trigger, name in orchestration.SPECIALIST_SIGNALS.items():
            if facts.get(trigger):
                selected.append(name)
                prior = items.get(name, {})
                previous_cases = prior.get("unresolved_cases")
                items[name] = item("补核问题、根因、同例及对照" if trigger == "finding" else "冻结模型原答和独立参照",
                                   event.get("source") or event["evidence"], event["owner"], "local",
                                   "选择技能不能证明执行")
                if "origins" in prior:
                    items[name]["origins"] = prior["origins"]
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
    elif kind == "reclassify":
        cleanup_classification.validate_event(record, event)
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
            if "original" in event:
                # 业务项与专项双向关联。保留每段的原责任人，即使后续由他人复验。
                key = f"R{number}"
                items[key].update(original=event["original"], specialists=selected)
                for name in selected:
                    items[name].setdefault("origins", {})[key] = dict(
                        source=event["source"], owner=event["owner"], expected=event["accept"])
            if items[f"R{number}"]["external"]:
                items[f"R{number}"].update(authorization=event["authorization"], target=event["target"])
    elif kind == "record":
        key = event["item"]
        require(key in items and items[key]["status"] not in ("replaced", "deferred"),
                "inactive_requirement: " + key)
        target = items[key]
        if fact_review.KEY in event:
            require(fact_review.binding(dest, event, target) == event[fact_review.KEY], "fact_binding_drift")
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
                if action_proof.KEY in event:
                    action_proof.replay(record, target, event)
                elif event.get("result_only"):
                    require(event.get("authority") == result_reference(dest, target), "result_reference_changed")
                    if github_delivery.KEY in event:
                        github_delivery.verify(record,target,event,safe(dest,name),event[github_delivery.KEY])
                elif github_delivery.KEY in event:
                    require(event.get("authority")==authority(dest,record,items,key),"authority_reference_changed")
                    github_delivery.verify(record,target,event,safe(dest,name),event[github_delivery.KEY])
                else:
                    # 仅回读旧事件，按写入时的旧格式检查引用。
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


def read(dest, record, *, final=False, origins=None):
    skill_catalog.validate_auxiliary(record["route"].get("auxiliary_skills", {}))
    items = scope(record)
    if origins is not None:
        record_origins(origins, items, {}, 0, {"kind": "start"})
    events = []
    previous = digest(encoded(record))
    folder = safe(dest, "events")
    if folder.exists():
        for n, path in enumerate(sorted(folder.iterdir()), 1):
            require(path.name == f"{n:06d}.json", "event_sequence_changed")
            require(path.is_file() and not path.is_symlink(), f"missing_or_link: {path.name}")
            raw = path.read_bytes()
            event = json.loads(raw, object_pairs_hook=unique)
            require(event["previous"] == previous and raw == encoded(event),
                    "event_chain_changed")
            if fact_review.KEY in event:
                require(event["kind"] == "record" and
                        event.get("fact_scope") == fact_review.scope_id(record, events) and
                        fact_review.validate_new(event, dict(events=events)), "fact_history_invalid")
            before = dict(items) if origins is not None else None
            apply(dest, record, items, event)
            if origins is not None:
                record_origins(origins, items, before, n, event)
            previous = digest(encoded(event))
            events.append(event)
    pending = {k: v for k, v in items.items() if v["status"] not in ("passed", "deferred", "replaced")}
    if final:
        require(not pending, "unresolved_requirements: " + ", ".join(pending))
        require(any(v["status"] == "passed" for k, v in items.items() if k not in specialist(record) and k not in routing.SPECIALISTS.values()),
                "no_verified_requirement")
    return trace_scope.attach(dest,record,dict(pending=pending, items=items, events=events, head=previous))


def local_review(record, event):
    """记录审查人声明。证据、候选与角色另核，不认证身份。"""
    payload = event["payload"]
    if payload["kind"] in ("facts","reply"):
        return False
    return (bool(payload["origin"].strip()) and bool(payload["actor"].strip())
            and payload["actor"].strip().casefold() != record["builder"].strip().casefold())


def append(root, dest, record, args, state):
    fields = dict(observe="evidence", note="next", amend="source because replaces defer decision accept counterexample level high external authorization target",
                  record="item entry input observed outcome evidence before counterexample")
    if args.command == "reclassify":
        event = args.cleanup
    elif args.command == "trace":
        event = trace_scope.trace(root,dest,record,state,args)
    else:
        event = {k: getattr(args, k) for k in fields[args.command].split()}
    if event is None:
        return state
    event.update(kind=args.command, owner=getattr(args, "owner", None) or record["builder"], previous=state["head"])
    if args.command == "observe":
        event["sha256"] = evidence(dest, args.evidence)
        payload = load(safe(dest, args.evidence))
        orchestration.observation(payload)
        if payload["kind"] != "facts":
            current = orchestration.candidate(root, record, state, changes.task_delta(root, record))
            require(payload["candidate"] == current, "review_candidate_mismatch")
        event["payload"] = payload
        event["verified"] = local_review(record, event)
    if args.command == "record":
        if getattr(args,"used_skill",None):
            name = args.used_skill
            event["auxiliary_use"] = dict(name=name, stage=args.skill_stage, purpose=args.skill_purpose,
                                          effect=args.skill_effect if args.skill_effect is not None else "未评估",
                                          tree_sha256=args.auxiliary[name]["tree_sha256"])
        event["sha256"] = evidence(dest, args.evidence)
        if getattr(args, "fact", False):
            require(args.item in state["items"] and fact_review.ITEM.fullmatch(record["id"]+"/"+args.item),
                    "fact_item_required")
            event[fact_review.KEY] = fact_review.binding(dest, event, state["items"][args.item])
            event["fact_scope"] = fact_review.scope_id(record, state["events"])
            if not fact_review.validate_new(event, state):
                return state
        event["candidate"] = digest(encoded(changes.task_delta(root, record)))
        if "controls" in record:
            from datetime import datetime, timezone
            event["time"] = datetime.now(timezone.utc).isoformat()
    if args.command == "amend":
        signals = [k for k in orchestration.SPECIALIST_SIGNALS if getattr(args, k, False)]
        if getattr(args, "original", None) is not None or signals:
            require("intake" in record["route"] and filled(args.original) and args.accept
                    and not args.replaces and not args.defer, "original_required_for_split_addition")
            event.update(original=args.original, signals=signals)
        # 旧变更由 apply 原样回放。新变更只能从受信逐版核验入口生效。
        require(not (args.replaces or args.defer), "scope_decision_required: " +
                trace_scope.change_path(record, state))
        if args.level == "remote":
            event["external"] = True
        if args.accept:
            event["finding_version"] = orchestration.FINDING_VERSION
        for text in (args.accept, event.get("original")):
            if not text:
                continue
            change = orchestration.intake(text)
            if change["mode"] == "joint" or routing.high_risk(change["original"]):
                event["high"] = True
        event["external"] = amendment.external(args.accept, event.get("original"), event["external"])
        if "original" in event:
            # 重送匹配原输入。新判据不能把同一条旧外发重新登记成本地项。
            for old in state["events"]:
                if all(old.get(k) == v for k, v in event.items() if k not in ("previous", "external")):
                    require(old["external"] or not event["external"],
                            "external_intent_unclear: 旧项未要求外发，本轮检测到外发。"
                            "暂停放行，请接手人核实原委托和授权，新增要求须注明不同轮次。")
                    return state
    if "sha256" in event and "verifier" in record:
        name = event.get("evidence") or event["decision"]
        event["executable"] = bool(safe(dest, name).stat().st_mode & 0o111)
    if record.get("scope_version")==2:
        if (not current_pages(record, state) and
                ("revision" in event or trace_scope.current_scope(record, state["events"])["revision"])):
            event["display_version"] = 1
        trace_scope.stamp(root,record,event,state["events"])
        if "revision" in event:
            require(not event["verification"]["invalid"],
                    "scope_source_unverified: 核验期间来源变化，请按本项原件重核后再同步")
    readback = getattr(args,"github_readback",False)
    if readback:
        require(args.command=="record" and args.outcome=="passed"
                and state["items"].get(args.item,{}).get("external"),"github_readback_unexpected")
    if args.command == "record" and args.outcome == "passed":
        target = state["items"].get(args.item, {})
        if target.get("external"):
            require(target["status"] not in ("replaced", "deferred"), "inactive_requirement: " + args.item)
            # 记录已发生的事实，不向外执行操作，也不签发权限。
            event["result_only"] = True
            event["authority"] = result_reference(dest, target)
            if readback:
                event[github_delivery.KEY] = github_delivery.verify(
                    record,target,event,safe(dest,event["evidence"]),None,root)
    apply(dest, record, state["items"], event, root)
    if record.get("scope_version")==2:
        pending = {k:v for k,v in state["items"].items() if v["status"] not in ("passed","deferred","replaced")}
        if not pending and event["kind"] != "note" and not any(e.get("next_version") for e in state["events"]):
            # 仅选用新提示格式。审查结果随候选和回执变化，不固化为事件结论。
            event["next_version"] = 1
        updated = dict(items=state["items"], events=state["events"]+[event],
                       head=digest(encoded(event)), pending=pending)
        return trace_scope.attach(dest,record,updated)
    if record.get("origin_kind") == "manual":
        require(event["kind"] != "amend" or not (event["replaces"] or event["defer"]), "manual_scope_change_requires_review")
        events = state["events"] + [event]
        return dict(items=state["items"], events=events, head=digest(encoded(event)),
                    pending={k:v for k,v in state["items"].items() if v["status"] != "passed"})
    # 旧计划没有范围事务，先让调用方完成关联核验，再按原格式落事件。
    if fact_review.KEY in event or fact_review.index(state["events"]):
        return dict(items=state["items"], events=state["events"]+[event], head=digest(encoded(event)),
                    pending={k:v for k,v in state["items"].items()
                             if v["status"] not in ("passed","deferred","replaced")})
    return save_legacy(dest, record, event, len(state["events"]) + 1)


def save_legacy(dest, record, event, number):
    folder = safe(dest, "events")
    folder.mkdir(exist_ok=True)
    path = folder / f"{number:06d}.json"
    with path.open("xb") as out:
        out.write(encoded(event))
    return read(dest, record)


def validate_targets(root, dest, record, state, historical=False):
    # 历史只核收尾时所指提交，允许随后另有合规提交。验收前仍需匹配现场。
    passes = {event["item"]: event for event in state["events"]
              if event["kind"] == "record" and event["outcome"] == "passed"}
    for key, target in state["items"].items():
        if target["status"] != "passed":
            continue
        if github_delivery.KEY in passes.get(key,{}):
            path = safe(dest,target["evidence"])
            if historical:
                changes.git(root,"merge-base","--is-ancestor",load(path)["commit"],"HEAD")
            else:
                github_delivery.verify(record,target,passes[key],path,passes[key][github_delivery.KEY],root)
                github_delivery.live(root,target["target"],load(path)["commit"])
            continue
        level = target["level"]
        if level not in ("index", "commit", "remote"):
            continue
        path = safe(dest, target["evidence"])
        baseline = record["baseline"]["head"]
        if level == "remote":
            event = passes[key]
            reference = (event["authority"] if action_proof.KEY in event or event.get("result_only")
                         else authority(dest, record, state["items"], key))
            inventory.remote(None if historical else root, reference["target"], path)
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


def display(record, state, boundary):
    """只读投影。原登记、事件、继承包和收尾判断均保持各自的语义。"""
    view = trace_scope.current_requirements(record, state, boundary)
    if view is None:
        return None
    doc = record["intent"]
    reports, delays, failures = [], {}, []
    for n, event in enumerate(state["events"], 1):
        if "revision" in event:
            updated = event["revision"]
            change = updated.get("decision") or {}
            if change.get("action") == "defer":
                active = {a["id"] for a in updated["requirements"]}
                delays[change["id"]] = [
                    dict(id=a["id"], parent=a["parent_id"], expected=a["expected"],
                         decision=change["id"], owner=change["owner"], successor=change["successor"],
                         loss=change["loss"], event=n)
                    for a in doc["requirements"] if a["id"] not in active]
            elif change.get("action") in ("restore", "revoke"):
                delays.pop(change["supersedes"], None)
            doc = updated
        if event["kind"] == "record":
            reports.append(dict(event=n, revision=doc["revision"], item=event["item"],
                                owner=event["owner"], outcome=event["outcome"], evidence=event["evidence"]))
        elif event["kind"] == "trace":
            for row in event["data"].get("observations", []):
                if row["result"] in ("fail", "blocked"):
                    failures.append(dict(event=n, revision=doc["revision"], item=row["assertion_id"],
                                         owner=row["actor_id"], outcome=row["result"], evidence=row["evidence_ref"]))
    results = boundary["results"]
    invalid = boundary.get("projection_changed") or boundary["source_status"] != ["verified"]
    view.update(
        reading="按当前分项和阻断逐项核对。原目标、accept、requirements 与交接包保留原登记，"
                "pending 仅列父项和专项。历史报告不证明新版通过。can_finish 只反映范围判定，仍须核对命令结果。",
        historical_pages=not current_pages(record, state),
        recheck_required=bool(invalid), blockers=boundary["blockers"],
        waiting=[k for k, v in results.items() if v["status"] != "passed"],
        details=results, pending_items=state["pending"], can_finish=boundary["can_finish"],
        deferred_items=[v for group in delays.values() for v in group if v["id"] in view["deferred"]],
        parent_reports=reports, failure_history=failures,
        head=boundary["head"], decision_sha=boundary["decision_sha"])
    if view["historical_pages"]:
        view["reading"] += "旧页面仅供追溯，当前要求见本次读回。"
    if invalid:
        view["reading"] += "须重核授权、来源和候选，局部结果不能用于放行。"
    return view


def current_pages(record, state):
    # 仅由新写入的原件选择排版。历史任务原样重放，读取本身不升级页面。
    return state.get("display_version") == 1 or record.get("display_version") == 1 or any(
        e.get("display_version") == 1 for e in state["events"])


def delay_text(row):
    return (f"{row['id']} 延期未交付 · {row['expected']} · 责任人 {row['owner']} · "
            f"恢复条件 {row['successor']} · 影响 {row['loss']}")


def record_origins(origins, items, before, number, event):
    """沿实际重放记录专项产生的时点，不按新版分类器再次猜测旧原话。"""
    if origins is None:
        return
    for key in set(routing.SPECIALISTS.values()) | {"review-heuristics"}:
        if key not in items or items[key] is before.get(key):
            continue
        item = items[key]
        origin = dict(event=number, kind=event["kind"], source=item["source"], owner=item["owner"])
        if event["kind"] == "amend" and "original" in event:
            new = set(item.get("origins", {})) - before.keys()
            if new:
                origin["items"] = sorted(new)
        origins.setdefault(key, []).append(origin)


def handoff_details(record, state, boundary, origins, facts=None):
    sid = record["id"]
    steps = {"pdi": "保留首败，核实原因并复验同例和对照",
             "llm-artifact-evaluator": "核实模型原答和独立参照，记录实际评价结果",
             "review-heuristics": "核对原承诺、反例和对照"}
    entries = []
    for key, item in state["pending"].items():
        if key in steps:
            entries.append(dict(item=key, source=item["source"], owner=item["owner"],
                                status=item["status"], next=steps[key], origins=origins.get(key, [])))
    result = dict(id=sid, resume="python3 .sge/sge.py resume --id " + sid,
                  specialists=entries, blockers=boundary.get("blockers", []),
                  fact_waiting=(facts or {}).get("waiting", []))
    if state["events"] and state["events"][-1]["kind"] == "note":
        result["note_owner"] = state["events"][-1]["owner"]
        result["note_event"] = len(state["events"])
    return result


def no_packet(sid, view, details):
    note = ("没有符合交接条件的普通条目，未生成交接包。请在原项目运行 "
            + details["resume"] + " 核对当前要求。")
    if details["specialists"]:
        note += "以下专项保留在原号，未完成前不能收尾。"
        for item in details["specialists"]:
            label = {"pdi": "问题查因", "llm-artifact-evaluator": "模型产物评价",
                     "review-heuristics": "审查反例"}[item["item"]]
            note += label + "由 " + item["owner"] + " 继续，" + item["next"] + "。"
    if details["fact_waiting"]:
        note += "事实仍须回查并复验，见 " + "、".join(details["fact_waiting"]) + "。"
    if "original_unknown" in details["blockers"]:
        note += "原始委托仍待核实。"
    if "note_owner" in details:
        note += "另查原号接手说明，接手人为 " + details["note_owner"] + "。"
    if view and view["deferred_items"]:
        note += "延期不计入在途待办。"
        note += "。".join(delay_text(row) for row in view["deferred_items"])
        note += "。在办时可用 note 留下接手说明。满足恢复条件后按用户原话核对恢复决定，逐版同步并重新核验。"
    return note


SCOPE_PREFIX = "按分项核对 · "


def criteria(record, pointer_text):
    # 同一行的备注由 verify_pages 按原件逐字复算。读取登记行无需提前执行证据核查。
    if record.get("scope_version") == 2 and pointer_text.startswith(SCOPE_PREFIX):
        return "现行分项、父项和专项逐项核对，详见进度页"
    return board.criteria(record)


def scope_status(record, state):
    view = display(record, state, state["boundary"])
    parts = [f"第 {view['revision']} 版 · {len(view['assertions'])} 项，待验 {len(view['waiting'])} 项，详见进度页"]
    changed = (view["decision"] or {}).get("affected_ids", [])
    parts.extend(k+" · "+v["expected"] for k, v in view["assertions"].items() if k in changed)
    parts.extend(delay_text(row) for row in view["deferred_items"])
    if view["recheck_required"]:
        parts.append("来源或授权待重核，不能放行")
    if record.get("origin_kind") == "manual":
        parts.insert(0, "验收栏保留原人工登记")
    return SCOPE_PREFIX + board.cell(" · ".join(parts))


def current_lines(view):
    clean = board.cell
    labels = dict(missing="缺证待验", dependency="依赖未满足", independent_pending="独验待核",
                  unresolved_failure="失败未解", stale="旧证失效", blocked="受阻", passed="分项满足")
    lines = [f"## 当前要求 · 第 {view['revision']} 版", "",
             f"活动分项 {len(view['assertions'])} 项，待验 {len(view['waiting'])} 项。"
             "父项和专项另核，历史报告不证明新版通过。接手时用 resume 重核来源、授权和候选。", ""]
    if view["recheck_required"]:
        lines += ["**来源或候选须重核，以下局部结果不能用于放行。**", ""]
    if view["blockers"]:
        lines += ["阻断项 " + clean("、".join(view["blockers"])), ""]
    for k, a in view["assertions"].items():
        row = view["details"][k]
        status = "、".join(labels[s] for s in row["reasons"] or [a["status"]])
        if row.get("business") == "missing":
            status += " · 业务未验"
        if row.get("release") == "unknown":
            status += " · 发布授权未核"
        deps = " · 依赖 " + "、".join(a["depends_on"]) if a["depends_on"] else ""
        lines += ["- " + clean(f"{k}（{a['parent']}） · {status} · {row['owner']} · {a['expected']}{deps}"),
                  "  - " + clean(row["entry"]+" · 反例 "+row["negative"])]
    if view["pending_items"]:
        lines += ["", "### 父项与专项仍须处理", ""]
        for key, v in view["pending_items"].items():
            lines.append("- " + clean(f"{key} · {OUTCOME[v['status']]} · {v['owner']} · 原登记 {v['expected']}"))
    if view["deferred_items"]:
        lines += ["", "### 延期未交付", ""]
        for row in view["deferred_items"]:
            lines.append("- " + clean(delay_text(row)) + f" · [决定原件](events/{row['event']:06d}.json)")
    decision = view["decision"]
    if decision:
        lines += ["", clean(f"本版决定 {decision['id']} · {decision['reason']} · 影响 {decision['loss']}")]
    return lines


def history_lines(view):
    lines = ["## 历史报告与失败记录", "", "下列结果只反映记录当时的情况。换版不代表旧失败已通过复验。", ""]
    if not view["parent_reports"] and not view["failure_history"]:
        return []
    for row in sorted(view["parent_reports"] + view["failure_history"], key=lambda r: r["event"]):
        n = row["event"]
        version = f"第 {row['revision']} 版" if row["revision"] else "分项同步前"
        outcome = OUTCOME.get(row["outcome"], "失败")
        lines.append(f"- [第 {n} 条](events/{n:06d}.json) · {version} · "
                     + board.cell(row["item"]+" · "+row["owner"]+" · "+outcome) + " · " + link(row["evidence"]))
    return lines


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
        status += (" · 首次登记 " if current_pages(record, state) else " · ") + record["registration"]["row"][7]
        if not done and any(v["status"] in ("failed","blocked") for v in state["pending"].values()):
            status += " · 有失败或受阻，查执行页"
    if "boundary" in state:
        b=state["boundary"]
        status = board.cell(trace_scope.summary(b))+" · "+status+" <!-- "+b["scope_root"]+" "+b["decision_sha"]+" -->"
    if current_pages(record, state):
        status = scope_status(record, state) + " · " + status
    return status + fact_review.index(state["events"]) + " <!-- " + state["head"] + " -->"


def next_cell(record,state,done):
    if not done:
        return board.cell(handover(record,state))
    if current_pages(record, state) and state["boundary"]["deferred_ids"]:
        return "延期未交付，按备注中的责任人和恢复条件跟进"
    if "boundary" in state:
        return board.cell(state["boundary"]["owner"]+" · 按需跟进")
    return "按需跟进"


def handover(record, state, *, live=False, assessment=None):
    prefix = ("对外动作先核对授权。" if any(v["external"] for v in state["pending"].values()) else "")
    if current_pages(record, state):
        b = state["boundary"]
        prefix += "第 " + str(trace_scope.current_scope(record, state["events"])["revision"]) + " 版，先核进度页。"
        if b["source_status"] != ["verified"]:
            prefix += "重核来源和授权。"
    if state["events"] and state["events"][-1]["kind"] == "note":
        last = state["events"][-1]
        return prefix + last["owner"] + " · " + last["next"]
    if state["pending"]:
        if record["plan"].get("case_tracking"):
            if not state["events"] and record.get("origin_kind") != "manual":
                return prefix + html.unescape(record["registration"]["row"][6])
            key, item = next(iter(state["pending"].items()))
            cases = item.get("unresolved_cases")
            if current_pages(record, state) and not cases:
                return prefix + item["owner"] + " 核对 " + key + " 与当前分项，原登记见目标页"
            return prefix + item["owner"] + (" 复验 "+key+" "+cases[0]["input"] if cases
                                             else " 核对 "+key+" "+item["expected"])
        return prefix + "核对 " + "、".join(state["pending"])
    if state.get("boundary",{}).get("blockers"):
        b=state["boundary"]
        return prefix+b["owner"]+" · "+b["next"]
    if not live and fact_review.index(state["events"]):
        return prefix + "按原号 resume 核对事实更正、依赖和审查状态。"
    if live or any(e.get("next_version") == 1 for e in state["events"]):
        # 写入的页面与总览不假定审查仍有效。恢复和追加回复可使用当次完整判断。
        review = (assessment or {}).get("review", {})
        if review.get("status") == "pending":
            kind = {"independent": "独立审查", "joint": "联合审查"}.get(review.get("mode"), "审查")
            return prefix + kind + "待办，先送审或处理阻断意见，复核通过后再判断收尾。"
        if review.get("status") != "clear":
            prefix += "先用 resume 核对审查状态，有审查待办先送审。"
        elif assessment.get("policy") == "冲突待定" or assessment.get("required_checks_pending"):
            return prefix + "先核对审查规则和未完成的必需检查。"
        if state.get("boundary", {}).get("deferred_ids"):
            return prefix + "核对延期决定及允许局部收尾的依据，延期内容仍未交付。"
        if review.get("status") != "clear":
            return prefix + "再核对证据和收尾条件。"
    return (prefix if current_pages(record, state) else "") + "核对证据后执行 finish"


def live_next(record, state, boundary, saved, assessment=None):
    """仅替换自动收尾提示。保留人工交接、真实阻断及已完成任务的原指引。"""
    if (state["pending"] or state.get("boundary", {}).get("blockers")
            or (state["events"] and state["events"][-1]["kind"] == "note")):
        return saved
    if boundary.get("projection_changed"):
        return boundary["next"]
    return handover(record, state, live=True, assessment=assessment)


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
    md = lambda value: clean(str(value)).replace("|", "\\|").replace("\n", " ")
    plan = record["plan"]
    events, items = state["events"], state["items"]
    view = display(record, state, state["boundary"]) if current_pages(record, state) else None
    expanded = (view is not None or record["route"].get("auxiliary_skills") or record["route"]["high"] or record["route"]["external"] or plan["stage"] or "legacy_start" in record or len(items) > 1 or plan["predecessor"]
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
        if "original" in v:
            goal += ["", "本轮原话 " + clean(v["original"]), "",
                     "关联专项 " + ("、".join(v["specialists"]) or "未增选")]
        if v.get("origins"):
            goal += ["", "对应业务项 " + "、".join(v["origins"])]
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
        elif e["kind"] == "reclassify":
            text = ("分类更正 " + clean(e["original_classification"]) + " → 可恢复的本地清理"
                    + " · 决定 " + clean(e["decision"]) + " · 复核 " + clean(e["reviewer"])
                    + " · " + clean(e["reason"]) + " · 核对文件 " + str(e["files"]))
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
        if view:
            goal[0] = "## 原登记与父项记录 · 历史留查"
            goal += ["", "## 当前来源与分项对应"]
        for seg in doc.get("segments",[]):
            goal += ["", clean(seg["id"]+" · "+seg["source_id"]+" · "+seg["locator"]+" · "+
                               seg["disposition"]+" · "+seg["reason"]+" · "+"、".join(seg["assertion_ids"]))]
        if not view:
            for a in doc.get("requirements", []):
                goal += ["",clean(a["id"]+" · "+a["scenario"]+" · "+a["expected"]+" · 反例 "+a["negative"])]
        for key,v in b["evidence_index"].items():
            if isinstance(v,list):
                execution += ["",clean(key+" · "+v[0]+" · "+v[3])+" · "+link(v[1])+" · "+clean(v[2])]
    if not events:
        execution += ["", "尚无执行证据。"]
    # 旧发行版与在途任务按原版重建，仍逐字节校验，不能因升级改写历史。
    enhanced = final and final.get("closeout_version") == 2
    if not enhanced:
        end = ["## 收尾与结论边界" if final else "## 阶段小结 · 尚未关单", ""]
        if "boundary" in state:
            end += [clean(trace_scope.summary(b)), "", "判断 "+b["decision_sha"],""]
            if view:
                end += current_lines(view) + [""] + history_lines(view)
            else:
                for key,v in b["results"].items():
                    end.append("- "+clean(key+" · "+v.get("status",v.get("task"))))
        if not view:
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
    else:
        # 复用执行页的已转义事件行，避免另造一条执行历史。
        timeline = [line for line in execution if line.startswith("- [第 ")] if expanded else []
        counts = {status: sum(item["status"] == status for item in items.values())
                  for status in OUTCOME}
        failures_seen = sum(event.get("outcome") == "failed" for event in events)
        actions_seen = sum(event["kind"] == "record" for event in events)
        end = ["## 收尾结论" if final else "## 阶段小结 · 尚未关单", "",
               "| 项目 | 当前记录 |", "|---|---|"]
        end += [f"| 任务 | {md(record['id'])} · {md(record['goal'])} |",
                f"| 状态 | {'已按记录关单' if final else '仍在进行中'} |",
                f"| 知识库处理 | {md(final['kb']) if final else '尚未形成收尾记录'} |",
                f"| 收尾回执 may_publish | `{final.get('may_publish', '未记录') if final else '未记录'}`（回执字段，不代表发布授权） |",
                f"| 收尾回执 independent_review | `{final.get('independent_review', '未记录') if final else '未记录'}`（回执字段；实际复核须看具体复核证据） |",
                f"| 要求分布 | 共 {len(items)} 项 · " +
                " · ".join(f"{OUTCOME[key]} {count}" for key, count in counts.items() if count) + " |",
                f"| 过程 | {len(events)} 条事件，其中 {actions_seen} 次结果登记，含 {failures_seen} 次失败。登记次数不等于独立缺陷数 |",
                "", "## 执行脉络与实际观察", "",
                *(timeline or (["本页上方的逐次记录已列出执行过程。"] if events else ["尚无可展示的执行事件。"])),
                "", "观察与结论按事件原文展示。未包含附件全文或未登记的会话，报告通过不等于实际执行已独立核实。",
                "", "## 原要求逐项结果", "", "| 编号 | 要求 | 状态 | 责任人 | 证据 |", "|---|---|---|---|---|"]
        for key, value in items.items():
            evidence_link = link(value["evidence"]) if value.get("evidence") else "未登记"
            end.append(f"| {md(key)} | {md(value['expected'])} | {md(OUTCOME[value['status']])} | "
                       f"{md(value['owner'])} | {evidence_link} |")
        enhanced = final and final.get("closeout_version") == 2
        if enhanced:
            from . import closeout
            end = closeout.opening(record, state, final) + [
                line for line in end[:end.index("## 执行脉络与实际观察")]
                if line.startswith(("| 项目", "|---", "| 要求分布", "| 过程"))]
            if expanded:
                end += ["", "### 影响判断的事件", ""] + closeout.turns(events, timeline, final)
            end += ["", "## 原要求逐项结果", ""] + closeout.coverage(record, state, link, OUTCOME, LABEL)
        if "boundary" in state:
            end += ["", "## 原始范围核对", "", clean(trace_scope.summary(b)), "", "判断 `"+b["decision_sha"]+"`",""]
            if view:
                end += current_lines(view) + [""] + history_lines(view)
            else:
                for key,v in b["results"].items():
                    end.append("- "+clean(key+" · "+v.get("status",v.get("task"))))
        if not view and not enhanced:
            for key, v in items.items():
                end += [f"- {key} · {OUTCOME[v['status']]} · {clean(v['owner'])}"
                        + (" · " + link(v["evidence"]) if "evidence" in v else "")]
        if enhanced:
            end += closeout.reviews(record, state, final, link)
            questions = {
                routing.CORE: ("按什么类型处理", "不能证明分类所据事实完整"),
                routing.BOARD: ("登记表能否读取", "不能证明任务内容已验收"),
                routing.CONTRACT: ("交付约定如何核对", "不能推断约定外的场景"),
                routing.KB: ("知识阅读页是否同步", "不能证明运行行为符合知识约定"),
            }
            for name, action in sorted(actions(record, state, final).items()):
                question, limit = questions.get(name, ("专项执行到哪一步", "具体范围以逐项原件为准"))
                end += ["", f"- {question}？{clean(name)} · {clean(action['entry'])} · {clean(action['result'])}。{limit}。"]
        assessment = final.get("assessment", {}) if final else {}
        if final and not assessment:
            end += ["", "未保存专项判断原件，是否触发未知。"]
        for entry in state["events"]:
            if github_delivery.KEY in entry:
                end += ["", f'{entry["item"]} 在 {entry[github_delivery.KEY]["checked_at"]} 核对 Git 与 GitHub 的分支结果。仅确认当时的提交，不证明推送方式，也不授予后续权限。']
        if assessment:
            end += ["", "## 专项触发和未触发依据", "",
                    "以下内容来自收尾时保存的事实分类和专项检查记录。规则条件说明这份记录为何将专项列为要求或不要求；事实字段具体为何取该值，若原件未说明，仍标作未知。", "",
                    "### 记录中的事实分类", "", "| 分类 | 本次记录 |", "|---|---|"]
            # 完成件按键排序保存，首次渲染须与再次读取的顺序一致。
            fields = assessment.get("facts", {}).items()
            for key, value in fields if state.get("legacy_fact_order") else sorted(fields):
                fact_value = ("true · 已记录" if value else "false · 已记录") if type(value) is bool else "未记录为布尔值"
                end.append(f"| `{md(key)}` | {fact_value} |")
            review_mode = assessment.get("review", {}).get("mode", "未记录")
            require_acceptance = assessment.get("facts", {}).get("require_acceptance")
            mode_known = isinstance(review_mode, str) and review_mode in {"ordinary", "independent", "decision", "joint"}
            end += ["", "### 专项要求判定条件", "",
                    "| 专项 | 当前代码触发条件 | 本次已保存的值 | 本次解释 |", "|---|---|---|---|"]
            predicates = (
                ("semantic", "mode != ordinary", f"mode = `{md(review_mode)}`",
                 ("满足触发条件" if review_mode != "ordinary" else "mode 为 ordinary，因此不要求 semantic")
                 if mode_known else "mode 未记录，是否满足触发条件未知"),
                ("admission", "mode == joint", f"mode = `{md(review_mode)}`",
                 ("满足触发条件" if review_mode == "joint" else "mode 不是 joint，因此不要求 admission")
                 if mode_known else "mode 未记录，是否满足触发条件未知"),
                ("acceptance", "mode == joint 或 require_acceptance == true",
                 f"mode = `{md(review_mode)}`；require_acceptance = `{require_acceptance}`",
                 ("满足至少一个触发条件" if review_mode == "joint" or require_acceptance is True
                  else "mode 不是 joint 且 require_acceptance 为 false，因此不要求 acceptance")
                 if mode_known and type(require_acceptance) is bool else "mode 或 require_acceptance 未记录，触发判定未知"),
            )
            labels = {"semantic": "语义定稿", "admission": "实施准入", "acceptance": "独立验收"}
            for phase, condition, observed, explanation in predicates:
                if (review_mode not in ("ordinary", "joint", "independent", "decision")
                        or (phase == "acceptance" and review_mode != "joint" and type(require_acceptance) is not bool)):
                    explanation = "判断资料不足，是否触发未知"
                if mode_known:
                    explanation = explanation.replace("mode 为 ordinary，因此不要求 semantic", "普通任务，规则未要求额外语义定稿审查")
                    explanation = explanation.replace("mode 不是 joint，因此不要求 admission", "未进入联合审查，因此无需专项实施准入")
                    explanation = explanation.replace("mode 不是 joint 且 require_acceptance 为 false，因此不要求 acceptance", "未进入联合审查，也未单独要求验收，因此无需专项验收")
                phase = labels[phase] + " " + phase
                end.append(f"| `{phase}` | `{condition}` | {observed} | {explanation} |")
            end += ["", "事实分类来源限制：completion 原件记录了上述 true/false 值，但没有逐项保存形成这些值的原始观察或理由；因此具体事实为何为 false 属于未知。"]
            triggers = assessment.get("triggers", [])
            end += ["", "### 已记录的触发来源", ""]
            if triggers:
                end += ["| 来源事件 | 增加的触发项 | 来源说明 |", "|---|---|---|"]
                for trigger in triggers:
                    detail = [str(x) for x in trigger.get("added", [])]
                    detail += [str(trigger[k]) for k in ("change", "next") if trigger.get(k)]
                    end.append(f"| {md(trigger.get('event', '未记录'))} | "
                               f"{md('、'.join(detail) or '未列出新增项')} | "
                               f"{md(trigger.get('source') or trigger.get('paths') or '未记录')} |")
            else:
                end.append("记录中没有触发来源条目；不能据此推断会话中未发生其他过程。")
            end += ["", "### 专项检查结果", "", "| 专项 | 是否要求 | 记录状态 | 记录理由 | 证据 | 问题 / 阻断 | 后续 |",
                    "|---|---:|---|---|---|---|---|"]
            for check in assessment.get("checks", []):
                evidence_values = check.get("evidence", [])
                issues = check.get("issues", [])
                blocks = check.get("blocks", [])
                end.append("| " + " | ".join((md(check.get("id", "未命名")),
                    ("是" if check.get("required") else "否") if type(check.get("required")) is bool else "未知", "`" + clean(check.get("status", "未记录")) + "`",
                    md(check.get("reason", "未提供理由")), "、".join(link(item) for item in evidence_values) or "无",
                    "问题：" + ("、".join(md(item) for item in issues) or "无") + "；阻断：" +
                    ("、".join(md(item) for item in blocks) or "无"), md(check.get("next", "未记录")))) + " |")
        if final:
            end += ["", f"按证据收尾 · [收尾原件](completion.json) · 知识库记录 `{clean(final['kb'])}`。",
                    "", "收尾记录只覆盖上面逐项列出的结果。它不替代独立验收、业务批准或发布授权。"]
            if any(v["status"] == "deferred" for v in items.values()):
                end += ["", "延期内容仍未实现，详见执行页的决定。"]
        else:
            end += ["", "当前仍在进行中。下一步 " + clean(handover(record, state)).rstrip("。") + "。"]
        end += ["", "本页不授予对外操作权限。临时索引、本地提交、远端回读分别核对。"]
        if "intake" in record["route"]:
            end += ["", "审查状态以当前候选为准，恢复时用 resume 重核工作树和范围。"]
        if enhanced:
            if final.get("history_notes"):
                end += ["", "## 历史边界", "", "旧任务保留原结论，本次关单不证明旧成果仍适用。"]
                for sid, reason in final["history_notes"].items():
                    end.append("- " + md(sid) + " · " + md(reason))
            end += closeout.handover(state, final)
    selected = record["route"].get("auxiliary_skills", {})
    if selected:
        end += ["", "## 外部辅助技能", "", "来源为用户指定的全局技能。使用与效果由执行者报告，文件摘要仅用于核对身份和证据。"]
        for name, meta in selected.items():
            end += ["", f"### {name} · {meta['version']}", "", f"目录摘要 `{meta['tree_sha256']}`"]
            uses = [e for e in events if e.get("auxiliary_use", {}).get("name") == name]
            if not uses:
                end += ["", "已选择，尚无使用记录。"]
            for e in uses:
                u = e["auxiliary_use"]
                end += ["", f"- {md(e['item'])} · {md(u['stage'])} · {md(u['purpose'])}",
                        f"  - 报告效果：{md(u['effect'])}。本次验收记录：{OUTCOME[e['outcome']]}。",
                        f"  - 证据：{md(e['evidence'])}，摘要 `{e['sha256']}`"]
    if final and (record.get("assessment_binding") == 1 or final.get("assessment_binding") == 1):
        end += ["", "收尾原件 SHA-256：" + digest(encoded(final))]
    if expanded:
        if view:
            intro[0] = f"# {record['id']} · 原目标 {clean(record['goal'])}"
            current = current_lines(view)
            history = history_lines(view)
            intro += [""] + current + [""] + history
            goal = current + [""] + goal
            execution = current + [""] + history + [""] + execution
        else:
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
        if enhanced:
            intro += [""] + end + ["", "<details><summary>查看原登记与逐次记录</summary>", ""] + goal + [""] + execution + ["", "</details>"]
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
