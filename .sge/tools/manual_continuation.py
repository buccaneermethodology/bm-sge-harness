"""人工在办只追加接续原件。原始开工时间和旧改动归属不能由本次操作推定。"""
import os
import re
from . import board, changes, journal, routing, orchestration
from .common import digest, encoded, load, require, safe, write
from .verification import pin, ledger, independent, inventory, epoch

TX = "Dashboard/.manual-transaction"
WITNESS = TX + ".committed"
INDEX = "recovery.json"


def pending(root):
    return safe(root, TX).exists() or safe(root, WITNESS).exists()


def recovery_index(folder, rec):
    """固定应有目录和原提交状态。不能从现存目录倒推预期集合。"""
    path = safe(folder, INDEX)
    require(path.is_file(), "manual_recovery_index_missing")
    expected = load(path)
    require(isinstance(expected, dict) and path.read_bytes() == encoded(expected)
            and set(p.name for p in folder.glob(".recovered-*")) ==
            {".recovered-" + token for token in expected}, "manual_recovery_archive_drift")
    for token, committed in expected.items():
        require(re.fullmatch("[a-f0-9]{64}", token) and type(committed) is bool,
                "manual_recovery_index_invalid")
        archive = safe(folder, ".recovered-" + token)
        intent = load(safe(archive, "intent.json"))
        files = {"intent.json": "f:" + token}
        if committed:
            files["committed"] = "f:" + digest(token.encode())
        require(intent["task"] == rec["id"] and pin(intent) == token
                and intent["approval"] == rec["approval"]
                and intent["preview"] == pin(rec["preview"])
                and inventory(archive) == files, "manual_recovery_archive_drift")
    return expected


def sources(root, sid, row, actor, host):
    doc = host.get("manual", {}).get(sid)
    require(doc and doc["repo"] == host["repo"] and doc["task"] == sid,
            "manual_source_missing: "+sid)
    independent(doc, [actor])
    versions = doc["versions"]
    require(len(versions) >= 2 and versions[-1]["row"] == row
            and row[3] == "doing" and row[4].endswith("/Goal-"+sid+"/README.md)")
            and all(journal.filled(v) for v in doc["criteria"]) and doc["criteria"]
            and board.cell(doc["goal"])[:100] == row[2]
            and board.cell(" ".join(doc["criteria"]))[:150] == row[5]
            and journal.filled(doc["handoff"], doc["counterexample"], doc["subject"]),
            "manual_source_mismatch")
    for item in versions:
        prior = item["row"]
        require(len(prior) == 8 and prior[:3] == row[:3] and prior[4:6] == row[4:6]
                and prior[3] in ("todo", "doing") and journal.filled(item["source"])
                and re.fullmatch("[a-f0-9]{64}", item["sha256"]), "manual_history_mismatch")
    require(len({item["source"] for item in versions}) > 1
            and len({item["sha256"] for item in versions}) > 1, "manual_handoff_missing")
    for name, value in doc["references"].items():
        path = safe(root, name)
        require(name.startswith(changes.BATCH) and str(path.relative_to(root)) == name
                and path.is_file() and path.stat().st_nlink == 1 and digest(path.read_bytes()) == value,
                "manual_reference_drift: "+name)
    require(doc["references"] and all(doc["references"].get(v["source"]) == v["sha256"] for v in versions),
            "manual_references_missing")
    require(type(doc.get("checks")) is list and type(doc.get("failures")) is list, "manual_obligations_missing")
    for obligation in doc["checks"] + doc["failures"]:
        require(obligation["parent"] in doc["criteria"]
                and journal.filled(obligation["expected"],obligation["entry"],obligation["input"])
                and obligation["source"] in doc["references"], "manual_obligation_mismatch")
    dest = board.batch(root, sid)
    require(inventory(dest, ("manual",)) == doc["files"], "manual_original_drift")
    return doc


def preview(root, sid, lines, rows, actor):
    require(sid in rows and re.fullmatch(r"[\w.@+-]+", actor or ""), "manual_actor_required")
    line, row = rows[sid]
    dest = board.batch(root, sid)
    require(not pending(root), "manual_recovery_required")
    require(row[3] == "doing" and not (dest/"manual").exists()
            and not (dest/"start.json").exists(), "manual_open_required")
    board.manual(dest, row)
    host = ledger(root)
    doc = sources(root, sid, row, actor, host)
    changes.check_index(root)
    baseline = changes.baseline(root)
    require(baseline["head"], "initial_baseline_required")
    return dict(id=sid, actor=actor, epoch=epoch(root, host), source=pin(doc),
                original=doc["versions"][0], versions=doc["versions"], current=row.copy(),
                row_bytes=(root/changes.SESSION).read_bytes().splitlines(keepends=True)[line].hex(),
                table=digest((root/changes.SESSION).read_bytes()), baseline=baseline,
                proposed=dict(criteria=doc["criteria"], checks=doc["checks"], failures=doc["failures"], subject=doc["subject"], historical_start=None,
                              historical_actor=None, prior_unclaimed=baseline["existing"]))


