"""普通任务先固定原件、事件、投影和主表的预期字节，再统一写入并复核。"""
import re
from . import board, changes, journal, scope
from .common import encoded, load, require, safe
from .manual_continuation import _bytes, _put, _sync
from .verification import pin

TX = "Dashboard/.scope-transaction"


def publish(root,lines,rows,rec,state,extra,final=None):
    from . import lifecycle
    sid = rec["id"]
    dest = board.batch(root,sid)
    i,row = rows[sid]
    original = safe(root,changes.SESSION).read_bytes()
    require(original.decode().splitlines()==lines, "scope_table_changed")
    row[3:] = ["done" if final else "doing", rec["deliverable"], board.criteria(rec),
               journal.next_cell(rec,state,bool(final)), journal.pointer(rec,state,bool(final))]
    raw = original.splitlines(keepends=True)
    raw[i] = ("| "+" | ".join(row)+" |\n").encode()
    pages = board.project_pages(dest,rec,state,final,collect=True)
    ops = []
    for name, value in {**extra,**pages}.items():
        path = safe(dest,name)
        before = _bytes(path)
        require(before is None or name in pages,"scope_destination_exists")
        ops.append([str(path.relative_to(root)),before,value.hex()])
    ops.append([changes.SESSION,original.hex(),b"".join(raw).hex()])
    tx = safe(root,TX)
    intent = dict(task=sid,ops=ops,tree=scope.tree_id(root),policy=scope.policy(root),
                  authority=pin(scope.host(root,sid)[0]))
    tx.mkdir()
    _put(tx/"intent.json",encoded(intent).hex())
    _sync(tx.parent)
    for name,before,after in ops:
        path=safe(root,name)
        require(_bytes(path)==before,"scope_write_conflict")
        _put(path,after)
    require(all(_bytes(safe(root,n))==a for n,_,a in ops),"scope_readback_failed")
    folder,stored = lifecycle.record_for(root,sid,row)
    lifecycle.verify_pages(folder,stored,row)
    require(not scope.live(root,dest,rec,state).get("projection_changed"),"scope_changed_during_write")
    require(intent["authority"]==pin(scope.host(root,sid)[0]) and intent["policy"]==scope.policy(root),
            "scope_authorization_changed")
    _put(tx/"committed",pin(intent).encode().hex())
    for name in ("intent.json","committed"):
        (tx/name).unlink()
    tx.rmdir()
    _sync(tx.parent)


def recover(root,token):
    tx=safe(root,TX)
    intent=load(safe(tx,"intent.json"))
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
    if marker.exists():
        require(marker.read_text()==token and all(_bytes(safe(root,n))==a for n,_,a in ops),"scope_commit_drift")
    else:
        for name,before,after in reversed(ops):
            path=safe(root,name)
            if _bytes(path)!=before:
                require(_bytes(path)==after,"scope_recovery_conflict")
                _put(path,before)
    active=(folder/"start.json").is_file() and not (folder/"completion.json").exists()
    archive=safe(folder if active else root/"Dashboard","recovery-"+token)
    require(not archive.exists(),"scope_recovery_exists")
    tx.rename(archive)
    _sync(archive.parent)
    _sync(tx.parent)
    return dict(status="recovered",transaction=token,archive=str(archive.relative_to(root)),
                archive_pending=not active,may_publish=False)
