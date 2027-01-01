"""Task registration, evidence-based completion and reverse lookup from actual changes."""

import fnmatch
import json
import re
from pathlib import Path
from . import manual_continuation as manual, history, scope, scope_transaction
from . import fact_review, controls, orchestration, board, changes, reviews, routing, review_cards, journal
from . import cleanup_classification, task_status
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
              [rec["goal"], *(v["expected"] for v in active.values()),
               *(v["original"] for v in active.values() if "original" in v)]]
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


def limits(project, config, record, changeset, kb=None, state=None, *, historical=False):
    kinds = set(record["route"]["work"])
    if "import_tree" in kinds:
        require(changeset, "missing_import_change")
    if kinds & {"implementation", "repair"}:
        product_change = any(product(p, config) for p in changeset)
        correction = cleanup_classification.current(state) if state else None
        if correction and cleanup_classification.eligible(record, state) and (
                not product_change or correction["candidate"] == digest(encoded(changeset))):
            cleanup_classification.checked(project, config, record, state, changeset, historical=historical)
        else:
            require(product_change, "missing_product_change")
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


def contract_advisories(compatibility, rollback_status, high):
    """仅按冻结的合同内容和当前风险提示，不判定准入或代填原文。"""
    advisories = []
    if not compatibility or (isinstance(compatibility, str) and not compatibility.strip()):
        advisories.append("兼容对象为空（constitution.json#/compatibility_target）。"
                          "请核实需要兼容的对象和版本。此提示不改变准入条件。")
    if high and rollback_status != "declared":
        advisories.append("高风险合同未说明回滚办法（constitution.json#/rollback）。"
                          "请核实是否涉及写入或状态变化，如适用请补充恢复办法。此提示不改变准入条件。")
    return advisories


def contract_agreement(package, high):
    """提取已校验的约定。补充回滚说明只用于提示，不参与准入判定。"""
    constitution = load(safe(package, "constitution.json"))
    module = load(safe(package, "module-contract.json"))
    fields = ("entry", "purpose", "inputs", "outputs", "state_changes", "errors",
              "validation_surface", "constraints", "non_goals", "downstream_consumers")
    sources = {"compatibility": "constitution.json#/compatibility_target",
               "rollback": "constitution.json#/rollback",
               "non_goals": "constitution.json#/non_goals"}
    sources.update({f"contract.{key}": f"module-contract.json#/{key}" for key in fields})
    rollback = constitution.get("rollback")
    # 只区分是否声明，不从状态描述推导办法或认可例外。
    if "rollback" not in constitution:
        rollback_status = "absent"
    elif not rollback or (isinstance(rollback, str) and not rollback.strip()):
        rollback_status = "empty"
    else:
        rollback_status = "declared"
    compatibility = constitution["compatibility_target"]
    return dict(compatibility=compatibility, rollback=rollback,
                rollback_status=rollback_status, non_goals=constitution["non_goals"],
                sources=sources, advisories=contract_advisories(compatibility, rollback_status, high),
                contract={key: module.get(key) for key in fields},
                binding={p.name: digest(p.read_bytes()) for p in package.iterdir()
                         if p.is_file() and not p.is_symlink()})


def skill_delivery(record, state, skills, identities, final=None):
    """开工路由保留原件。当前动作、入口和条款按同一份已核来源输出。"""
    route = record["route"]
    actions = journal.actions(record, state, final)
    if "intake" not in route:
        actions = {k:v for k,v in actions.items() if k in route["skills"]}
    sources = {name: identities[name] for name in actions}
    work = sorted(set(route["work"]) | {k for k, name in routing.SPECIALISTS.items() if name in actions})
    current = dict(route, skills=list(actions), skill_sources=sources, work=work)
    extra = {}
    if route.get("auxiliary_skills"):
        extra["auxiliary_skills"] = route["auxiliary_skills"]
        extra["auxiliary_uses"] = [dict(e["auxiliary_use"], item=e["item"], outcome=e["outcome"],
                                        evidence=e["evidence"], evidence_sha256=e["sha256"])
                                   for e in state["events"] if "auxiliary_use" in e]
    return dict(**extra, actions=actions, entries=routing.entries(current, skills), skill_sources=sources,
                clauses=orchestration.clauses(current, skills))


