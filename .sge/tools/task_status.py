"""用户决定只改变任务状态，不替代技术验收或外部操作授权。"""
from . import board
from .common import digest, encoded, load, require, safe, write

LABEL = {"paused": "已暂停", "cancelled": "已取消", "closed": "用户决定结束",
         "doing": "用户决定重开，原完成记录保留", "todo": "恢复待办", "done": "恢复原完成记录"}


def folder(project, sid):
    return safe(board.batch(project, sid), "status-decisions")


def project_row(event):
    original = event["original"]
    state = event["state"]
    if state == original[3]:
        return original
    next_step = {"todo": "保留原开工记录，执行时恢复 doing", "paused": "等待用户决定恢复", "doing": "原验收记录只读，新增工作另行登记"}
    return original[:3] + [state] + original[4:6] + [
        next_step.get(state, "停止执行，保留原件"),
        LABEL[state] + " · " + board.cell(event["reason"]) +
        " · 未新增技术验收 <!-- " + digest(encoded(event)) + " -->"]


def history(project, row):
    sid = row[0]
    path = folder(project, sid)
    events = []
    if path.exists():
        previous = None
        for n, file in enumerate(sorted(path.iterdir()), 1):
            require(file.name == f"{n:06d}.json" and file.is_file() and not file.is_symlink(),
                    "status_sequence_changed: "+sid)
            event = load(file)
            require(event["id"] == sid and event["original"][0] == sid and event["before"][0] == sid
                    and event["previous"] == previous and event["state"] in LABEL
                    and event["source"].strip() and event["reason"].strip() and event["time"]
                    and file.read_bytes() == encoded(event), "status_history_changed: "+sid)
            previous = digest(encoded(event))
            events.append(event)
        require(events, "empty_status_history: "+sid)
        last = events[-1]
        if last["state"] != last["original"][3]:
            require(row == project_row(last), "status_row_drift: "+sid)
    return events


def changed(project, row):
    return bool(history(project, row))


def selected(project, row):
    events = history(project, row)
    if events and events[-1]["state"] != events[-1]["original"][3]:
        return events[-1]
    require(row[3] not in {"paused", "closed"}, "status_decision_missing: "+row[0])
    return None


def summary(project, row):
    decision = selected(project, row)
    require(decision, "status_decision_missing")
    data = dict(state=row[3], status=row[3], next=row[6], notes=row[7],
                decision=decision, current="user_decision", history="preserved",
                technical_pass=False, may_publish=False, global_verified=False, pending=None)
    # 旧证可读则列出未完成项，无法回放时明确未知，不把缺证改成成功。
    try:
        from . import lifecycle, journal
        dest, rec = lifecycle.record_for(project,row[0],decision["original"])
        data["machine_started"] = not rec.get("manual",False)
        if rec.get("plan"):
            state = journal.read(dest,rec)
            data["pending"] = state["pending"]
            data["event_head"] = state["head"]
            data["stage"] = rec["plan"].get("stage")
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        data.update(history="unknown",history_warning=str(exc))
    return data


def readback(project, row, command):
    require(command=="resume", "inactive_task: 用户决定已生效，执行前须先核对状态")
    result = summary(project,row)
    result.update(id=row[0],status="readback_only",goal=row[2],accept=row[5],
                  batch=str(board.batch(project,row[0]).relative_to(project)))
    return result


def decide(project, skills, source, lines, index, row, args):
    sid = row[0]
    from .journal import filled
    require(filled(args.source,args.reason), "status_source_and_reason_required")
    events = history(project,row)
    original = events[-1]["original"] if selected(project,row) else row
    if original[3] == "cancelled":
        original = board.manual(board.batch(project,sid),row)["row"]
    state = getattr(args,"state","cancelled")
    if state == "done" and original[3] != "done":
        state = "closed"
    require(state != row[3], "status_unchanged")
    require(state != "doing" or original[3] != "todo", "use_start_for_todo")
    event = dict(id=sid, before=row, original=original, state=state, time=board.now(),
                 reason=args.reason.strip(), source=args.source.strip(),
                 previous=digest(encoded(events[-1])) if events else None)
    path = folder(project,sid)
    path.mkdir(exist_ok=True)
    file = safe(path, f"{len(events)+1:06d}.json")
    require(not file.exists(), "status_history_conflict")
    updated = project_row(event)
    lines[index] = "| " + " | ".join(updated) + " |"
    previous = safe(project,board.SESSION).read_bytes()
    write(file,encoded(event))
    try:
        board.save(project,lines)
        actual = board.read(project,skills,source)[1][sid][1]
        require(actual == updated and history(project,actual)[-1] == event,"status_readback_failed")
    except Exception:
        write(safe(project,board.SESSION),previous)
        file.unlink()
        if not events and not any(path.iterdir()):
            path.rmdir()
        raise
    return dict(id=sid,status=state,state=state,decision=event,technical_pass=False,
                may_publish=False,global_verified=False,next=updated[6])


def transition(project, row, prior):
    """允许从已记录的旧主表行恢复，不能用任意一条无关决定解除历史保护。"""
    return any(event["before"] == prior for event in history(project,row))
