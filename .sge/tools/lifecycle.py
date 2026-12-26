"""Task registration, evidence-based completion and reverse lookup from actual changes."""

import fnmatch
import json
import re
from pathlib import Path
from . import manual_continuation as manual, history, scope, scope_transaction
from . import controls, orchestration, board, changes, reviews, routing, review_cards, journal
from .common import digest, encoded, load, require, safe, script, write


def rule_hash(source):
    return digest(
        encoded(
            {
                n: digest((source / ".sge" / n).read_bytes())
                for n in ["skills.lock.json", "routing.json", "project.json"]
            }
        )
    )


def subject(path, patterns):
    return any(
        fnmatch.fnmatchcase("/" + path, "/" + p) or fnmatch.fnmatchcase("/" + path, p)
        for p in patterns
    )


def product(path, config):
    if changes.protected(path) or path.startswith(("Dashboard/", "kb/")):
        return False
    item = Path(path)
    if any(part.casefold() in {"tests", "test", "reports", "logs"} for part in item.parts):
        return False
    if re.search(r"(^test[_.]|[_.]test$|Test$|Tests$|[_.]spec$)", item.stem):
        return False
    return subject(path, config["product_paths"])


_MISSING_BODY = re.compile(
    r"(?:正文|阅读页|页面|body)[^，,。；;\n]{0,12}(?:不存在|缺失|未生成|未找到|无法打开|打不开|为空|不可读|存在\s*[=:：]\s*(?:false|否|0)(?![a-z0-9]))"
    r"|(?:缺少|找不到|没有生成|未生成)(?:知识|说明)?(?:正文|阅读页)", re.I)
_HISTORY = re.compile(r"此前|之前|先前|起初|最初|原先|曾经|上次|修复前|首轮|首次|先前|历史记录|原来")
_REPAIRED = re.compile(r"(?:现在|当前|现已|目前|已|本次|修复后|复验|复查).{0,12}(?:补齐|补全|恢复|修复|重建|生成|可读|已存在|存在\s*[=:：]\s*(?:true|是|1))", re.I)


def body_contradiction(text):
    """每份观察独立核验。只消解明确指向过去且随后有恢复记录的缺失。"""
    historical = False
    for clause in re.split(r"[，,。；;\r\n]|(?=现已|现在|目前|当前|修复后|本次)", text):
        problem = _MISSING_BODY.search(clause)
        if problem:
            if not _HISTORY.search(clause[:problem.start()+2]):
                return True
            historical = True
        elif historical and _REPAIRED.search(clause):
            historical = False
    return historical


def delivery_checks(project, dest, rec, state, delta):
    """核对实际提交的文本、当前有效的结果与知识源指向的阅读产物。"""
    signals, issues, pages = set(), set(), set()
    active = {k:v for k,v in state["items"].items() if v["status"] not in ("deferred","replaced")}
    intent = [orchestration.intake(t)["original"] for t in
              [rec["goal"], *(v["expected"] for v in active.values())]]
    knowledge = ("knowledge" in rec["route"]["work"] or any(
        orchestration.intake(t)["facts"]["knowledge"] for t in intent))
    claims = []
    for t in intent:
        for clause in orchestration.clauses_of(t):
            if not re.search(r"不(?:需要?|要|新增|生成|修改|更新)|无需|仅引用|反例|删除|移除", clause):
                claims.append(clause)
    if orchestration.reusable("，".join(intent)):
        signals.add("requirements")
    for path, identity in delta.items():
        if not identity or identity.startswith("link:"):
            continue
        if path.endswith((".md",".txt")) and not path.startswith(("Dashboard/",".sge/")):
            item = safe(project,path)
            if item.is_file() and changes.identity(project,path) == identity:
                try:
                    text = item.read_text(encoding="utf-8-sig")
                except UnicodeError:
                    continue
                if orchestration.reusable(text):
                    signals.add(path)
        if path.startswith("kb/data/") and path.endswith(".json"):
            item = safe(project,path)
            if not item.is_file() or changes.identity(project,path) != identity:
                continue
            obj = load(item)
            if isinstance(obj,dict):
                for key in ("body","page","body_path","reading_page"):
                    value = obj.get(key)
                    if isinstance(value,str) and value.startswith("kb/"):
                        pages.add(value)
                        knowledge = True
    latest = {e["item"]:e for e in state["events"] if e["kind"] == "record"}
    for key, event in latest.items():
        if key not in active or event["outcome"] != "passed":
            continue
        evidence = safe(dest,event["evidence"])
        statements = [event["observed"]]
        if evidence.is_file() and evidence.suffix.lower() in (".txt",".md",".log",".json"):
            try:
                statements.append(evidence.read_text(encoding="utf-8-sig"))
            except UnicodeError:
                if knowledge:
                    issues.add("unreadable_evidence")
        if any(orchestration.reusable(t) for t in statements):
            signals.add(event["evidence"])
        if knowledge and any(body_contradiction(t) for t in statements):
            issues.add("contradictory_evidence:" + key)
    if knowledge:
        for clause in claims:
            pages.update(re.findall(r"kb/docs/[^\s，。；、\x60)]+?\.(?:md|html?|txt)\b",clause))
        if not pages and any(re.search(r"(?:新增|更新|交付|生成|补齐|编写).{0,16}(?:正文|阅读页)|(?:正文|阅读页).{0,8}可读", t)
                             for t in claims) and "reader" not in rec.get("controls",{}).get("modules",[]):
            pages.update(p for p in delta if p.startswith("kb/docs/") and delta[p])
            if not pages:
                issues.add("missing_reader_mapping")
        for name in pages:
            try:
                p = safe(project,name)
                require(name.startswith("kb/docs/") and p.is_file(), "missing")
                body = p.read_text(encoding="utf-8-sig")
                if p.suffix.lower() in (".htm",".html"):
                    body = re.sub(r"<(head|script|style|h[1-6])\b[^>]*>.*?</\1>|<[^>]*>", "", body,
                                  flags=re.I|re.S)
                lines = [line.strip() for line in body.splitlines() if not line.lstrip().startswith("#")]
                require(any(re.search(r"\w", line) and line.lower() not in ("待补","待填写","todo","tbd","占位")
                            for line in lines), "empty")
            except (ValueError,OSError):
                issues.add("missing_or_unreadable:" + name)
    return sorted(signals), sorted(issues)


