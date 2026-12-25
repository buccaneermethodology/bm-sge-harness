"""Task registration, evidence-based completion and reverse lookup from actual changes."""

import fnmatch
import json
import re
from pathlib import Path
from . import board, changes, reviews, routing, review_cards, journal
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
    require(args.track in tracks, "missing_track")
    require(args.goal.strip() and re.fullmatch(r"[\w.@+-]+", args.builder), "incomplete_contract")
    for sid, (_, row) in rows.items():
        if row[3] == "doing" and row[2] == board.cell(args.goal)[:100]:
            raise ValueError("already_registered: resume --id " + sid)
    sid = "S-%03d" % (max((int(i[2:]) for i in rows), default=0) + 1)
    rec = dict(id=sid, track=args.track, goal=args.goal, accept="\n".join(args.accept),
               builder=args.builder, contract=args.contract, scope=args.scope, protocol="proportional",
               rules=rule_hash(source), route=route, baseline=changes.baseline(project))
    validate_contract(project, skills, rec)
    rec["plan"] = journal.initial(args, route, rec["baseline"])
    if rec["plan"]["predecessor"]:
        require(not changes.paths(project, rec["baseline"]["head"]), "clean_handoff_base_required")
    items = journal.scope(rec)
    board.add(project, lines, rec)
    _, rows, _ = board.read(project, skills, source)
    require(rows[sid][1][3] == "doing", "registration_readback_failed")
    return dict(id=sid, route=route, entries=routing.entries(route, skills), requirements=items,
                batch=str(board.batch(project, sid).relative_to(project)),
                existing_changes=sorted(rec["baseline"]["existing"]), status="implementation",
                next="按编号 record，满足要求后 finish。对外操作先核对真实授权。", may_publish=False)


def validate_contract(project, skills, rec):
    if rec.get("contract"):
        script(project, skills[routing.CONTRACT] / "scripts/validate_contract_package.py",
               safe(project, rec["contract"]))


def record_for(project, sid, row):
    dest = board.batch(project, sid)
    rec = load(safe(dest, "start.json"))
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
            and row[5] == board.cell(rec["accept"])[:150], "registry_binding_mismatch")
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


def completion(dest, rec, state, candidate, kb):
    last = next(e for e in reversed(state["events"]) if e["kind"] == "record")
    require(last["candidate"] == digest(encoded(candidate)), "candidate_drift: record a fresh result")
    evidence = {}
    for p in dest.rglob("*"):
        require(not p.is_symlink(), "unsafe_evidence_link")
        name = p.relative_to(dest).as_posix()
        if p.is_dir() or name in journal.PAGES | {"completion.json", "start.json"}:
            continue
        require(p.is_file(), "unsupported_evidence")
        evidence[name] = digest(p.read_bytes())
    return dict(version=1, task=rec["id"], start=digest((dest / "start.json").read_bytes()),
                head=state["head"], candidate=candidate, evidence=evidence, kb=kb,
                independent_review=False, may_publish=False)


def verify_pages(dest, rec, row):
    done = row[3] == "done"
    final = None
    path = safe(dest, "completion.json")
    if done:
        require(path.is_file(), "missing_completion")
        final = load(path)
    state = journal.read(dest, rec, final=done)
    require(row[7] == journal.pointer(rec, state, done), "event_pointer_mismatch")
    require(row[6] == ("按需跟进" if done else board.cell(journal.handover(rec, state))),
            "handover_mismatch")
    if done:
        require(rec["baseline"]["head"], "initial_baseline_required")
        expected = completion(dest, rec, state, final["candidate"], final["kb"])
        require(path.read_bytes() == encoded(expected), "completion_or_evidence_drift")
    journal.render(dest, rec, state, final, check=True)
    return state, final