def start(project, skills, source, args, route):
    require(route["register"], "use_route_only_for_consultation_or_copy")
    lines, rows, tracks = board.read(project, skills, source)
    sid = args.id
    if sid:
        require(sid in rows and rows[sid][1][3] == "todo", "unknown_or_inactive_task")
        row = rows[sid][1]
        require(not task_status.selected(project,row),"resume_existing_task: 用 status 恢复原有开工记录")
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
               assessment_binding=1, verifier=history.verifier(source))
    validate_contract(project, skills, rec)
    if "intake" in route:
        route["agreement"] = dict(behavior=args.goal, entry=args.contract, expected=args.accept,
                                  failure=args.counterexample, allowed=args.scope, checks=args.level,
                                  source=args.source, compatibility=None, rollback=None, non_goals=None)
        if args.contract:
            route["agreement"].update(contract_agreement(safe(project, args.contract), route["high"]))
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
    if rec["intent"]["revision"]:
        rec["display_version"] = 1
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
    step = initial["boundary"].get("next_action","按编号 record，满足要求后 finish。对外操作先核对真实授权。")
    return dict(id=sid, current_scope=journal.display(rec, initial, initial["boundary"]),
                route=route, boundary=initial["boundary"], assessment=assessment, requirements=items,
                **skill_delivery(rec, initial, skills, route["skill_sources"]),
                batch=str(board.batch(project, sid).relative_to(project)),
                existing_changes=sorted(rec["baseline"]["existing"]),
                status="implementation" if assessment.get("can_implement") else "draft",
                next=orchestration.guided(step, assessment.get("facts", {}), "evaluation" in route["work"]), may_publish=False)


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
            and row[5] == journal.criteria(rec, row[7]), "registry_binding_mismatch")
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
               policy=history.policy(project), assessment_binding=1, verifier=history.verifier(source),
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


def completion(dest, rec, state, candidate, kb, tree=None, *, closing=None):
    last = next(e for e in reversed(state["events"]) if e["kind"] == "record")
    require(last["candidate"] == digest(encoded(candidate)), "candidate_drift: record a fresh result")
    evidence = {}
    for p in dest.rglob("*"):
        require(not p.is_symlink(), "unsafe_evidence_link")
        name = p.relative_to(dest).as_posix()
        # 状态决定另按序核对；重开后不改变原完成记录的证据集。
        if re.fullmatch(r"status-decisions/[0-9]{6}\.json", name):
            continue
        if p.is_dir() or ("registration" in rec and name == "Progress.md") or name in journal.PAGES | {"completion.json", "start.json"}:
            continue
        require(p.is_file(), "unsupported_evidence")
        evidence[name] = digest(p.read_bytes())
    result = dict(version=1, task=rec["id"],
                head=state["head"], candidate=candidate, evidence=evidence, kb=kb,
                may_publish=False)
    if state.get("assessment_binding") == 1:
        result["assessment_binding"] = 1
        result["closing_verifier"] = state["closing_verifier"]
    if "verifier" in rec:
        result["evidence_executable"] = {
            name: bool((dest/name).stat().st_mode & 0o111) for name in evidence
        }
    if state.get("history_notes"):
        result["history_notes"] = state["history_notes"]
    if state.get("closeout_version") == 2:
        result["closeout_version"] = 2
    if state.get("display_version") == 1:
        result["display_version"] = 1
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
            require(journal.local_review(rec,e), "independent_origin_unverified")
    material, issues = delivery_checks(root, dest, rec, state, candidate)
    require(not issues, "knowledge_delivery_pending: " + ", ".join(issues))
    report = orchestration.snapshot(rec, state, current, "finish", material=material,
                                    adapters=controls.adapters(root,rec,current,closing=closing))
    require(report["policy"] != "冲突待定", "review_policy_conflict")
    require(report.get("review", {}).get("status") == "clear", "review_pending")
    require(not report["required_checks_pending"], "required_check_pending")
    require(all(c["status"] in {"pass", "not_applicable"} and not c["blocks"]
                for c in report["checks"] if c["id"] == "authority"), "external_authority_pending")
    # 只检查本次收尾相关门槛。仅禁止后续实施或发布的提示不能阻止本地收尾。
    require(report.get("can_finalize") is True and not any(
        {"conclusion", "semantic", "acceptance", "admission", "security", "safety"}.intersection(c["blocks"])
        or (c["id"] in {"security", "safety"} and c["status"] in {"fail", "unknown"})
        for c in report["checks"]), "current_conclusion_blocked")
    if "boundary" in state:
        report["boundary"]=state["boundary"]
        if state["boundary"]["independent"]=="passed":
            report["independent_review"]=True
    return dict(result, assessment=report, independent_review=report["independent_review"])


