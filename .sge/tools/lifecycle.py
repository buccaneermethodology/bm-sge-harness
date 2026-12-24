"""Task registration, signed acceptance and reverse lookup from actual changes."""

import fnmatch
import re
from pathlib import Path
from . import board, changes, reviews, routing, review_cards, signing
from .common import digest, encoded, load, require, review_mode, safe, script, write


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


def limits(project, config, record, changeset, kb=None):
    kinds = set(record["route"]["work"])
    if kinds & {"implementation", "repair"}:
        require(any(product(p, config) for p in changeset), "missing_product_change")
    if any(changes.protected(p) or subject(p, config["high_risk_paths"]) for p in changeset):
        require(record["route"]["high"], "semantic_review_required")
    if record["scope"]:
        for path in changeset:
            require(subject(path, record["scope"]), f"outside_scope: {path}")
    updated = knowledge_impact(project, config, kinds, changeset)
    if kb is not None:
        require(kb == ("updated" if updated else "unchanged"), "kb_impact_mismatch")


def authorize(root, record, dest):
    if record["pre"]:
        reviews.signed(root, dest, record, "pre")
        require(
            load(dest / "admitted.json") == {"pre": digest((dest / "pre.json").read_bytes())},
            "pre_not_admitted",
        )


def start(project, skills, source, args, route, mode):
    require(route["register"], "use_route_only_for_consultation_or_copy")
    lines, rows, tracks = board.read(project, skills, source)
    require(args.track in tracks, "missing_track")
    require(
        args.goal.strip() and args.accept.strip() and re.fullmatch(r"[\w.@+-]+", args.builder),
        "incomplete_contract",
    )
    for sid, (_, row) in rows.items():
        if row[3] == "doing" and row[2] == board.cell(args.goal)[:100]:
            raise ValueError("already_registered: resume --id " + sid)
    sid = "S-%03d" % (max((int(i[2:]) for i in rows), default=0) + 1)
    pre = route["high"] or route["external"]
    if args.contract:
        script(
            project,
            skills[routing.CONTRACT] / "scripts/validate_contract_package.py",
            safe(project, args.contract),
        )
    record = dict(
        id=sid,
        track=args.track,
        goal=args.goal,
        accept=args.accept,
        builder=args.builder,
        contract=args.contract,
        scope=args.scope,
        protocol="proportional",
        rules=rule_hash(source),
        route=route,
        pre=pre,
        baseline=changes.baseline(project),
    )
    cards = review_cards.prepare(record)
    if mode == "service":
        require((source / ".sge/project.json").read_bytes()
                == safe(project, ".sge/project.json").read_bytes(), "trusted_config_mismatch")
        record["signing"] = signing.MODE
        signature = signing.sign(project, source, "builder", args.builder, encoded(record))
        require(changes.baseline(project) == record["baseline"], "start_baseline_changed")
    board.add(project, lines, record)
    dest = board.batch(project, sid)
    if mode == "service":
        signing.publish(dest / "start.json.sig", signature)
        reviews.verify_start(project, dest, record)
    review_cards.save(dest, cards)
    _, rows, _ = board.read(project, skills, source)
    require(rows[sid][1][3] == "doing", "registration_readback_failed")
    return dict(
        id=sid,
        review_mode=mode,
        route=route,
        entries=routing.entries(route, skills),
        batch=str(board.batch(project, sid).relative_to(project)),
        review_cards=record.get("review_cards", {}),
        existing_changes=sorted(record["baseline"]["existing"]),
        status="pending_pre_review" if pre else "implementation",
        next="prepare --phase pre，独立复核后由主 Agent 执行 admit"
        if pre
        else "record real evidence",
        authority="External actions require independent verification of owner permission.",
    )


def record_for(project, sid, row):
    dest = board.batch(project, sid)
    rec = load(dest / "start.json")
    require(
        rec["id"] == sid
        and rec["track"] == row[1]
        and row[2] == board.cell(rec["goal"])[:100]
        and row[5] == board.cell(rec["accept"])[:150],
        "registry_binding_mismatch",
    )
    require(
        rec["protocol"] == "proportional"
        and rec["pre"] == (rec["route"]["high"] or rec["route"]["external"]),
        "protocol_mismatch",
    )
    return dest, rec


def task_mode(config, record):
    expected = signing.MODE if review_mode(config) == "service" else None
    require(record.get("signing") == expected and ("signing" in record) == bool(expected),
            "trusted_review_mode_mismatch")
    return review_mode(config)


