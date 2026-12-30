"""普通任务先固定原件、事件、投影和主表的预期字节，再统一写入并复核。"""
import re
from . import board, changes, journal, scope
from .common import encoded, load, require, safe
from .manual_continuation import _bytes, _put, _sync
from .verification import pin

TX = "Dashboard/.scope-transaction"
WITNESS = TX + ".committed"


def pending(root):
    return safe(root,TX).exists() or safe(root,WITNESS).exists()


def _before_close(state):
    # 仅完成件携带的新版显示标志不属于收尾前的旧页。
    return {k: v for k, v in state.items() if k != "display_version"}


def _cells(rec, state, done):
    pointer = journal.pointer(rec, state, done)
    return [
        "done" if done else "doing", rec["deliverable"], journal.criteria(rec, pointer),
        journal.next_cell(rec, state, done), pointer]


def _row(rec, state, done):
    cells = rec["registration"]["row"][:3] + _cells(rec, state, done)
    return ("| " + " | ".join(cells) + " |\n").encode()


def closing_images(root, rec, state, final, intent=None):
    """由登记和事件重建本号收尾。禁止从磁盘事务或收件方自报路径推导豁免。"""
    if not final or "handoff" not in rec.get("controls", {}).get("modules", []):
        return None
    dest = board.batch(root, rec["id"])
    prior = board.project_pages(dest, rec, _before_close(state), collect=True)
    pages = board.project_pages(dest, rec, state, final, collect=True)
    images = {str((dest / name).relative_to(root)): (prior[name], raw)
              for name, raw in pages.items()}
    images[str((dest / "completion.json").relative_to(root))] = (None, encoded(final))
    # 仅替换这一整行。其余行、空白、换行均参与原收件摘要核对。
    table = safe(root, changes.SESSION).read_bytes()
    done = _row(rec, state, True)
    lines = table.splitlines(keepends=True)
    require(lines.count(done) == 1, "scope_table_changed")
    lines[lines.index(done)] = _row(rec, _before_close(state), False)
    images[changes.SESSION] = (b"".join(lines), table)
    if intent is not None:
        images[TX + "/intent.json"] = (None, encoded(intent))
    return images


def publish(root,lines,rows,rec,state,extra,final=None):
    from . import lifecycle
    sid = rec["id"]
    dest = board.batch(root,sid)
    i,row = rows[sid]
    original = safe(root,changes.SESSION).read_bytes()
    require(original.decode().splitlines()==lines, "scope_table_changed")
    row[3:] = _cells(rec, state, bool(final))
    raw = original.splitlines(keepends=True)
    handoff = final and "handoff" in rec.get("controls", {}).get("modules", [])
    if handoff:
        require(raw[i] == _row(rec, _before_close(state), False), "scope_write_conflict")
        prior = board.project_pages(dest, rec, _before_close(state), collect=True)
    raw[i] = ("| "+" | ".join(row)+" |\n").encode()
    pages = board.project_pages(dest,rec,state,final,collect=True)
    ops = []
    for name, value in {**extra,**pages}.items():
        path = safe(dest,name)
        before = _bytes(path)
        require(before is None or name in pages,"scope_destination_exists")
        if handoff and name in pages:
            require(before == prior[name].hex(), "scope_write_conflict")
        ops.append([str(path.relative_to(root)),before,value.hex()])
    ops.append([changes.SESSION,original.hex(),b"".join(raw).hex()])
    tx = safe(root,TX)
    intent = dict(task=sid,ops=ops,tree=scope.tree_id(root),policy=scope.policy(root),
                  authority=pin(scope.host(root,sid)[0]))
    if state["events"] and "revision" in state["events"][-1] and final is None:
        current = journal.read(dest, rec)
        require(current["head"] == state["events"][-1]["previous"],
                "scope_changed_during_write: 事件头变化，执行者须重新接手")
        live = scope.live(root, dest, rec, state)
        require(not live.get("projection_changed") and live["source_status"] == ["verified"],
                "scope_authorization_changed: 执行者须重新核实本任务范围、来源和有效期")
    tx.mkdir()
    _put(tx/"intent.json",encoded(intent).hex())
    _sync(tx.parent)
    for name,before,after in ops:
        path=safe(root,name)
        require(_bytes(path)==before,"scope_write_conflict")
        if handoff and before is not None:
            require(not path.stat().st_mode & 0o111, "scope_write_conflict")
        _put(path,after)
    require(all(_bytes(safe(root,n))==a for n,_,a in ops),"scope_readback_failed")
    folder,stored = lifecycle.record_for(root,sid,row)
    lifecycle.verify_pages(folder,stored,row,intent=intent)
    require(not scope.live(root,dest,rec,state).get("projection_changed"),"scope_changed_during_write")
    require(intent["authority"]==pin(scope.host(root,sid)[0]) and intent["policy"]==scope.policy(root),
            "scope_authorization_changed")
    # 清理时也必须能重建整个事务，不能只剩不可回放的摘要。
    witness=safe(root,WITNESS)
    require(not witness.exists(),"scope_recovery_required")
    require(_bytes(safe(tx,"intent.json")) == encoded(intent).hex()
            and {p.name for p in tx.iterdir()} == {"intent.json"}
            and all(_bytes(safe(root,n)) == a for n,_,a in ops), "scope_readback_failed")
    _put(witness,encoded(intent).hex())
    _put(tx/"committed",pin(intent).encode().hex())
    for name in ("intent.json","committed"):
        (tx/name).unlink()
    tx.rmdir()
    _sync(tx.parent)
    witness.unlink()
    _sync(tx.parent)