def approval(host, token, actor):
    proof = host.get("approvals", {}).get(token)
    require(proof and proof["operation"] == "continue" and proof["receiver"] == actor
            and proof["approved"] is True, "manual_approval_required")
    independent(proof, [actor])
    return pin(proof)


def read(root, sid, row):
    folder = safe(board.batch(root, sid), "manual")
    file = safe(folder, "accession.json")
    rec = load(file)
    recovery_index(folder, rec)
    old = rec["preview"]
    host = ledger(root)
    doc = sources(root, sid, old["current"], old["actor"], host)
    require(set(rec["route"]["work"]) == {"research"} and rec["plan"].get("case_tracking") is True
            and rec["plan"]["counterexample"] == doc["counterexample"] and rec["plan"]["level"] == "local"
            and rec["checks"] == doc["checks"] and rec["failures"] == doc["failures"]
            and rec["plan"]["source"] == doc["origin"] and rec["plan"]["predecessor"] is None
            and rec["protocol"] == "proportional" and rec["contract"] is None, "manual_contract_drift")
    require(rec["id"] == sid == old["id"] and rec["builder"] == old["actor"]
            and rec["origin_kind"] == "manual" and rec["historical_start"] is None
            and file.read_bytes() == encoded(rec) and rec["baseline"] == old["baseline"]
            and row[:3] == old["current"][:3] and row[5] == old["current"][5]
            and row[3] in ("doing","done") and row[4] == board.label("接续记录",sid,"manual/README")
            and rec["track"] == row[1] and rec["goal"] == doc["goal"]
            and rec["plan"]["criteria"] == doc["criteria"] and rec["route"]["high"]
            and rec["route"]["work"] == ["research"] and not rec["scope"]
            and old["source"] == pin(doc) and rec["approval"] == approval(host, pin(old), rec["builder"]),
            "manual_binding_mismatch")
    require(safe(folder,"original/row.txt").read_bytes().hex() == old["row_bytes"]
            and safe(folder,"original/README.md").read_bytes() == (folder.parent/"README.md").read_bytes()
            and safe(folder,"original/source.json").read_bytes() == encoded(doc), "manual_archive_drift")
    return folder, rec


def current(root, rec, transaction=False):
    host = ledger(root)
    require(rec["preview"]["epoch"] == epoch(root, host), "manual_review_stale")
    changes.check_index(root)
    actual = changes.baseline(root)
    if transaction:
        actual["existing"].pop(TX+"/intent.json", None)
    require(actual == rec["baseline"], "manual_candidate_drift")
    return host


def receipt(root, rec, state):
    index = recovery_index(safe(board.batch(root, rec["id"]), "manual"), rec)
    return pin([rec, state["head"], rec["preview"]["proposed"]["subject"],
                rec["preview"]["epoch"], index])


def close(root, rec, state, *, historical=False):
    require(all(v["status"] == "passed" for v in state["items"].values()), "manual_incomplete")
    host = ledger(root) if historical else current(root, rec)
    token = receipt(root, rec, state)
    review = host.get("acceptance", {}).get(token)
    require(review and review["verified"] is True and review["subject"] == rec["preview"]["proposed"]["subject"]
            and review["items"] == sorted(state["items"]) and not review["unresolved"]
            and review["evidence"].strip(), "manual_acceptance_required")
    independent(review, [rec["builder"]]+[e["owner"] for e in state["events"]])
    return pin(review)