def active(project, source, skills, config, args, identities):
    lines, rows, _ = board.read(project, skills, source, defer_validation=bool(args.global_skill))
    ids = [i for i, (_, r) in rows.items() if r[3] == "doing"]
    if not args.id and len(ids) != 1:
        require(not args.global_skill, "global_skill_requires_single_task")
        return {"open_tasks": ids, "next": "select --id or start"}
    sid = args.id or ids[0]
    require(sid in rows, "unknown_task")
    row = rows[sid][1]
    dest, rec = record_for(project, sid, row)
    route = rec["route"]
    args.task_work = route["work"]
    recorded = route.get("skill_sources", {})
    requested = {k for k, v in recorded.items() if v["source"] == "global"}
    require(requested == set(args.global_skill),
            "task_skill_selection_mismatch: " + ", ".join(sorted(requested)))
    if requested:
        require(all(identities.get(k) == recorded[k] for k in requested), "global_skill_drift")
        board.validate(project, skills, source)
    if args.command == "continue":
        require(row[3] == "doing" and "plan" not in rec, "legacy_open_task_required")
        return carry(project, source, skills, identities, dest, rec, lines, rows)
    if "plan" not in rec:
        require(args.command == "resume", "legacy_task: continue --id " + sid)
        return dict(id=sid, state=row[3], goal=rec["goal"], accept=rec["accept"], legacy=True,
                    next=("continue --id " + sid if row[3] == "doing" else "历史任务，仅按需验签"),
                    previous_next=row[6], batch=str(dest.relative_to(project)),
                    rules_changed=rec["rules"] != rule_hash(source), may_publish=False)
    review_cards.verify(project, source, dest, rec, skills, identities)
    state, final = verify_pages(dest, rec, row)
    if args.command == "resume":
        delta = changes.task_delta(project, rec)
        risks = [p for p in delta if changes.protected(p) or subject(p, config["high_risk_paths"])]
        return dict(id=sid, pending=state["pending"], next=row[6],
                    additions=[e for e in state["events"] if e["kind"] == "amend"],
                    requirements=state["items"], protected_changes=risks,
                    actions=journal.actions(rec, state, final), may_publish=False,
                    goal=rec["goal"], accept=rec["accept"], scope=rec["scope"], route=route,
                    upgrade_head=rec.get("upgrade_head"), state=row[3], entries=routing.entries(route, skills),
                    evidence=sorted(reviews.hashes(dest)), rules_changed=rec["rules"] != rule_hash(source),
                    changed=sorted(delta), status="readback_only", batch=str(dest.relative_to(project)))
    require(row[3] == "doing", "inactive_task")
    if args.command == "handoff":
        packet = journal.packet(rec, state)
        return dict(packet=packet, sha256=digest(encoded(packet)), may_publish=False)
    require(rec["rules"] == rule_hash(source), "rules_changed: use trusted baseline")
    if args.command in ("note", "amend", "record"):
        state = journal.append(project, dest, rec, args, state)
        journal.render(dest, rec, state)
        note = journal.handover(rec, state)
        board.update(project, lines, rows, sid, False, note, journal.pointer(rec, state, False))
        return dict(id=sid, next=note, pending=state["pending"], head=state["head"], may_publish=False)
    require(args.command == "finish", "unsupported_lifecycle_command")
    changes.check_index(project)
    require(rec["baseline"]["head"], "initial_baseline_required")
    actual = changes.task_delta(project, rec)
    validate_contract(project, skills, rec)
    kb = limits(project, config, rec, actual, args.kb, state)
    state = journal.read(dest, rec, final=True)
    journal.validate_targets(project, dest, rec, state)
    final = completion(dest, rec, state, actual, kb)
    write(safe(dest, "completion.json"), encoded(final))
    journal.render(dest, rec, state, final)
    board.update(project, lines, rows, sid, True, "", journal.pointer(rec, state, True))
    _, rows, _ = board.read(project, skills, source)
    verify_pages(dest, rec, rows[sid][1])
    return dict(id=sid, status="done", candidate=actual, kb=kb,
                independent_review=False, may_publish=False)


def check(project, source, skills, config, base, ci=False):
    require(not ci or base, "ci_base_required")
    changes.check_index(project)
    _, rows, _ = board.read(project, skills, source)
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
    actual = changes.paths(project, ref)
    owners = {}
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
    for sid, (_, row) in rows.items():
        dest, record = record_for(project, sid, row)
        prefix = changes.BATCH + "Goal-" + sid + "/"
        touched = any(p.startswith(prefix) for p in actual) or sid not in old
        if row[3] != "done":
            if touched or old.get(sid) != "| " + " | ".join(row) + " |":
                pending.append(sid)
            continue
        if "plan" not in record:
            require(not touched and old.get(sid) == "| " + " | ".join(row) + " |",
                    "legacy_history_changed: " + sid)
            continue
        state, final = verify_pages(dest, record, row)
        candidate = final["candidate"]
        if touched:
            journal.validate_targets(project, dest, record, state, historical=True)
            require(record["rules"] == rule_hash(source), "rules_changed")
            limits(project, config, record, candidate, final["kb"], state)
            observed = changes.task_delta(project, record)
            for path, value in candidate.items():
                require(path in observed and observed[path] == value, "candidate_drift: " + path)
            if record["contract"]:
                script(
                    project,
                    skills[routing.CONTRACT] / "scripts/validate_contract_package.py",
                    safe(project, record["contract"]),
                )
            for p, val in candidate.items():
                if p in actual and val == changes.identity(project, p):
                    require(p not in owners, "ownership_conflict: " + p)
                    owners[p] = sid
        completed.append(sid)
    require(not pending, "pending_tasks: " + ", ".join(pending))
    for p in sorted(actual):
        if p == changes.SESSION:
            continue
        if p.startswith(changes.BATCH) and not changes.protected(p):
            require(p.split("/")[2] in {"Goal-" + x for x in rows}, "orphan: " + p)
            continue
        require(
            p in owners
            or (
                changes.light_edit(project, p, ref)
                and not subject(p, config["high_risk_paths"] + config["knowledge_required_paths"])
            ),
            "untracked_work: " + p,
        )
    return dict(
        status="verified",
        mode="range" if base else "working_tree",
        base=ref,
        completed=completed,
        ownership=owners,
        inspected=sorted(actual),
        claim="仅核对可见变化与任务证据，不构成独立验收或对外操作授权。",
    )


def overview(project, source, skills):
    _, rows, _ = board.read(project, skills, source)
    tracks = {}
    for sid, (_, row) in rows.items():
        dest, rec = record_for(project, sid, row)
        plan = rec.get("plan", {})
        state = journal.read(dest, rec) if plan else None
        stage = plan.get("stage") or "未分阶段"
        tasks = tracks.setdefault(row[1], {}).setdefault(stage, [])
        tasks.append(dict(id=sid, goal=rec["goal"], status=row[3], next=row[6],
                          pending=state["pending"] if state else None,
                          decisions=[e for e in state["events"] if e["kind"] == "amend"] if state else [],
                          entry=str(dest.relative_to(project) / "README.md")))
    return dict(tracks=tracks, decisions="Dashboard/Decisions.md", verified=False, may_publish=False)