def knowledge_impact(project, config, kinds, changeset):
    files = {p for p in changeset if p.startswith("kb/data/")}
    required = {
        p for p in changeset if p not in files and subject(p, config["knowledge_required_paths"])
    }
    if required or kinds & {"knowledge", "policy"}:
        covered = set()
        valid = False
        for path in files:
            if not changeset[path] or not path.endswith(".json"):
                continue
            data = load(safe(project, path))
            if not isinstance(data, dict) or not data:
                continue
            impact = data.get("impact")
            sources = data.get("sources")
            if (
                isinstance(impact, str)
                and impact.strip()
                and isinstance(sources, list)
                and sources
                and all(isinstance(p, str) and p.strip() for p in sources)
            ):
                covered.update(sources)
                valid = True
            elif path in {
                "kb/data/strategy/strategy_human_ai_development.json",
                "kb/data/strategy/strategy_capability_delivery.json",
            } and data.get("sections"):
                # The strategy sources have a separate render check.
                valid = True
        require(
            valid and required <= covered,
            "knowledge_change_required: impact and sources for " + ", ".join(sorted(required)),
        )
    if files and not required and not kinds & {"knowledge", "policy"}:
        # A deletion alone can be a real removal, never proof of a mandatory update.
        for path in files:
            if changeset[path]:
                item = safe(project, path)
                require(item.read_bytes().strip(), "empty_knowledge_source")
    return bool(files)


def limits(project, config, record, changeset, kb=None, state=None):
    kinds = set(record["route"]["work"])
    if "import_tree" in kinds:
        require(changeset, "missing_import_change")
    if kinds & {"implementation", "repair"}:
        require(any(product(p, config) for p in changeset), "missing_product_change")
    if any(changes.protected(p) or subject(p, config["high_risk_paths"]) for p in changeset):
        require(record["route"]["high"] or (state and any(
            e["kind"] == "amend" and (e["high"] or e["level"] in ("index", "commit", "remote"))
            for e in state["events"])), "protected_paths: amend --high and document the boundary")
    if record["scope"]:
        for path in changeset:
            require(subject(path, record["scope"]), f"outside_scope: {path}")
    updated = knowledge_impact(project, config, kinds, changeset)
    if kb is not None:
        require(kb == ("updated" if updated else "unchanged"), "kb_impact_mismatch")
    return "updated" if updated else "unchanged"