def begin(root, source, shared, identities, args):
    from . import lifecycle, history
    lines, rows, _ = board.read(root, shared, source)
    sid, actor = args.id, args.actor
    data = preview(root, sid, lines, rows, actor)
    token = pin(data)
    if args.preview:
        require(data == preview(root, sid, lines, rows, actor), "manual_preview_changed")
        return dict(status="ready_for_review", preview_id=token, **data, may_publish=False)
    require(args.apply == token, "manual_preview_changed")
    host = ledger(root)
    proof = approval(host, token, actor)
    doc = host["manual"][sid]
    route = routing.route(root, source, shared, ["research"], doc["goal"], True, criteria=doc["criteria"])
    require(route["work"] == ["research"], "manual_specialist_scope_required")
    route["skill_sources"] = {k:identities[k] for k in route["skills"]}
    route["clauses"] = orchestration.clauses(route, shared)
    route["source_snapshot"] = identities
    plan = dict(version=1, case_tracking=True, stage=None, level="local", source=doc["origin"],
                counterexample=doc["counterexample"], criteria=doc["criteria"], predecessor=None)
    rec = dict(id=sid, track=data["current"][1], goal=doc["goal"], accept="\n".join(doc["criteria"]),
               builder=actor, scope=[], contract=None, protocol="proportional", route=route,
               baseline=data["baseline"], rules=lifecycle.rule_hash(source), plan=plan,
               policy=history.policy(root), verifier=history.verifier(source),
               origin_kind="manual", checks=doc["checks"], failures=doc["failures"], preview=data, historical_start=None, continued_at=board.now(), approval=proof)
    dest = board.batch(root,sid)
    from . import scope
    if scope.host(root,sid)[0] or scope.signal(doc["goal"], doc["origin"], *doc["criteria"]):
        scope.initialize(root,rec,journal.scope(rec))
        if rec["intent"]["revision"]:
            rec["display_version"] = 1
        scope.stamp(root,rec)
    state = journal.read(dest, rec)
    pages = journal.pages(rec, state)
    pages.update({INDEX: encoded({}), "accession.json": encoded(rec), "original/row.txt": bytes.fromhex(data["row_bytes"]),
                  "original/README.md": (dest/"README.md").read_bytes(), "original/source.json":encoded(doc)})
    require(data == preview(root, sid, lines, rows, actor)
            and proof == approval(ledger(root), token, actor), "manual_preview_changed")
    rows[sid][1][4] = board.label("接续记录",sid,"manual/README")
    publish(root, lines, rows, rec, state, pages)
    return dict(id=sid, current_scope=journal.display(rec, state, state.get("boundary")),
                status="continued", continued_at=rec["continued_at"], actor=actor,
                historical_start=None, pending=state["pending"], prior_unclaimed=data["baseline"]["existing"],
                may_publish=False)


def _bytes(path):
    if not path.exists():
        return None
    require(path.is_file() and path.stat().st_nlink == 1, "unsafe_transaction_target")
    return path.read_bytes().hex()


def _sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _put(path, value):
    if value is None:
        path.unlink()
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        write(path, bytes.fromhex(value))
        _sync(path)
    _sync(path.parent)


def publish(root, lines, rows, rec, state, files, done=False):
    sid = rec["id"]
    i, row = rows[sid]
    table = safe(root, changes.SESSION)
    original = table.read_bytes()
    require(original.decode().splitlines() == lines, "manual_table_changed")
    row[3] = "done" if done else "doing"
    row[6] = journal.next_cell(rec,state,done)
    row[7] = journal.pointer(rec, state, done)
    raw = original.splitlines(keepends=True)
    raw[i] = ("| "+" | ".join(row)+" |\n").encode()
    prefix = changes.BATCH+"Goal-"+sid+"/manual/"
    ops = []
    for name, value in files.items():
        before = _bytes(safe(root, prefix+name))
        require(before is None or name in journal.PAGES, "manual_destination_exists")
        ops.append([prefix+name, before, value.hex()])
    ops.append([changes.SESSION, original.hex(), b"".join(raw).hex()])
    host = current(root, rec)
    require(rec["approval"] == approval(host, pin(rec["preview"]), rec["builder"]), "approval_changed")
    sources(root,sid,rec["preview"]["current"],rec["builder"],host)
    previous = {} if INDEX in files else recovery_index(safe(root, prefix), rec)
    tx = safe(root, TX)
    tx.mkdir()
    intent = dict(task=sid, ops=ops, previous=previous, epoch=rec["preview"]["epoch"], source=pin(host["manual"][sid]),
                  approval=rec["approval"], preview=pin(rec["preview"]), actor=rec["builder"])
    if "boundary" in state:
        from . import scope
        intent["authority"]=pin(scope.host(root,sid)[0])
    _put(tx/"intent.json", encoded(intent).hex())
    _sync(tx.parent)
    for name, before, after in ops:
        target = safe(root, name)
        require(_bytes(target) == before, "manual_write_conflict")
        _put(target, after)
    require(all(_bytes(safe(root,n)) == a for n,_,a in ops), "manual_readback_failed")
    from . import lifecycle
    folder, stored = read(root, sid, row)
    lifecycle.verify_pages(folder, stored, row)
    current(root, stored, transaction=True)
    if "authority" in intent:
        require(not scope.live(root,folder,rec,state).get("projection_changed"),"scope_changed_during_write")
        require(intent["authority"]==pin(scope.host(root,sid)[0]),"scope_authorization_changed")
    require(host == ledger(root), "manual_authorization_changed")
    _put(tx/"committed", pin(intent).encode().hex())
    # 清理最后一步之前始终保有完整提交后像。残留见证本身也阻断新操作。
    witness = safe(root, WITNESS)
    require(not witness.exists(), "manual_recovery_required")
    _put(witness, encoded(intent).hex())
    for name in ("intent.json","committed"):
        (tx/name).unlink()
    tx.rmdir()
    _sync(tx.parent)
    witness.unlink()
    _sync(tx.parent)