def recover(root,token):
    tx=safe(root,TX)
    witness=safe(root,WITNESS)
    file=safe(tx,"intent.json")
    intent=load(witness if witness.exists() else file)
    require(not tx.exists() or set(p.name for p in tx.iterdir()) <= {"intent.json","committed"},
            "scope_recovery_conflict")
    require(not file.exists() or _bytes(file)==encoded(intent).hex(),"scope_recovery_conflict")
    sid=intent["task"]
    require(pin(intent)==token and scope.tree_id(root)==intent["tree"] and
            scope.policy(root)==intent["policy"] and pin(scope.host(root,sid)[0])==intent["authority"],
            "scope_recovery_changed")
    folder=board.batch(root,sid)
    ops=intent["ops"]
    require(ops and ops[-1][0]==changes.SESSION and len(set(n for n,_,_ in ops))==len(ops),
            "scope_recovery_invalid")
    for name,before,after in ops:
        path=safe(root,name)
        require((name==changes.SESSION or re.fullmatch(
            r"(?:start|completion|events/[0-9]{6})\.json|(?:Progress|Goal|Execution|Closeout)\.md",
            str(path.relative_to(folder)))) and _bytes(path) in (before,after),"scope_recovery_conflict")
    marker=safe(tx,"committed")
    if witness.exists():
        require(_bytes(witness)==encoded(intent).hex() and
                all(_bytes(safe(root,n))==a for n,_,a in ops),"scope_commit_drift")
        require(not marker.exists() or _bytes(marker)==token.encode().hex(),"scope_commit_drift")
    else:
        require(not marker.exists(),"scope_witness_missing")
        for name,before,after in reversed(ops):
            path=safe(root,name)
            if _bytes(path)!=before:
                require(_bytes(path)==after,"scope_recovery_conflict")
                _put(path,before)
    active=(folder/"start.json").is_file() and not (folder/"completion.json").exists()
    # 收件仍绑定原工作树。恢复档案由保管方另行核实移交，不自动忽略新增文件。
    handoff = active and "handoff" in load(safe(folder,"start.json")).get("controls",{}).get("modules",[])
    archive=safe(folder if active else root/"Dashboard","recovery-"+token)
    if archive.exists():
        require(witness.exists() and not tx.exists() and
                _bytes(safe(archive,"intent.json"))==encoded(intent).hex() and
                _bytes(safe(archive,"committed"))==token.encode().hex(),"scope_recovery_exists")
    else:
        if witness.exists():
            tx.mkdir(exist_ok=True)
            if not file.exists():
                _put(file,encoded(intent).hex())
            if not marker.exists():
                _put(marker,token.encode().hex())
        tx.rename(archive)
    _sync(archive.parent)
    _sync(tx.parent)
    if witness.exists():
        witness.unlink()
        _sync(tx.parent)
    return dict(status="recovered",transaction=token,archive=str(archive.relative_to(root)),
                next=f"按原号 resume --id {sid} 重核当前要求和阻断，恢复事务本身不代表交付。",
                archive_pending=not active or handoff,may_publish=False)