def start(project, skills, source, args, route):
    require(route["register"], "use_route_only_for_consultation_or_copy")
    lines, rows, tracks = board.read(project, skills, source)
    sid = args.id
    if sid:
        require(sid in rows and rows[sid][1][3] == "todo", "unknown_or_inactive_task")
        row = rows[sid][1]
        info = board.manual(board.batch(project,sid), row)
        args.track = args.track or row[1]
        require(args.track == row[1] and row[2] == board.cell(args.goal)[:100]
                and (info.get("goal", args.goal) == args.goal)
                and (info.get("criteria") == args.accept if info.get("criteria") else
                     row[5] == board.cell(" ".join(args.accept))[:150]), "registration_binding_mismatch")
        args.deliverable = args.deliverable or row[4].split("]")[0][1:]
    else:
        require(args.track or len(tracks)==1,"select_track")
        args.track = args.track or next(iter(tracks))
        args.deliverable = args.deliverable or "记录"
        args.boundary = args.boundary or "、".join(args.scope) or args.goal
        args.depends = args.depends or "未声明，开工核实"
        args.first = args.first or args.builder+" 核对首项 "+args.accept[0]
        sid = "S-%03d" % (max((int(i[2:]) for i in rows), default=0) + 1)
    require(args.track in tracks and tracks[args.track][3] in {"doing","todo"}, "missing_track")
    require(args.goal.strip() and re.fullmatch(r"[\w.@+-]+", args.builder), "incomplete_contract")
    board.label(args.deliverable,sid)
    stages = board.plans(project,rows)
    if args.stage and args.stage.startswith("SP-"):
        require(re.fullmatch(r"SP-[0-9]{3,}", args.stage), "invalid_stage")
        require(args.stage in stages and sid in stages[args.stage]["members"], "not_stage_member")
    rec = dict(id=sid, track=args.track, goal=args.goal, accept="\n".join(args.accept),
               builder=args.builder, contract=args.contract, scope=args.scope, protocol="proportional",
               rules=rule_hash(source), route=route, baseline=changes.baseline(project), policy=history.policy(project),
               verifier=history.verifier(source))
    validate_contract(project, skills, rec)
    if "intake" in route:
        route["agreement"] = dict(behavior=args.goal, entry=args.contract, expected=args.accept,
                                  failure=args.counterexample, allowed=args.scope, checks=args.level,
                                  source=args.source, compatibility=None, rollback=None, non_goals=None)
        if args.contract:
            package = safe(project, args.contract)
            module = load(safe(package, "module-contract.json"))
            route["agreement"].update(
                contract={k:module.get(k) for k in ("purpose","inputs","outputs","state_changes","errors",
                                                    "validation_surface","constraints","non_goals","downstream_consumers")},
                binding={p.name:digest(p.read_bytes()) for p in package.iterdir()
                         if p.is_file() and not p.is_symlink()})
    rec["plan"] = journal.initial(args, route, rec["baseline"])
    if rec["plan"]["predecessor"]:
        require(not changes.paths(project, rec["baseline"]["head"]), "clean_handoff_base_required")
    if args.controls:
        rec["controls"] = controls.freeze(project,rec)
    items = journal.scope(rec)
    # 分别核对登记来源和范围，不让一句展示文字或否定语作用到其他字段。
    original = ([info.get("source"), *info["row"][7].removeprefix("范围 ").split(" · 依赖 ",1)]
                if args.id else [args.boundary])
    scope.initialize(project, rec, items, *original)
    scope.stamp(project,rec)
    if not args.id:
        info = board.reserve(project,skills,source,lines,rows,tracks,args)
        lines, rows, _ = board.read(project,skills,source)
    rec["registration"] = dict(info,started=board.now())
    rec["deliverable"] = board.label(args.deliverable,sid,"Progress")
    if args.stage in stages:
        rec["stage_entry"] = stages[args.stage]["entry"]
        rec["stage_hash"] = digest(safe(project,rec["stage_entry"]).with_name("plan.json").read_bytes())
    initial = journal.read(board.batch(project,sid),rec)
    scope_transaction.publish(project,lines,rows,rec,initial,{"start.json":encoded(rec)})
    _, rows, _ = board.read(project, skills, source)
    require(rows[sid][1][3] == "doing", "registration_readback_failed")
    initial = journal.read(board.batch(project,sid), rec)
    current = orchestration.candidate(project, rec, initial, {})
    assessment = orchestration.snapshot(rec, initial, current, "start",
                                         adapters=controls.adapters(project,rec,current))
    assessment["boundary"]=initial["boundary"]
    return dict(id=sid, route=route, boundary=initial["boundary"], assessment=assessment, entries=routing.entries(route, skills), requirements=items,
                batch=str(board.batch(project, sid).relative_to(project)),
                existing_changes=sorted(rec["baseline"]["existing"]),
                status="implementation" if assessment.get("can_implement") else "draft",
                next=initial["boundary"].get("next_action","按编号 record，满足要求后 finish。对外操作先核对真实授权。"), may_publish=False)


def validate_contract(project, skills, rec):
    if rec.get("contract"):
        script(project, skills[routing.CONTRACT] / "scripts/validate_contract_package.py",
               safe(project, rec["contract"]))
        binding = rec["route"].get("agreement",{}).get("binding")
        if binding:
            directory = safe(project, rec["contract"])
            require(binding == {p.name:digest(p.read_bytes()) for p in directory.iterdir()
                                if p.is_file() and not p.is_symlink()}, "contract_drift")


def record_for(project, sid, row):
    dest = board.batch(project, sid)
    if (dest/"manual").exists() or "/manual/" in row[4]:
        require(not (dest/"start.json").exists(), "conflicting_origins")
        return manual.read(project, sid, row)
    if not safe(dest, "start.json").exists():
        info = board.manual(dest,row)
        return dest, dict(id=sid,manual=True,registration=info,goal=info.get("goal",row[2]),accept=row[5])
    require(row[3] in {"doing","done"}, "execution_in_plan: "+sid)
    rec = load(safe(dest, "start.json"))
    if rec.get("stage_entry"):
        path = safe(project,rec["stage_entry"])
        require(path.name == "README.md" and path.is_file() and digest(safe(path.parent,"plan.json").read_bytes())
                == rec["stage_hash"], "stage_drift: "+sid)
    if "registration" in rec:
        plan = rec["registration"]
        if plan.get("scope_version")==2 or rec.get("policy")==history.policy(project):
            require(rec.get("scope_version")==2,"scope_version_required")
        require(row[4] == rec.get("deliverable",row[4]) and row[4].endswith("/Progress.md)") and plan["started"] and plan["row"][:4] == row[:3]+["todo"]
                and board.validate_plan(dest,plan["row"]) == {"registered":None, **{k:v for k,v in plan.items() if k not in ("started","method")}}
                and (dest/"registration.json").exists() == bool(plan.get("registered")), "registration_drift: "+sid)
    else:
        require(row[4] in {board.anchor(sid),board.anchor(sid,True)}, "registry_binding_mismatch")
    if row[4] == board.anchor(sid, True):
        original = rec
        fingerprint = digest((dest / "start.json").read_bytes())
        dest = safe(dest, "continuation")
        rec = load(safe(dest, "start.json"))
        require("plan" not in original and rec["legacy_start"] == fingerprint
                and all(rec.get(k) == original.get(k) for k in
                        ("id", "track", "goal", "accept", "scope", "builder", "baseline", "contract")),
                "legacy_binding_mismatch")
    require(rec["id"] == sid and rec["track"] == row[1] and row[2] == board.cell(rec["goal"])[:100]
            and row[5] == board.criteria(rec), "registry_binding_mismatch")
    require(rec["protocol"] == "proportional", "protocol_mismatch")
    return dest, rec


