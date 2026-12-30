"""人工在办只追加接续原件。原始开工时间和旧改动归属不能由本次操作推定。"""
import html
import os
import re
from . import board, changes, journal, routing, orchestration
from .common import digest, encoded, load, require, safe, write
from .verification import pin, inventory, epoch

TX = "Dashboard/.manual-transaction"
WITNESS = TX + ".committed"
INDEX = "recovery.json"
# 状态决定和范围同步分别由专属检查器核对，不属于接手前的人工原件。
LIVE = ("manual", "status-decisions", "scope.json")


def preview_binding(record):
    return record["preview_binding"] if record.get("local_continuation") else record["approval"]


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
                and intent.get("preview_binding", intent.get("approval")) == preview_binding(rec)
                and intent["preview"] == pin(rec["preview"])
                and inventory(archive) == files, "manual_recovery_archive_drift")
    return expected


def local_source(root, sid, row):
    """当前登记只代表接手时可见的要求，不推定历史版本、开工时间或执行人。"""
    dest = board.batch(root, sid)
    files = inventory(dest, LIVE)
    refs = {str((dest / name).relative_to(root)): value[2:] for name, value in files.items()}
    readme = str((dest / "README.md").relative_to(root))
    require(readme in refs and (dest / "README.md").read_text(encoding="utf-8").strip(),
            "manual_source_missing: " + sid)
    handoff = safe(dest, "handoff.json")
    more = load(handoff) if handoff.exists() else {}
    require(isinstance(more, dict), "manual_handoff_invalid")
    require((len(row[2]) < 100 or more.get("goal")) and (len(row[5]) < 150 or more.get("criteria")),
            "manual_summary_incomplete: 请从原件核对被截短的目标和验收项")
    return dict(task=sid, goal=more.get("goal", html.unescape(row[2])), criteria=more.get("criteria", [html.unescape(row[5])]),
                origin="原任务八列登记及同号原件", references=refs, files=files,
                handoff=row[6] or "见原登记", subject=row[2],
                counterexample=more.get("counterexample", "原登记与原件不一致或缺项时不能报告通过"),
                versions=[dict(row=row.copy(), source=readme, sha256=refs[readme])],
                checks=more.get("checks", []), failures=more.get("failures", []))


def sources(root, sid, row, doc=None):
    if doc is None:
        doc = local_source(root, sid, row)
    require(doc["task"] == sid, "manual_source_missing: " + sid)
    versions = doc["versions"]
    require(len(versions) >= 1 and versions[-1]["row"] == row
            and row[3] == "doing" and row[4].endswith("/Goal-"+sid+"/README.md)")
            and isinstance(doc["criteria"], list) and all(journal.filled(v) for v in doc["criteria"]) and doc["criteria"]
            and board.cell(doc["goal"])[:100] == row[2]
            and board.cell(" ".join(doc["criteria"]))[:150] == row[5]
            and journal.filled(doc["handoff"], doc["counterexample"], doc["subject"]),
            "manual_source_mismatch")
    for item in versions:
        prior = item["row"]
        require(len(prior) == 8 and prior[:3] == row[:3] and prior[4:6] == row[4:6]
                and prior[3] in ("todo", "doing") and journal.filled(item["source"])
                and re.fullmatch("[a-f0-9]{64}", item["sha256"]), "manual_history_mismatch")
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
    skip = tuple(name for name in LIVE if name not in doc["files"])
    require(inventory(dest, skip) == doc["files"], "manual_original_drift")
    return doc


def preview(root, sid, lines, rows, actor):
    require(sid in rows and re.fullmatch(r"[\w.@+-]+", actor or ""), "manual_actor_required")
    line, row = rows[sid]
    dest = board.batch(root, sid)
    require(not pending(root), "manual_recovery_required")
    require(row[3] == "doing" and not (dest/"manual").exists()
            and not (dest/"start.json").exists(), "manual_open_required")
    board.manual(dest, row)
    doc = sources(root, sid, row)
    changes.check_index(root)
    baseline = changes.baseline(root)
    require(baseline["head"], "initial_baseline_required")
    return dict(id=sid, actor=actor, epoch=epoch(root), source=pin(doc),
                original=doc["versions"][0], versions=doc["versions"], current=row.copy(),
                row_bytes=(root/changes.SESSION).read_bytes().splitlines(keepends=True)[line].hex(),
                table=digest((root/changes.SESSION).read_bytes()), baseline=baseline,
                proposed=dict(criteria=doc["criteria"], checks=doc["checks"], failures=doc["failures"], subject=doc["subject"], historical_start=None,
                              historical_actor=None, prior_unclaimed=baseline["existing"]))


def binding(token, actor):
    # 仅用于识别同一次预览，不是批准或独验。
    return pin(["local-preview", token, actor])