def active(project, source, skills, config, args, identities):
    lines, rows, _ = board.read(project, skills, source, defer_validation=bool(args.global_skill))
    ids = [i for i, (_, r) in rows.items() if r[3] == "doing"]
    if not args.id and len(ids) != 1:
        require(not args.global_skill, "global_skill_requires_single_task")
        return {"open_tasks": ids, "next": "select --id or start"}
    sid = args.id or ids[0]
    require(sid in rows, "unknown_task")
    row = rows[sid][1]
    dest, record = record_for(project, sid, row)
    # A checkout must never be able to opt itself into using the developer's global scripts.
    recorded = record["route"].get("skill_sources", {})
    requested = {k for k, v in recorded.items() if v["source"] == "global"}
    require(
        requested == set(args.global_skill),
        "task_skill_selection_mismatch: " + ", ".join(sorted(requested)),
    )
    if requested:
        require(all(identities.get(k) == recorded[k] for k in requested), "global_skill_drift")
        board.validate(project, skills, source)
    if args.command in ("resume", "review-card") and (
        "signing" in record or (dest / "start.json.sig").exists()
    ):
        reviews.verify_start(project, dest, record)
    review_cards.verify(project, source, dest, record, skills, identities)
    if args.command == "review-card":
        require(record["rules"] == rule_hash(source), "review_rules_changed")
        return review_cards.receive(record, args)
    if args.command == "resume":
        if record.get("review_cards"):
            require(record["rules"] == rule_hash(source), "review_rules_changed")
        return dict(
            id=sid,
            goal=record["goal"],
            accept=record["accept"],
            scope=record["scope"],
            route=record["route"],
            state=row[3],
            review_mode="service" if "signing" in record else "manual",
            review_cards=record.get("review_cards", {}),
            entries=routing.entries(record["route"], skills),
            next=row[6],
            evidence=sorted(reviews.hashes(dest)),
            rules_changed=record["rules"] != rule_hash(source),
            changed=sorted(changes.delta(project, record["baseline"])),
            status="readback_only",
            batch=str(dest.relative_to(project)),
        )
    require(row[3] == "doing", "inactive_task")
    if args.command == "note":
        require(args.next.strip(), "next_required")
        board.update(project, lines, rows, sid, False, args.next)
        return {"id": sid, "next": args.next}
    changes.check_index(project)
    require(record["rules"] == rule_hash(source), "rules_changed: review using trusted baseline")
    mode = task_mode(config, record)
    if mode == "service" and args.command != "feedback":
        signing.service(project, source, "builder", record["builder"])
    actual = changes.delta(project, record["baseline"])
    if args.command == "admit" or (args.command in ("prepare", "feedback") and args.phase == "pre"):
        require(record["pre"] and not actual, "pre_must_precede_implementation")
        if args.command == "feedback":
            def pre_validation(request, delta):
                require(not delta, "pre_must_precede_implementation")

            return reviews.feedback(project, source, dest, record, args, actual, pre_validation)
        if args.command == "prepare":
            return reviews.request(project, dest, record, args, actual)
        reviews.signed(project, dest, record, "pre")
        write(dest / "admitted.json", encoded({"pre": digest((dest / "pre.json").read_bytes())}))
        return {"status": "pre_review_verified", "may_publish": False}
    authorize(project, record, dest)
    if record["contract"]:
        script(
            project,
            skills[routing.CONTRACT] / "scripts/validate_contract_package.py",
            safe(project, record["contract"]),
        )
    if args.command == "prepare":
        limits(project, config, record, actual, args.kb)
        return reviews.request(project, dest, record, args, actual)
    if args.command == "feedback":
        def final_validation(request, delta):
            authorize(project, record, dest)
            limits(project, config, record, delta, request["kb"])

        return reviews.feedback(project, source, dest, record, args, actual, final_validation)
    require(args.command == "finish", "unsupported_lifecycle_command")
    final = reviews.signed(project, dest, record, "final", actual)
    limits(project, config, record, actual, final["kb"])
    require(record["baseline"]["head"], "initial_baseline_required")
    board.update(project, lines, rows, sid, True, "")
    board.read(project, skills, source)
    return {"id": sid, "status": "done", "candidate": actual, "may_publish": False}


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
    reviewed = []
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
        authorize(project, record, dest)
        final = reviews.signed(project, dest, record, "final")
        candidate = final["candidate"]
        if touched:
            require(record["rules"] == rule_hash(source), "rules_changed")
            task_mode(config, record)
            limits(project, config, record, candidate, final["kb"])
            observed = changes.delta(project, record["baseline"])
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
        reviewed.append(sid)
    require(not pending, "pending_review: " + ", ".join(pending))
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
        reviewed=reviewed,
        ownership=owners,
        inspected=sorted(actual),
        claim="Checked visible changes and review bindings only. No publication authority.",
    )