def carry(project, source, skills, identities, dest, old, lines, rows):
    """只在旧任务下新增独立目录。签署原件和当时的控制文件永远保留。"""
    from types import SimpleNamespace
    selection = old["route"]
    route = routing.route(project, source, skills, selection["work"], old["goal"],
                          selection["high"], selection["external"])
    prior = selection.get("review_heuristics", {})
    review_cards.choose(project, source, skills, route, SimpleNamespace(
        goal=old["goal"], review_target=prior.get("targets", []),
        heuristics=prior.get("requirement", "optional")))
    route["skill_sources"] = {s: identities[s] for s in route["skills"]}
    rec = {k: old[k] for k in ("id", "track", "goal", "accept", "scope", "builder", "baseline",
                               "contract", "protocol")}
    rec.update(legacy_start=digest((dest / "start.json").read_bytes()),
               policy=history.policy(project), verifier=history.verifier(source),
               plan=dict(version=1, stage=None, source="旧任务原始验收条件", counterexample=None,
                         level="local", criteria=[old["accept"]], predecessor=None),
               rules=rule_hash(source), route=route)
    first = rec["baseline"]["head"]
    now = changes.head(project)
    if first and now and first != now:
        def version(ref):
            return json.loads(changes.git(project, "show", ref + ":.sge/project.json"))["version"]
        if version(first) != version(now):
            rec["upgrade_head"] = now
    validate_contract(project, skills, rec)
    items = journal.scope(rec)
    folder = safe(dest, "continuation")
    folder.mkdir(exist_ok=False)
    write(folder / "start.json", encoded(rec))
    state = journal.read(folder, rec)
    journal.render(folder, rec, state)
    sid = rec["id"]
    rows[sid][1][4] = board.anchor(sid, True)
    board.update(project, lines, rows, sid, False, journal.handover(rec, state),
                 journal.pointer(rec, state, False))
    return dict(id=sid, status="continued", batch=str(folder.relative_to(project)), requirements=items,
                next="保留旧证据，在接续目录中按实际结果 record。", may_publish=False)


def completion(dest, rec, state, candidate, kb, tree=None):
    last = next(e for e in reversed(state["events"]) if e["kind"] == "record")
    require(last["candidate"] == digest(encoded(candidate)), "candidate_drift: record a fresh result")
    evidence = {}
    for p in dest.rglob("*"):
        require(not p.is_symlink(), "unsafe_evidence_link")
        name = p.relative_to(dest).as_posix()
        if p.is_dir() or ("registration" in rec and name == "Progress.md") or name in journal.PAGES | {"completion.json", "start.json"}:
            continue
        require(p.is_file(), "unsupported_evidence")
        evidence[name] = digest(p.read_bytes())
    result = dict(version=1, task=rec["id"],
                head=state["head"], candidate=candidate, evidence=evidence, kb=kb,
                may_publish=False)
    if "verifier" in rec:
        result["evidence_executable"] = {
            name: bool((dest/name).stat().st_mode & 0o111) for name in evidence
        }
    if "boundary" in state:
        result["boundary"]=state["boundary"]
        require(state["boundary"]["can_finish"],"scope_pending")
    if rec.get("origin_kind") == "manual":
        result.update(origin_kind="manual",origin_sha256=digest((dest/"accession.json").read_bytes()),
                      acceptance=manual.close(dest.parents[3],rec,state,historical=tree is not None))
    else:
        result["start"] = digest((dest/"start.json").read_bytes())
    if "intake" not in rec["route"]:
        # 保留旧版原件字节。历史读取另报证据不足。
        if not (dest/"completion.json").exists():
            prior = [rec["goal"], rec["accept"], *(e["accept"] or "" for e in state["events"]
                                                     if e["kind"] == "amend")]
            require(all(orchestration.intake(t)["mode"] == "ordinary"
                        and not orchestration.intake(t)["facts"]["require_acceptance"] for t in prior),
                    "legacy_risk_requires_migration")
        result["independent_review"] = False
        return result
    root = dest.parents[2] if dest.name not in ("continuation","manual") else dest.parents[3]
    current = orchestration.candidate(root, rec, state, candidate)
    if tree is not None:
        current["tree"] = tree
    for e in state["events"]:
        if e["kind"] == "observe" and e["verified"]:
            require(journal.trusted_receipt(root,e), "independent_origin_unverified")
    material, issues = delivery_checks(root, dest, rec, state, candidate)
    require(not issues, "knowledge_delivery_pending: " + ", ".join(issues))
    report = orchestration.snapshot(rec, state, current, "finish", material=material,
                                    adapters=controls.adapters(root,rec,current))
    require(report["policy"] != "冲突待定", "review_policy_conflict")
    require(report.get("review", {}).get("status") == "clear", "review_pending")
    require(not report["required_checks_pending"], "required_check_pending")
    if "boundary" in state:
        report["boundary"]=state["boundary"]
        if state["boundary"]["independent"]=="passed":
            report["independent_review"]=True
    return dict(result, assessment=report, independent_review=report["independent_review"])