def source_document(root, rec):
    sid = rec["id"]
    if rec.get("local_continuation"):
        doc = sources(root, sid, rec["preview"]["current"])
        require(preview_binding(rec) == binding(pin(rec["preview"]), rec["builder"]), "manual_binding_mismatch")
    else:
        file = safe(board.batch(root, sid), "manual/original/source.json")
        doc = sources(root, sid, rec["preview"]["current"], load(file))
    require(rec["preview"]["source"] == pin(doc), "manual_original_drift")
    return doc


def read(root, sid, row):
    folder = safe(board.batch(root, sid), "manual")
    file = safe(folder, "accession.json")
    rec = load(file)
    recovery_index(folder, rec)
    old = rec["preview"]
    require(rec["id"] == sid, "manual_binding_mismatch")
    doc = source_document(root, rec)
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
            and old["source"] == pin(doc),
            "manual_binding_mismatch")
    require(safe(folder,"original/row.txt").read_bytes().hex() == old["row_bytes"]
            and safe(folder,"original/README.md").read_bytes() == (folder.parent/"README.md").read_bytes()
            and safe(folder,"original/source.json").read_bytes() == encoded(doc), "manual_archive_drift")
    return folder, rec


def current(root, rec, transaction=False):
    if rec.get("local_continuation"):
        require(rec["preview"]["epoch"] == epoch(root), "manual_review_stale")
    changes.check_index(root)
    actual = changes.baseline(root)
    if transaction:
        actual["existing"].pop(TX+"/intent.json", None)
    require(actual == rec["baseline"], "manual_candidate_drift")
    return source_document(root, rec)


def receipt(root, rec, state):
    index = recovery_index(safe(board.batch(root, rec["id"]), "manual"), rec)
    return pin([rec, state["head"], rec["preview"]["proposed"]["subject"],
                rec["preview"]["epoch"], index])


def close(root, rec, state, *, historical=False):
    require(all(v["status"] == "passed" for v in state["items"].values()), "manual_incomplete")
    if not historical:
        current(root, rec)
    elif not rec.get("local_continuation"):
        # 旧结项保留原摘要，仅核本地原件，不重签历史意见。
        final = load(safe(board.batch(root, rec["id"]), "manual/completion.json"))
        require(re.fullmatch("[a-f0-9]{64}", final["acceptance"]), "manual_archive_drift")
        return final["acceptance"]
    return receipt(root, rec, state)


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
    preview_id = binding(token, actor)
    doc = sources(root, sid, data["current"])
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
               policy=history.policy(root), assessment_binding=1, verifier=history.verifier(source),
               origin_kind="manual", local_continuation=True, checks=doc["checks"], failures=doc["failures"], preview=data, historical_start=None, continued_at=board.now(), preview_binding=preview_id)
    dest = board.batch(root,sid)
    from . import scope
    scope.initialize(root,rec,journal.scope(rec))
    if rec["intent"]["revision"]:
        rec["display_version"] = 1
    scope.stamp(root,rec)
    state = journal.read(dest, rec)
    pages = journal.pages(rec, state)
    pages.update({INDEX: encoded({}), "accession.json": encoded(rec), "original/row.txt": bytes.fromhex(data["row_bytes"]),
                  "original/README.md": (dest/"README.md").read_bytes(), "original/source.json":encoded(doc)})
    require(data == preview(root, sid, lines, rows, actor)
            and pin(doc) == data["source"], "manual_preview_changed")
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
    doc = current(root, rec)
    previous = {} if INDEX in files else recovery_index(safe(root, prefix), rec)
    tx = safe(root, TX)
    tx.mkdir()
    intent = dict(task=sid, ops=ops, previous=previous, epoch=rec["preview"]["epoch"], source=pin(doc),
                  preview_binding=preview_binding(rec), preview=pin(rec["preview"]), actor=rec["builder"])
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
    require(doc == source_document(root, stored), "manual_original_drift")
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
    require(args.id == sid and re.fullmatch(r"S-[0-9]{3,}", sid)
            and args.recover == token and journal.filled(args.actor), "manual_recovery_mismatch")
    prefix = changes.BATCH+"Goal-"+sid+"/manual/"
    accession = safe(root, prefix+"accession.json")
    if accession.exists():
        require(all(_bytes(accession) in (before, after) for name, before, after in intent["ops"]
                    if name == prefix+"accession.json"), "manual_recovery_conflict")
        rec = load(accession)
    else:
        import json
        image = next((after for name, _, after in intent["ops"] if name == prefix+"accession.json"), None)
        require(image, "manual_recovery_original_missing")
        rec = json.loads(bytes.fromhex(image))
    require(rec["id"] == sid and intent["preview"] == pin(rec["preview"])
            and intent["source"] == pin(source_document(root, rec)) and intent["actor"] == rec["builder"]
            and intent.get("preview_binding", intent.get("approval")) == preview_binding(rec) and intent["epoch"] == rec["preview"]["epoch"],
            "manual_recovery_source_changed")
    if "authority" in intent:
        from . import scope
        require(intent["authority"]==pin(scope.host(root,sid)[0]),"scope_authorization_changed")
    ops = intent["ops"]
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