def verify_pages(dest, rec, row, *, intent=None, origins=None):
    done = row[3] == "done"
    final = None
    path = safe(dest, "completion.json")
    if done:
        require(path.is_file(), "missing_completion")
        final = load(path)
    state = journal.read(dest, rec, final=done, origins=origins)
    if final and final.get("assessment_binding") == 1:
        state["assessment_binding"] = 1
        require(re.fullmatch(r"[0-9a-f]{64}", final.get("closing_verifier", "")), "closing_verifier_missing")
        state["closing_verifier"] = final["closing_verifier"]
    if final and final.get("history_notes"):
        state["history_notes"] = final["history_notes"]
    if final and final.get("closeout_version") == 2:
        state["closeout_version"] = 2
    if final and final.get("display_version") == 1 and not journal.current_pages(rec, state):
        state["display_version"] = 1
    require(row[7] == journal.pointer(rec, state, done), "event_pointer_mismatch")
    require(row[6] == journal.next_cell(rec,state,done),
            "handover_mismatch")
    if done:
        require(rec["baseline"]["head"], "initial_baseline_required")
        expected = completion(dest, rec, state, final["candidate"], final["kb"],
                              final.get("assessment",{}).get("candidate",{}).get("tree"),
                              closing=scope_transaction.closing_images(dest.parents[2],rec,state,final,intent))
        expected = history.original_projection(rec, final, expected, state)
        require(path.read_bytes() == encoded(expected), "completion_or_evidence_drift")
    try:
        board.project_pages(dest, rec, state, final, check=True)
    except ValueError as exc:
        # 旧任务首次收尾时可能按内存插入顺序写事实行。只接受原生成器
        # 在已核实的同一完成件上生成的完整字节，不忽略其他页面差异。
        if not done or str(exc) != "task_page_drift: Closeout.md" or "registration" not in rec:
            raise
        if "boundary" in state or not expected.get("assessment",{}).get("facts"):
            raise
        board.project_pages(dest, rec, dict(state,legacy_fact_order=True), expected, check=True)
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
    if task_status.selected(project,row):
        return task_status.readback(project,row,args.command)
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
    for name, identity in getattr(args, "auxiliary", {}).items():
        require(name in route.get("auxiliary_skills", {}), "未选择该辅助技能：" + name)
        require(route["auxiliary_skills"][name] == identity, "辅助技能已变化，请核对原版本：" + name)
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
    origins = {} if args.command in ("handoff", "resume") else None
    state, final = verify_pages(dest, rec, row, origins=origins)
    boundary = scope.live(project,dest,rec,state)
    view = journal.display(rec, state, boundary)
    args.fact_review = fact_review.review(project, rows, sid, rec, state)

    continued = rec.get("origin_kind") == "manual"
    if continued and row[3] == "doing" and args.command not in ("resume","handoff"):
        manual.current(project, rec)
    ownership = {}
    delta = changes.task_delta(project, rec, ownership=ownership)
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
        checked = [dict(e,verified=journal.local_review(rec,e))
                   if e["kind"]=="observe" and e["verified"] else e for e in state["events"]]
        material, issues = delivery_checks(project, dest, rec, state, delta)
        closing = scope_transaction.closing_images(project, rec, state, final)
        report = orchestration.snapshot(rec, dict(state, events=checked), current, args.command,
                                        risks, controls.adapters(project,rec,current,closing=closing), material)
        if issues and "gates" in report:
            report["checks"].append(orchestration.check("knowledge_body", "fail", ", ".join(issues),
                                    ["acceptance"], "核对知识源、正文路径和当前证据"))
            report["gates"]["acceptance"] = "待核"
            report["required_checks_pending"] = True
        agreement = route.get("agreement", {})
        # 旧版没有提取结果，不能把未提取误报为合同缺项。
        if "rollback_status" in agreement:
            high = (route["high"] or report.get("review", {}).get("mode") == "joint"
                    or any(e["kind"] == "amend" and e.get("high") for e in state["events"]))
            report["contract_advisories"] = contract_advisories(
                agreement["compatibility"], agreement["rollback_status"], high)
        report["results"] = digest(encoded([e for e in checked if e["kind"]=="record"]))
        report["boundary"]=scope.live(project,dest,rec,state)
        if report["boundary"].get("independent")=="passed":
            report["independent_review"]=True
        delivery = skill_delivery(rec, state, skills, identities, final)
        added = {k: v for k, v in delivery["clauses"].items() if k not in route["skills"]}
        if added:
            report["additional_clauses"] = added
        return report, delivery

    if args.command in ("gate", "finish", "handoff", "resume") and view:
        # 拒绝时仍可核对本次读到的分项。不得把它写入决定、继承包或复核摘要。
        args.current_scope = view
    if args.command == "gate":
        require(row[3] == "doing", "inactive_task")
        report, delivery = assess(state)
        require("gates" in report, "legacy_review_unknown")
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
            verified = [e for e in state["events"] if e["kind"] == "record"]
            require(verified and verified[-1]["candidate"] == digest(encoded(delta)), "candidate_drift")
            if "boundary" in state:
                require(boundary["can_finish"],"scope_pending")
            if cleanup_classification.current(state):
                limits(project, config, rec, delta, state=state)
        pending = "review_pending: " + phase
        if phase == "admission" and not ready[phase]:
            for notice in report.get("contract_advisories", []):
                pending += " · " + notice
        require(ready[phase], pending)
        return dict(id=sid, current_scope=view, phase=phase, assessment=report, **delivery, may_publish=False)
    if args.command == "resume":
        verdict = {}
        if continued and not final:
            manual.current(project,rec)
        if final:
            host = {}
            verdict = history.verify(project,source,skills,config,rows,sid,host,{},
                                     state,final,rec,row,dest)
        report, delivery = assess(state)
        step = row[6]
        if not final:
            step = journal.live_next(rec, state, boundary, step, report)
            step = orchestration.guided(step, report.get("facts", {}), "evaluation" in route["work"])
        # 只更新接手视图，不改开工原件或参与候选摘要计算的对象。
        current_route = route
        if "contract_advisories" in report:
            current_route = dict(route, agreement=dict(route["agreement"], advisories=report["contract_advisories"]))
        details = journal.handoff_details(rec, state, boundary, origins, args.fact_review)
        return dict(id=sid,handoff_details=details,other_task_paths=ownership,current_scope=view, boundary=boundary, verification=verdict, global_verified=False, pending=state["pending"], next=step, assessment=report,
                    continuation=(dict(time=rec["continued_at"], actor=rec["builder"], historical_start=None,
                                       review_id=manual.receipt(project, rec, state)) if continued else None),
                    scope_change=(scope.change_path(rec, state) if not final and rec.get("scope_version") == 2 else None),
                    additions=[e for e in state["events"] if e["kind"] == "amend"],
                    **({"classification_corrections": [e for e in state["events"] if e["kind"] == "reclassify"]}
                       if cleanup_classification.current(state) else {}),
                    requirements=state["items"], protected_changes=risks,
                    **delivery, may_publish=False,
                    goal=rec["goal"], accept=rec["accept"], scope=rec["scope"], route=current_route,
                    upgrade_head=rec.get("upgrade_head"), state=row[3],
                    evidence=sorted(reviews.hashes(dest)), rules_changed=rec["rules"] != rule_hash(source),
                    changed=sorted(delta), status="readback_only", batch=str(dest.relative_to(project)))
    require(row[3] == "doing", "inactive_task")
    if args.command == "handoff":
        args.id = sid
        report, delivery = assess(state)
        details = journal.handoff_details(rec, state, boundary, origins, args.fact_review)
        try:
            packet = journal.packet(rec,dict(state,boundary=boundary) if "boundary" in state else state,report)
        except ValueError as exc:
            if str(exc) != "no_pending_requirements":
                raise
            # 返回主入口做与成功读取相同的二次一致性检查，再输出拒绝。
            return dict(status="blocked", error=str(exc), global_verified=False, may_publish=False,
                        handoff_note=journal.no_packet(sid, view, details), handoff_details=details,
                        **({"current_scope": view} if view else {}))
        if "facts" in report:
            packet.update(risk_facts=report["facts"], candidate=report["candidate"])
        return dict(current_scope=view, packet=packet, handoff_details=details, assessment=report, sha256=digest(encoded(packet)),
                    **delivery, may_publish=False)
    if args.command == "amend" and (args.replaces or args.defer):
        return dict(scope.check_change(project, dest, rec, state, args), current_scope=view)
    if args.command == "reclassify":
        changes.check_index(project)
        args.cleanup = cleanup_classification.prepare(project, config, rec, state, delta)
    if args.command in ("note", "amend", "record", "observe","trace","reclassify"):
        if args.command == "record" and args.outcome == "passed" and "intake" in route:
            report, delivery = assess(state)
            if set(route["work"]) & {"implementation", "repair"}:
                require(not report["facts"].get("design_only"), "design_only")
            if report.get("review",{}).get("mode") == "joint":
                require(report["can_implement"], "joint_review_pending")
        old_head=state["head"]
        state = journal.append(project, dest, rec, args, state)
        args.fact_review = fact_review.review(project, rows, sid, rec, state)
        if args.command=="record" and args.outcome=="passed" and args.fact_review:
            item = args.fact_review["items"].get(sid + "/" + args.item)
            if item and item["changes"]:
                require(item["status"]=="verified","fact_recheck_required: "+item["reason"])
        if old_head==state["head"]:
            return dict(id=sid,current_scope=view,head=old_head,boundary=boundary,status="unchanged",may_publish=False)
        if args.fact_review and not continued and "boundary" not in state:
            state = journal.save_legacy(dest, rec, state["events"][-1], len(state["events"]))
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
        report, delivery = assess(state)
        step = journal.live_next(rec, state, report["boundary"], note, report)
        return dict(id=sid, current_scope=journal.display(rec, state, state.get("boundary")),
                    boundary=state.get("boundary"),
                    next=orchestration.guided(step, report.get("facts", {}), "evaluation" in route["work"]),
                    pending=state["pending"], assessment=report, head=state["head"],
                    **({"classification_correction": state["events"][-1]} if args.command == "reclassify" else {}),
                    **delivery, may_publish=False)
    require(args.command == "finish", "unsupported_lifecycle_command")
    if args.fact_review:
        require(not args.fact_review["waiting"], "fact_recheck_required: 本项事实待核")
    changes.check_index(project)
    require(rec["baseline"]["head"], "initial_baseline_required")
    actual = changes.task_delta(project, rec)
    validate_contract(project, skills, rec)
    kb = limits(project, config, rec, actual, args.kb, state)
    state = journal.read(dest, rec, final=True)
    journal.validate_targets(project, dest, rec, state)
    if "boundary" in state:
        boundary=scope.live(project,dest,rec,state)
        if not boundary["can_finish"]:
            reason = ("请核对本项原件和范围。待核 " + "、".join(boundary["source_status"])
                      if view and boundary["source_status"] != ["verified"] else "candidate_drift or missing evidence")
            return dict(id=sid,current_scope=journal.display(rec, state, boundary),
                        status="blocked",error="scope_pending: " + reason,
                        boundary=boundary,may_publish=False,global_verified=False)
    # 旧版任务可能不再追加事件便直接收尾。仅新完成件记录本次排版。
    if view and not journal.current_pages(rec, state):
        state["display_version"] = 1
    state["closeout_version"] = 2
    state["assessment_binding"] = 1
    state["closing_verifier"] = history.verifier(source)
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
    return dict(id=sid,current_scope=journal.display(rec, state, boundary),boundary=boundary, status="done", candidate=actual, kb=kb, requested_scope="task",
                global_verified=False,global_status="not_checked",global_blockers={}, impact_owner="执行 Agent",
                claim=f"仅本项已关单。相对开工时的工作区有 {len(actual)} 个交付差异。"
                      "原有未跟踪文件未改变时不计入。提交状态和全局遗留问题请另查 check。",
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
    host = {}
    start_policy = history.policy(project)
    upgrades = {}
    layers = history.layers(project,ref)
    actual = changes.paths(project, ref)
    inspected = actual.union(*(set(v) for v in layers.values()))
    owners = {}
    decisions, blockers, excluded = {}, {}, {}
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
    fact_checks = {}
    historical_candidates = {}
    historical_baselines = {}
    def evaluate(sid,row):
        decision = task_status.selected(project,row)
        prefix = changes.BATCH + "Goal-" + sid + "/"
        touched = any(p.startswith(prefix) for p in actual) or sid not in old
        decisions[sid] = dict(state=row[3],history="unverified",current="not_completed",may_publish=False)
        if sid in old:
            prior = [v.strip() for v in old[sid].strip("|").split("|")]
            transition = task_status.transition(project,row,prior)
            if prior[3] in {"done","cancelled","paused","closed"} and prior == row:
                require(old[sid] == lines[rows[sid][0]], "history_row_changed: "+sid)
            require(prior[1] == row[1] and (prior[3] not in {"done","cancelled","paused","closed"}
                    or prior == row or transition),
                    "history_regression: "+sid)
            for path in actual:
                if path.startswith(prefix) and (path.rsplit("/",1)[-1] in
                        {"start.json","registration.json","cancel.json","completion.json","plan.json","accession.json"}
                        or "/events/" in path or "/status-decisions/" in path):
                    require(not changes.git(project,"ls-tree","-z",ref,"--",":(literal)"+path),
                            "history_changed: "+path)
        if decision:
            included[sid] = "用户决定，技术结果另列"
            decisions[sid] = task_status.summary(project,row)
            if decisions[sid].get("history_warning"):
                blockers[sid] = decisions[sid]["history_warning"]
            return
        dest, record = record_for(project, sid, row)
        related = any(p in inspected for p in (record.get("baseline") or {}).get("existing",{}))
        included[sid] = "任务发生变化" if touched else "候选关联" if related else "全局历史核验"
        if record.get("manual"):
            if sid in old and not transition:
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
                decisions[sid]["current_scope"] = journal.display(record, state, decisions[sid]["boundary"])
                fact_checks[sid] = fact_review.review(project, rows, sid, record, state)
                failed = history.unresolved(state)
                if failed:
                    reason = history.failure_reason(sid, state, failed)
                    decisions[sid].update(current="blocked", reason=reason, unresolved=failed)
                    global_gaps[sid] = reason
                    if not base or changed:
                        blockers[sid] = reason
                    else:
                        excluded[sid] = "保留其他任务未解失败，仅列全局报告"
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
        decisions[sid]["current_scope"] = journal.display(record, state, decisions[sid]["boundary"])
        fact_checks[sid] = fact_review.review(project, rows, sid, record, state)
        # 按区间中新提交的原始完成件逐文件重验。历史完成件与工作区草稿不能认领。
        receipt = str((dest/"completion.json").relative_to(project))
        in_range = bool(base and receipt in layers["committed"] and not history.current_tool(project,source,record) and
                        not changes.git(project,"ls-tree","-z",ref,"--",":(literal)"+receipt))
        if in_range:
            committed_rows = changes.git(project,"show",head+":"+changes.SESSION).decode().splitlines()
            matching = [line for line in committed_rows if line.startswith("| "+sid+" |")]
            require(matching == [lines[rows[sid][0]]] and row[3]=="done",
                    "uncommitted_task_row: "+sid)
            require(not any(p.startswith(prefix) for layer in ("staged","unstaged","untracked")
                            for p in layers[layer]), "uncommitted_task_evidence: "+sid)
        verdict = history.verify(project,source,skills,config,rows,sid,host,upgrades,
                                 state,final,record,row,dest,in_range=in_range)
        if in_range:
            verdict["owned"] = sorted(set(verdict["owned"]).intersection(layers["committed"])
                                      .difference(layers["staged"],layers["unstaged"],layers["untracked"]))
        decisions[sid].update(verdict)
        if verdict["history"] == "recorded":
            # 所有旧原件核完后再统一比对，避免先看到旧值就误判后续同路径版本。
            if sid in old:
                historical_candidates[sid] = final["candidate"]
                historical_baselines[sid] = record["baseline"]["existing"]
            else:
                decisions[sid]["paths_for_executor"] = sorted(set(final["candidate"]).intersection(inspected))
            excluded[sid] = verdict["reason"]
            return
        new = set(verdict["owned"]).intersection(actual)
        collision = new.intersection(owners)
        if collision:
            decisions[sid]["also_recorded"] = sorted(collision)
            new -= collision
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
    retained, conflicts = history.untracked_history(historical_candidates, layers, snapshot, historical_baselines)
    for sid, paths in conflicts.items():
        decisions[sid]["paths_for_executor"] = paths
    for sid in pending:
        blockers[sid] = "pending_tasks: "+sid
    # 现时适用性另列，不丢弃已有历史、失败或区间独核结果。
    for sid, review in fact_checks.items():
        fact_review.present(decisions[sid], review)
    # 区间检查只对区间内变更负责。其他任务的原有缺口保留在全局报告。
    if base:
        for sid in list(blockers.keys() & rows.keys() & old.keys()):
            prefix = changes.BATCH + "Goal-" + sid + "/"
            if (old[sid] == "| " + " | ".join(rows[sid][1]) + " |"
                    and not any(path.startswith(prefix) for path in inspected)):
                global_gaps[sid] = blockers.pop(sid)
                excluded[sid] = "本区间未改此任务；原问题见全局报告"
    for p in sorted(actual):
        if p == changes.SESSION:
            continue
        if p.startswith(changes.BATCH) and not changes.protected(p):
            require(p.split("/")[2] in {"Goal-" + x for x in rows}, "orphan: " + p)
            continue
        if p not in owners and p not in retained and not (changes.light_edit(project,p,ref)
                and not subject(p,config["high_risk_paths"] + config["knowledge_required_paths"])):
            blockers["path:"+p if p in rows else p] = "untracked_work: "+p
    for p in layers["intermediate_protected"]:
        if p not in actual and p not in owners:
            blockers["path:"+p if p in rows else p] = "intermediate_protected_change: "+p
    require(history.policy(project) == start_policy, "runtime_policy_changed")
    require(head == changes.head(project) and index == digest(changes.git(project,"ls-files","--stage","-z"))
            and actual == changes.paths(project,ref)
            and snapshot == {path:changes.identity(project,path) for path in inspected}, "verification_input_changed")
    global_gaps.update(blockers)
    scoped = bool(base)
    carried = sorted(k for k,v in decisions.items() if v.get("history")=="recorded")
    return dict(status="blocked" if blockers else "range_verified" if scoped else "current_verified" if carried else "verified",
                requested_scope="ci" if ci else "range" if scoped else "global",
                mode="range" if base else "working_tree",base=ref,head=head,layers=layers,
                completed=completed,verified_tasks=completed,manual_open=manual_open,stages=stages,
                historical_not_reverified=carried, historical_untracked=retained,
                history_notice=f"有 {len(retained)} 个未跟踪文件与旧结项记录一致，仅列为历史留存，不计入本次交付。"
                               "暂存、提交和实际覆盖仍须核对归属。",
                warnings=board.warnings(lines,rows),ownership=owners,inspected=sorted(inspected),
                per_task=decisions,blockers=blockers,global_blockers=global_gaps,
                global_status="blocked" if global_gaps else "not_requested" if scoped else "history_not_reverified" if carried else "verified",
                global_verified=not scoped and not global_gaps and not carried,may_publish=False,
                included=included,excluded=excluded,uncovered=["区间外的全局放行"] if scoped else [],
                claim=("本次检查仍有阻断，请按 blockers 核对。已关单任务的单项结果仍须按各自证据理解。"
                       if blockers else "仅覆盖所列机器证据和变更。")
                      + "人工在办未验收，独立验收和对外权限另判。")


def overview(project, source, skills, config):
    lines, rows, directions = board.read(project, skills, source)
    tracks = {key:{} for key in directions}
    errors = {}
    for sid, (_, row) in rows.items():
        task = dict(id=sid,goal=row[2],status=row[3],next=row[6],notes=row[7],accept=row[5],
                    entry="Dashboard/"+row[4].split("](")[1][:-1],pending=None,decisions=[])
        stage = "未分阶段"
        try:
            if task_status.selected(project,row):
                task.update(task_status.summary(project,row))
                tracks[row[1]].setdefault(task.get("stage") or stage,[]).append(task)
                continue
            dest,rec = record_for(project,sid,row)
            task.update(goal=rec["goal"],machine_started=not rec.get("manual",False))
            if rec.get("origin_kind") == "manual":
                task.update(machine_started=False,continued_at=rec["continued_at"],historical_start=None)
                if row[3] == "doing":
                    manual.current(project,rec)
            if rec.get("plan"):
                state,final = verify_pages(dest,rec,row)
                task["boundary"]=scope.live(project,dest,rec,state)
                task["current_scope"] = journal.display(rec, state, task["boundary"])
                if not final:
                    task["next"] = journal.live_next(rec, state, task["boundary"], row[6])
                if final:
                    host = {}
                    task["verification"] = history.verify(project,source,skills,config,rows,sid,host,
                        {},state,final,rec,row,dest)
                stage = rec["plan"].get("stage") or stage
                fact_review.present(task, fact_review.review(project, rows, sid, rec, state))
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