def verify_pages(dest, rec, row):
    done = row[3] == "done"
    final = None
    path = safe(dest, "completion.json")
    if done:
        require(path.is_file(), "missing_completion")
        final = load(path)
    state = journal.read(dest, rec, final=done)
    require(row[7] == journal.pointer(rec, state, done), "event_pointer_mismatch")
    require(row[6] == journal.next_cell(rec,state,done),
            "handover_mismatch")
    if done:
        require(rec["baseline"]["head"], "initial_baseline_required")
        expected = completion(dest, rec, state, final["candidate"], final["kb"],
                              final.get("assessment",{}).get("candidate",{}).get("tree"))
        require(path.read_bytes() == encoded(expected), "completion_or_evidence_drift")
    board.project_pages(dest, rec, state, final, check=True)
    return state, final


def active(project, source, skills, config, args, identities):
    lines, rows, _ = board.read(project, skills, source, defer_validation=bool(args.global_skill))
    if getattr(args, "manual", False):
        return manual.begin(project, source, skills, identities, args)
    ids = [i for i, (_, r) in rows.items() if r[3] == "doing"]
    if not args.id and len(ids) != 1:
        require(not args.global_skill, "global_skill_requires_single_task")
        return {"open_tasks": ids, "next": "select --id or start"}
    sid = args.id or ids[0]
    require(sid in rows, "unknown_task")
    row = rows[sid][1]
    dest, rec = record_for(project, sid, row)
    if rec.get("manual"):
        require(args.command == "resume", "no_machine_start: "+sid)
        return dict(id=sid,state=row[3],goal=rec["goal"],accept=row[5],next=row[6],notes=row[7],
                    registration=rec["registration"],machine_started=False,may_publish=False,
                    batch=str(dest.relative_to(project)),status="readback_only")
    route = rec["route"]
    args.task_work = route["work"]
    if "extraction" in route:
        from . import portability
        portability.extraction(project, rec["goal"], route["extraction"])
    recorded = route.get("skill_sources", {})
    requested = {k for k, v in recorded.items() if v["source"] == "global"}
    require(requested == set(args.global_skill),
            "task_skill_selection_mismatch: " + ", ".join(sorted(requested)))
    if requested:
        require(all(identities.get(k) == recorded[k] for k in requested), "global_skill_drift")
    snapshot = route.get("source_snapshot")
    if snapshot is not None:
        # 首次未安装且未选用的可选审查不追补进旧任务。原有来源仍逐项核验。
        observed = dict(identities)
        review = review_cards.NAME
        if (review in route.get("optional_unavailable", []) and review not in recorded
                and review not in snapshot):
            observed.pop(review, None)
        require(snapshot == observed, "source_snapshot_drift")
    if requested:
        board.validate(project, skills, source)
    if args.command == "continue":
        require(row[3] == "doing" and "plan" not in rec, "legacy_open_task_required")
        return carry(project, source, skills, identities, dest, rec, lines, rows)
    if "plan" not in rec:
        require(args.command == "resume", "legacy_task: continue --id " + sid)
        return dict(id=sid, state=row[3], goal=rec["goal"], accept=rec["accept"], legacy=True, boundary=scope.live(project,dest,rec,{}),
                    next=("continue --id " + sid if row[3] == "doing" else "历史任务，仅按需验签"),
                    previous_next=row[6], batch=str(dest.relative_to(project)),
                    rules_changed=rec["rules"] != rule_hash(source), may_publish=False)
    review_cards.verify(project, source, dest, rec, skills, identities)
    state, final = verify_pages(dest, rec, row)
    boundary = scope.live(project,dest,rec,state)
    continued = rec.get("origin_kind") == "manual"
    if continued and row[3] == "doing" and args.command not in ("resume","handoff"):
        manual.current(project, rec)
    delta = changes.task_delta(project, rec)
    risks = [p for p in delta if changes.protected(p) or subject(p, config["high_risk_paths"])]
    if args.command in ("budget","receive","audit"):
        require(row[3]=="doing" and "controls" in rec,"inactive_or_unbound_controls")
        if args.command == "receive":
            return controls.receive(project,rec,args.actor)
        if args.command == "audit":
            return controls.audit(project,rec,state)
        import sys
        from .common import unique
        return controls.process(project,rec,orchestration.candidate(project,rec,state,delta),
                                json.load(sys.stdin,object_pairs_hook=unique))

    def assess(state):
        current = orchestration.candidate(project, rec, state, delta)
        checked = [dict(e,verified=journal.trusted_receipt(project,e))
                   if e["kind"]=="observe" and e["verified"] else e for e in state["events"]]
        material, issues = delivery_checks(project, dest, rec, state, delta)
        report = orchestration.snapshot(rec, dict(state, events=checked), current, args.command,
                                        risks, controls.adapters(project,rec,current), material)
        if issues and "gates" in report:
            report["checks"].append(orchestration.check("knowledge_body", "fail", ", ".join(issues),
                                    ["acceptance"], "核对知识源、正文路径和当前证据"))
            report["gates"]["acceptance"] = "待核"
            report["required_checks_pending"] = True
        report["results"] = digest(encoded([e for e in checked if e["kind"]=="record"]))
        dynamic = [k for k in routing.SPECIALISTS.values() if k in state["items"] and k not in route["skills"]]
        if dynamic:
            report["additional_clauses"] = orchestration.clauses(
                dict(route, skills=dynamic, skill_sources=identities), skills)
        report["boundary"]=scope.live(project,dest,rec,state)
        if report["boundary"].get("independent")=="passed":
            report["independent_review"]=True
        return report

    if args.command == "gate":
        require(row[3] == "doing", "inactive_task")
        report = assess(state)
        require("gates" in report, "legacy_review_unknown")
        history.authorize_active(project, source, rec, state, delta, args.command)
        validate_contract(project, skills, rec)
        phase = args.phase
        ready = {"semantic":report["can_finalize"],"admission":report["can_implement"],
                 "acceptance":not state["pending"] and report["can_finalize"]
                              and not report["required_checks_pending"]
                              and report["gates"]["admission"] != "待核"
                              and report["gates"]["acceptance"] != "待核"}
        if phase == "acceptance":
            if continued:
                manual.close(project, rec, state)
            history.local(project,source,skills,config,sid,rows,delta)
            verified = [e for e in state["events"] if e["kind"] == "record"]
            require(verified and verified[-1]["candidate"] == digest(encoded(delta)), "candidate_drift")
            if "boundary" in state:
                require(boundary["can_finish"],"scope_pending")
        require(ready[phase], "review_pending: "+phase)
        return dict(id=sid, phase=phase, assessment=report, may_publish=False)
    if args.command == "resume":
        verdict = {}
        if continued and not final:
            manual.current(project,rec)
        if final:
            host = history.host_data(project)
            verdict = history.verify(project,source,skills,config,rows,sid,host,history.check_install(project,host),
                                     state,final,rec,row,dest)
        return dict(id=sid,boundary=boundary, verification=verdict, global_verified=False, pending=state["pending"], next=row[6], assessment=assess(state),
                    continuation=(dict(time=rec["continued_at"], actor=rec["builder"], historical_start=None,
                                       review_id=manual.receipt(project, rec, state)) if continued else None),
                    additions=[e for e in state["events"] if e["kind"] == "amend"],
                    requirements=state["items"], protected_changes=risks,
                    actions=journal.actions(rec, state, final), may_publish=False,
                    goal=rec["goal"], accept=rec["accept"], scope=rec["scope"], route=route,
                    upgrade_head=rec.get("upgrade_head"), state=row[3], entries=routing.entries(route, skills),
                    evidence=sorted(reviews.hashes(dest)), rules_changed=rec["rules"] != rule_hash(source),
                    changed=sorted(delta), status="readback_only", batch=str(dest.relative_to(project)))
    require(row[3] == "doing", "inactive_task")
    if args.command == "handoff":
        report = assess(state)
        packet = journal.packet(rec,dict(state,boundary=boundary) if "boundary" in state else state,report)
        if "facts" in report:
            packet.update(risk_facts=report["facts"], candidate=report["candidate"])
        return dict(packet=packet, assessment=report, sha256=digest(encoded(packet)), may_publish=False)
    if args.command not in ("note","amend") and not (args.command == "record" and args.outcome != "passed"):
        history.authorize_active(project, source, rec, state, delta, args.command)
    if args.command in ("note", "amend", "record", "observe","trace"):
        if args.command == "record" and args.outcome == "passed" and "intake" in route:
            report = assess(state)
            if set(route["work"]) & {"implementation", "repair"}:
                require(not report["facts"].get("design_only"), "design_only")
            if report.get("review",{}).get("mode") == "joint":
                require(report["can_implement"], "joint_review_pending")
        old_head=state["head"]
        state = journal.append(project, dest, rec, args, state)
        if old_head==state["head"]:
            return dict(id=sid,head=old_head,boundary=boundary,status="unchanged",may_publish=False)
        note = journal.handover(rec, state)
        if continued:
            pages = journal.pages(rec,state)
            pages["events/%06d.json" % len(state["events"])] = encoded(state["events"][-1])
            manual.publish(project, lines, rows, rec, state, pages)
        elif "boundary" in state:
            scope_transaction.publish(project,lines,rows,rec,state,
                {"events/%06d.json"%len(state["events"]):encoded(state["events"][-1])})
        else:
            board.project_pages(dest, rec, state)
            board.update(project, lines, rows, sid, False, note, journal.pointer(rec, state, False))
        return dict(id=sid,boundary=state.get("boundary"), next=note, pending=state["pending"], assessment=assess(state), head=state["head"], may_publish=False)
    require(args.command == "finish", "unsupported_lifecycle_command")
    changes.check_index(project)
    require(rec["baseline"]["head"], "initial_baseline_required")
    actual = changes.task_delta(project, rec)
    validate_contract(project, skills, rec)
    kb = limits(project, config, rec, actual, args.kb, state)
    state = journal.read(dest, rec, final=True)
    journal.validate_targets(project, dest, rec, state)
    gaps = history.local(project, source, skills, config, sid, rows, actual)
    if "boundary" in state:
        boundary=scope.live(project,dest,rec,state)
        if not boundary["can_finish"]:
            return dict(id=sid,status="blocked",error="scope_pending: candidate_drift or missing evidence",
                        boundary=boundary,may_publish=False,global_verified=False)
    final = completion(dest, rec, state, actual, kb)
    if continued:
        manual.close(project, rec, state)
        pages = journal.pages(rec, state, final)
        pages["completion.json"] = encoded(final)
        manual.publish(project, lines, rows, rec, state, pages, done=True)
    elif "boundary" in state:
        scope_transaction.publish(project,lines,rows,rec,state,{"completion.json":encoded(final)},final)
    else:
        write(safe(dest, "completion.json"), encoded(final))
        board.project_pages(dest, rec, state, final)
        board.update(project, lines, rows, sid, True, "", journal.pointer(rec, state, True))
    _, rows, _ = board.read(project, skills, source)
    verify_pages(dest, rec, rows[sid][1])
    return dict(id=sid,boundary=boundary, status="done", candidate=actual, kb=kb, requested_scope="task",
                global_verified=False,global_status="blocked" if gaps else "not_checked",global_blockers=gaps,
                independent_review=final["independent_review"], assessment=final.get("assessment", {"status":"历史记录不足"}),
                may_publish=False)