def recover(root, args):
    tx = safe(root, TX)
    witness = safe(root, WITNESS)
    file = safe(tx, "intent.json")
    intent = load(witness if witness.exists() else file)
    require(not tx.exists() or set(p.name for p in tx.iterdir()) <= {"intent.json", "committed"},
            "manual_recovery_conflict")
    require(not file.exists() or _bytes(file) == encoded(intent).hex(), "manual_recovery_conflict")
    sid = intent["task"]
    token = pin(intent)
    host = ledger(root)
    require(args.id == sid and re.fullmatch(r"S-[0-9]{3,}", sid)
            and args.recover == token and host.get("recover", {}).get(token) == args.actor
            and journal.filled(args.actor) and intent["epoch"] == epoch(root, host), "recovery_not_authorized")
    require(intent["source"] == pin(host["manual"][sid]) and
            intent["approval"] == approval(host,intent["preview"],intent["actor"]),
            "manual_recovery_source_changed")
    if "authority" in intent:
        from . import scope
        require(intent["authority"]==pin(scope.host(root,sid)[0]),"scope_authorization_changed")
    ops = intent["ops"]
    prefix = changes.BATCH+"Goal-"+sid+"/manual/"
    require(ops and ops[-1][0] == changes.SESSION and len({n for n,_,_ in ops}) == len(ops),
            "manual_recovery_invalid")
    committed = safe(tx, "committed")
    if committed.exists():
        require(_bytes(committed) == token.encode().hex(), "manual_commit_drift")
    saved = witness.exists() or committed.exists()
    prior = intent["previous"]
    index = safe(root, prefix + INDEX)
    updated = encoded({**prior, token: saved}).hex()
    for name, before, after in ops:
        path = safe(root, name)
        require(str(path.relative_to(root)) == name and (name == changes.SESSION or name.startswith(prefix)),
                "manual_recovery_conflict")
        # 上次恢复若只写完索引，重试仅接受同一授权事务的精确后像。
        if path == index and saved and _bytes(index) == updated:
            continue
        require(_bytes(path) in ((after,) if saved else (before, after)), "manual_recovery_conflict")
    if witness.exists():
        require(_bytes(witness) == encoded(intent).hex(), "manual_commit_drift")
        tx.mkdir(exist_ok=True)
        if not file.exists():
            _put(file, encoded(intent).hex())
        if not committed.exists():
            _put(committed, token.encode().hex())
        _sync(tx.parent)
        witness.unlink()
        _sync(tx.parent)
    if not saved:
        for name, before, after in reversed(ops):
            path = safe(root, name)
            if _bytes(path) != before:
                require(_bytes(path) == after, "manual_recovery_conflict")
                _put(path, before)
        folder = safe(board.batch(root,sid),"manual")
        for sub in ("original","events",""):
            path = folder/sub
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()
    # 在办接续已有专属证据目录。恢复归档不能成为新的产品改动，
    # 更不能修改尚未接续的原目录或已经封存的完成凭据。
    active = (safe(root, prefix+"accession.json").is_file()
              and not safe(root, prefix+"completion.json").exists())
    name = (prefix if active else "Dashboard/") + ".recovered-" + token
    archive = safe(root, name)
    require(not archive.exists(), "recovery_archive_exists")
    if active:
        require(_bytes(index) in (encoded(prior).hex(), updated), "manual_recovery_index_drift")
        _put(index, updated)
    tx.rename(archive)
    _sync(archive.parent)
    _sync(tx.parent)
    return dict(status="recovered", transaction=token, archive=name,
                next=f"按原号 resume --id {sid} 重核当前要求和阻断，恢复事务本身不代表交付。",
                archive_pending=not active, may_publish=False)