def check(project, source, skills, config, base, ci=False):
    require(not ci or base, "ci_base_required")
    changes.check_index(project)
    lines, rows, _ = board.read(project, skills, source)
    stages = board.plans(project,rows)
    manual_open = []
    root = safe(project, changes.BATCH)
    if root.exists():
        for item in root.iterdir():
            require(
                item.name.startswith("Goal-")
                and item.name[5:] in rows
                and item.is_dir()
                and not item.is_symlink(),
                "orphan: " + item.name,
            )
    ref = changes.revision(project, base) if base else changes.head(project)
    if ci:
        require(ref != changes.head(project), "ci_candidate_cannot_be_its_own_base")
        changes.git(project, "merge-base", "--is-ancestor", ref, "HEAD")
    require(
        ref, "initial_baseline_required: review and commit initial files before checking changes"
    )
    changes.git(project, "merge-base","--is-ancestor",ref,"HEAD")
    host = history.host_data(project)
    start_policy = history.policy(project)
    upgrades = history.check_install(project,host)
    layers = history.layers(project,ref)
    actual = changes.paths(project, ref)
    inspected = actual.union(*(set(v) for v in layers.values()))
    owners = {name:"trusted_upgrade" for name in upgrades if name in actual}
    decisions, blockers, excluded = {}, {}, {}
    blockers.update(history.missing(host,rows))
    global_gaps = {}
    included = {}
    head = changes.head(project)
    index = digest(changes.git(project,"ls-files","--stage","-z"))
    snapshot = {path:changes.identity(project,path) for path in sorted(inspected)}
    pending = []
    completed = []
    old = {}
    if ref:
        tree = changes.git(project, "ls-tree", "-z", ref, "--", changes.SESSION)
        if tree:
            old = {
                r.split("|")[1].strip(): r
                for r in changes.git(project, "show", ref + ":" + changes.SESSION)
                .decode()
                .splitlines()
                if r.startswith("| S-")
            }
            require(old.keys() <= rows.keys(), "removed_registration")
    def evaluate(sid,row):
        dest, record = record_for(project, sid, row)
        prefix = changes.BATCH + "Goal-" + sid + "/"
        touched = any(p.startswith(prefix) for p in actual) or sid not in old
        related = any(p in inspected for p in (record.get("baseline") or {}).get("existing",{}))
        included[sid] = "任务发生变化" if touched else "候选关联" if related else "全局历史核验"
        decisions[sid] = dict(state=row[3],history="unverified",current="not_completed",may_publish=False)
        if sid in old:
            prior = [v.strip() for v in old[sid].strip("|").split("|")]
            require(prior[1] == row[1] and (prior[3] not in {"done","cancelled"} or prior == row),
                    "history_regression: "+sid)
            for path in actual:
                if path.startswith(prefix) and (path.rsplit("/",1)[-1] in
                        {"start.json","registration.json","cancel.json","completion.json","plan.json","accession.json"}
                        or "/events/" in path):
                    require(not changes.git(project,"ls-tree","-z",ref,"--",":(literal)"+path),
                            "history_changed: "+path)
        if record.get("manual"):
            if sid in old:
                prior = [s.strip() for s in old[sid].strip("|").split("|")]
                require(prior[3] != "done" and (prior[3] != "cancelled" or prior == row)
                        and not (prior[3]=="doing" and row[3]!="doing"), "history_regression: "+sid)
                require(not any(p.startswith(prefix) and p.endswith(("/start.json","/registration.json"))
                                and not (project/p).exists() for p in actual), "removed_original: "+sid)
            if row[3] == "doing":
                manual_open.append(sid)
            return
        if record.get("stage_entry"):
            stage = stages.get(record["plan"]["stage"], {})
            require(stage.get("entry")==record["stage_entry"] and sid in stage["members"],"stage_drift")
        if row[3] != "done":
            if record.get("origin_kind") == "manual":
                manual.current(project,record)
            changed = touched or old.get(sid) != "| " + " | ".join(row) + " |"
            if "plan" in record:
                state, _ = verify_pages(dest, record, row)
                decisions[sid]["boundary"] = scope.live(project, dest, record, state)
                failed = history.unresolved(state)
                if failed:
                    reason = history.failure_reason(sid, state, failed)
                    decisions[sid].update(current="blocked", reason=reason, unresolved=failed)
                    global_gaps[sid] = reason
                    # 只有确实空的区间，或已核对失败样本与依赖的区间，才能局部通过。
                    if (base and not ci and not changed and
                            (not inspected or history.independent_failure(
                                project, host, "range", sid, snapshot, state, [record["builder"]]))):
                        excluded[sid] = "区间与未解失败无关，全局仍阻断"
                    else:
                        blockers[sid] = reason
                    return
            if changed:
                pending.append(sid)
            return
        if "plan" not in record:
            require(not touched and old.get(sid) == "| " + " | ".join(row) + " |",
                    "legacy_history_changed: " + sid)
            return
        state, final = verify_pages(dest, record, row)
        decisions[sid]["boundary"]=scope.live(project,dest,record,state)
        verdict = history.verify(project,source,skills,config,rows,sid,host,upgrades,state,final,record,row,dest)
        decisions[sid].update(verdict)
        new = set(verdict["owned"]).intersection(actual)
        collision = new.intersection(owners)
        require(not collision, "ownership_conflict: "+str(sorted(collision)))
        owners.update({path:sid for path in new})
        completed.append(sid)

    for sid, (_, row) in rows.items():
        try:
            evaluate(sid,row)
        except (ValueError, OSError, KeyError, TypeError, IndexError, AttributeError) as exc:
            reason = str(exc)
            global_gaps[sid] = reason
            decision = decisions.setdefault(sid,dict(state=row[3],may_publish=False))
            decision.update(current="blocked",reason=reason)
            if reason.startswith("current_"):
                decision["history"] = "verified"
            elif "missing_trusted" in reason:
                decision["history"] = "unknown"
            else:
                decision["history"] = "failed"
            blockers[sid] = reason
            if (base and not ci and row[3] == "done"
                    and sid in host.get("isolation",{}).get("range",{})):
                # 原归属必须可读，且本区间未触及旧登记或证据。
                prefix = changes.BATCH+"Goal-"+sid+"/"
                if sid not in old or old[sid] != "| " + " | ".join(row) + " |" or any(
                        p.startswith(prefix) for p in inspected):
                    continue
                folder, prior = record_for(project,sid,row)
                _, previous = verify_pages(folder,prior,row)
                if history.unrelated(host,"range",sid,snapshot,history.epoch(project,host),
                                     previous["candidate"],[prior["builder"]]):
                    excluded[sid] = "已核与本区间无关，保留全局缺口"
                    del blockers[sid]
    for sid in pending:
        blockers[sid] = "pending_tasks: "+sid
    for p in sorted(actual):
        if p == changes.SESSION:
            continue
        if p.startswith(changes.BATCH) and not changes.protected(p):
            require(p.split("/")[2] in {"Goal-" + x for x in rows}, "orphan: " + p)
            continue
        if p not in owners and not (changes.light_edit(project,p,ref)
                and not subject(p,config["high_risk_paths"] + config["knowledge_required_paths"])):
            blockers[p] = "untracked_work: "+p
    for p in layers["intermediate_protected"]:
        if p not in actual and p not in owners:
            blockers[p] = "intermediate_protected_change: "+p
    require(history.policy(project) == start_policy, "runtime_policy_changed")
    require(head == changes.head(project) and index == digest(changes.git(project,"ls-files","--stage","-z"))
            and actual == changes.paths(project,ref)
            and snapshot == {path:changes.identity(project,path) for path in inspected}
            and host == history.host_data(project), "verification_input_changed")
    global_gaps.update(blockers)
    scoped = bool(base and not ci)
    return dict(status="blocked" if blockers else "range_verified" if scoped else "verified",
                requested_scope="ci" if ci else "range" if scoped else "global",
                mode="range" if base else "working_tree",base=ref,head=head,layers=layers,
                completed=completed,verified_tasks=completed,manual_open=manual_open,stages=stages,
                warnings=board.warnings(lines,rows),ownership=owners,inspected=sorted(inspected),
                per_task=decisions,blockers=blockers,global_blockers=global_gaps,
                global_status="blocked" if global_gaps else "not_requested" if scoped else "verified",
                global_verified=not scoped and not global_gaps,may_publish=False,
                included=included,excluded=excluded,uncovered=["区间外的全局放行"] if scoped else [],
                claim="仅覆盖所列机器证据和变更。人工在办未验收，独立验收和对外权限另判。")


def overview(project, source, skills, config):
    lines, rows, directions = board.read(project, skills, source)
    tracks = {key:{} for key in directions}
    errors = history.missing(history.host_data(project),rows)
    for sid, (_, row) in rows.items():
        task = dict(id=sid,goal=row[2],status=row[3],next=row[6],notes=row[7],accept=row[5],
                    entry="Dashboard/"+row[4].split("](")[1][:-1],pending=None,decisions=[])
        stage = "未分阶段"
        try:
            dest,rec = record_for(project,sid,row)
            task.update(goal=rec["goal"],machine_started=not rec.get("manual",False))
            if rec.get("origin_kind") == "manual":
                task.update(machine_started=False,continued_at=rec["continued_at"],historical_start=None)
                if row[3] == "doing":
                    manual.current(project,rec)
            if rec.get("plan"):
                state,final = verify_pages(dest,rec,row)
                task["boundary"]=scope.live(project,dest,rec,state)
                if final:
                    host = history.host_data(project)
                    task["verification"] = history.verify(project,source,skills,config,rows,sid,host,
                        history.check_install(project,host),state,final,rec,row,dest)
                stage = rec["plan"].get("stage") or stage
                task.update(pending=state["pending"],decisions=[e for e in state["events"] if e["kind"]=="amend"])
        except (ValueError,OSError,KeyError,TypeError,IndexError) as exc:
            errors[sid] = str(exc)
        tracks[row[1]].setdefault(stage,[]).append(task)
    try:
        stages = board.plans(project,rows)
    except (ValueError,OSError,KeyError,TypeError) as exc:
        errors["stages"] = str(exc)
        stages = {}
    return dict(status="readback_only",global_verified=False,tracks=tracks,directions=directions,stages=stages,errors=errors,
                warnings=board.warnings(lines,rows),decisions="Dashboard/Decisions.md",verified=False,may_publish=False)
