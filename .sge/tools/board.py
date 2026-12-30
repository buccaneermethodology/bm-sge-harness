"""Single human-readable session table. Evidence and review live in each linked batch."""

import html
import tempfile
from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timezone
import time
from .common import load, encoded, digest
import re
from .common import require, safe, script, write
from .routing import BOARD
from .changes import SESSION, BATCH


def batch(root, sid):
    require(re.fullmatch("S-[0-9]{3,}", sid), "invalid_session")
    return safe(root, BATCH + "Goal-" + sid)


def cell(text):
    return html.escape(" ".join(text.split())).replace("|", "&#124;").replace("\\", "&#92;")


def anchor(sid, continued=False):
    folder = "continuation/" if continued else ""
    return f"[记录](Artifacts/Goal-{sid}/{folder}README.md)"


def validate(root, skills, source):
    for name in [
        "dashboard_governance_contract.json",
        "Big_Ideas.md",
        "Sessions.md",
        "Decisions.md",
        "README.md",
    ]:
        safe(root, "Dashboard/" + name)
    validator = skills[BOARD] / "scripts/validate_dashboard.py"
    contract = safe(source,"Dashboard/dashboard_governance_contract.json")
    data = load(contract)
    lifecycle = data.get("lifecycle_status", {})
    # 既有项目升级保留原看板。只在校验时扩展旧标准的四种状态，
    # 保留业务列、禁用项和其他自定义约束，不写回项目契约。
    if (data.get("schema_version") == "dashboard_governance_contract_v2" and
            lifecycle.get("allowed") == ["todo","doing","done","cancelled"]):
        lifecycle["allowed"].extend(["paused","closed"])
        with tempfile.TemporaryDirectory() as tmp:
            view = Path(tmp)/"contract.json"
            view.write_bytes(encoded(data))
            script(root,validator,"Dashboard","--contract",str(view))
    else:
        script(root,validator,"Dashboard","--contract",str(contract))


def read(root, skills, source, *, defer_validation=False):
    if not defer_validation:
        validate(root, skills, source)
    lines = safe(root, SESSION).read_text(encoding="utf-8").splitlines()
    rows = {}
    tracks = {}
    for _, track in table(safe(root, "Dashboard/Big_Ideas.md").read_text(encoding="utf-8").splitlines(), 5, "BI"):
        require(track[0] not in tracks, "duplicate_track")
        tracks[track[0]] = track
    for i, row in table(lines, 8, "S"):
        sid = row[0]
        require(sid not in rows and row[1] in tracks, f"invalid_registry: {sid} 第{i+1}行，核对主线或重号")
        require(re.fullmatch(r"\[[^\[\]<>]+\]\(Artifacts/Goal-" + sid +
                             r"/(?:(?:(?:continuation|manual)/)?README|Progress)\.md\)", row[4]),
                f"missing_evidence_link_or_next: {sid}")
        rows[sid] = (i, row)
    return lines, rows, tracks


def table(lines, width, prefix):
    first = next((i for i, v in enumerate(lines) if v.lstrip().startswith("|")), -1)
    require(first >= 0 and first + 1 < len(lines), "missing_table")
    expected = ("ID Track Topic Status Deliverable Exit_Criteria Next_Step Notes" if prefix=="S"
                else "ID Topic Purpose Status Exit_Criteria")
    require([v.strip() for v in lines[first].strip().strip("|").split("|")] ==
            [v.replace("_"," ") for v in expected.split()], "registry_column_order")
    last = 0
    ended = False
    for i in range(first + 2, len(lines)):
        line = lines[i].strip()
        if not line.startswith("|"):
            ended = True
            continue
        row = [v.strip() for v in line.strip("|").split("|")]
        require(not ended and len(row) == width and all(row)
                and re.fullmatch(prefix + r"-[0-9]{3,}", row[0])
                and row[0] == "%s-%03d" % (prefix, int(row[0].split("-")[1]))
                and int(row[0].split("-")[1]) > last and row[3] in ({"todo","doing","done","cancelled","paused","closed"} if prefix=="S" else {"todo","doing","done","cancelled"}),
                f"invalid_registry: {prefix} 第{i+1}行，检查唯一主表、编号、列与状态")
        last = int(row[0].split("-")[1])
        yield i, row


def warnings(lines, rows):
    positions = {i for i, _ in rows.values()}
    return [f"第{i+1}行疑似表外编号，人工核实，不计入任务" for i, line in enumerate(lines)
            if i not in positions and re.search(r"\b(?:S-\d{3,}|TODO-[\w-]*\d+)", line)]


@contextmanager
def locked(root):
    # 同一工作树的写操作串行。异常退出保留现场，禁止超时抢锁。
    lock = safe(root, "Dashboard/.session-lock")
    for _ in range(200):
        try:
            lock.mkdir()
            break
        except FileExistsError:
            time.sleep(.05)
    else:
        raise ValueError("registry_busy: 核对写入进程及主表和原件后恢复")
    try:
        yield
    finally:
        lock.rmdir()


def now():
    return datetime.now(timezone.utc).isoformat()


def label(text, sid, page="README"):
    require(text.strip() and not re.search(r"[\[\]<>]", text), "invalid_deliverable")
    return f"[{cell(text)}](Artifacts/Goal-{sid}/{page}.md)"


def validate_plan(dest, row):
    sid = row[0]
    readme = safe(dest, "README.md")
    require(readme.is_file() and readme.read_text(encoding="utf-8").strip(), "missing_batch: "+sid)
    plan = safe(dest, "registration.json")
    if plan.exists():
        info = load(plan)
        require(info["row"] == row and info["original"] == digest(readme.read_bytes())
                and row[3] == "todo" and info["registered"], "registration_drift: "+sid)
        return info
    return dict(row=row, original=digest(readme.read_bytes()), registered=None)


def manual(dest, row):
    sid = row[0]
    require(row[3] != "done" and row[4].endswith(f"/Goal-{sid}/README.md)")
            and "<!--" not in row[-1], "missing_or_link: start.json "+sid)
    from .journal import SYSTEM
    require(not any(x.name in (SYSTEM-{"README.md"})|{"manual"} or x.name == "Progress.md" or x.is_symlink()
                    for x in dest.iterdir()), "execution_without_start: "+sid)
    if row[3] == "todo":
        require(not any(p.is_file() and p.name in {"start.json","completion.json","Progress.md"}
                        for p in dest.rglob("*")), "execution_without_start: "+sid)
    original = row
    cancel = safe(dest, "cancel.json")
    if cancel.exists():
        from . import task_status
        info = load(cancel)
        original = info["row"]
        restored = row == original and task_status.changed(dest.parents[2], row)
        cancelled = original[:3]+["cancelled",original[4],original[5],"保留原号",cell(info["reason"])]
        require(original[3] == "todo" and (restored or row == cancelled)
                and info["source"] and info["time"], "cancel_drift: "+sid)
    plan = validate_plan(dest, original)
    if cancel.exists():
        require(info["original"] == plan["original"], "cancel_original_drift")
    return plan


def criteria(record):
    value = cell(record["accept"])
    if record.get("scope_version")==2 and len(value)>150:
        return "完整条件及限制见交付页，按原意逐项核对"
    return value[:150]


def reserve(root, skills, source, lines, rows, tracks, args):
    from .journal import filled
    require(args.track in tracks and tracks[args.track][3] in {"todo","doing"}, "missing_track")
    require(filled(args.goal, *args.accept, args.source, args.deliverable, args.boundary,
                   args.depends, args.first), "incomplete_registration")
    for sid, (_, row) in rows.items():
        if row[3] in {"todo","doing","paused"} and row[2] == cell(args.goal)[:100]:
            raise ValueError("already_registered: resume --id "+sid)
    sid = "S-%03d" % (max((int(i[2:]) for i in rows),default=0)+1)
    dest = batch(root,sid)
    for folder in dest.parent.glob("Goal-S-*"):
        require(folder.name[5:] in rows, "orphan: "+folder.name+" 请先核对主表和原件")
    require(not dest.exists(), "orphan: "+sid)
    row = [sid,args.track,cell(args.goal)[:100],"todo",label(args.deliverable,sid),
           criteria(dict(accept=" ".join(args.accept),scope_version=2)),cell(args.first),
           "范围 "+cell(args.boundary)+" · 依赖 "+cell(args.depends)]
    stamp = now()
    body = (f"# {sid} · {cell(args.goal)}\n\n[主表](../../Sessions.md) · {args.track} · 首次登记 todo · {stamp}\n\n"
            f"交付 {cell(args.deliverable)} · {row[7]}\n\n依据 {cell(args.source)}\n\n"
            + "\n".join("- "+cell(a) for a in args.accept)+f"\n\n首步 {row[6]}。登记不授权执行。\n").encode()
    require(all(len(cell(v)) <= limit for v,limit in [(args.goal,100),(" ".join(args.accept),150)])
            or args.command == "start","登记摘要过长，请保留范围、条件与例外，细节放原件")
    info = dict(row=row, registered=stamp, original=digest(body), goal=args.goal,
                criteria=args.accept, source=args.source,scope_version=2)
    pos = max((i for i,_ in rows.values()), default=next(i for i,v in enumerate(lines)
              if v.lstrip().startswith("|"))+1)+1
    lines.insert(pos,"| "+" | ".join(row)+" |")
    dest.mkdir(parents=True)
    write(dest/"README.md",body)
    write(dest/"registration.json",encoded(info))
    save(root,lines)
    try:
        _, readback, _ = read(root,skills,source)
        require(readback[sid][1] == row and manual(dest,row) == info,"registration_readback_failed")
    except Exception as exc:
        raise ValueError(f"{sid} 登记回读失败，停止开工，核对主表和 registration.json 后按原号恢复: {exc}") from exc
    return info


def save(root, lines):
    write(root / SESSION, ("\n".join(lines) + "\n").encode())


def begin(root, lines, rows, record, title):
    from . import journal
    sid = record["id"]
    dest = batch(root, sid)
    i, row = rows[sid]
    require(row[3] == "todo", "inactive_task")
    target = label(title, sid, "Progress")
    state = journal.read(dest, record)
    write(safe(dest,"start.json"), encoded(record))
    project_pages(dest, record, state)
    row[3:] = ["doing",target,cell(record["accept"])[:150],
               cell(journal.handover(record,state)),journal.pointer(record,state,False)]
    lines[i] = "| "+" | ".join(row)+" |"
    save(root,lines)


def update(root, lines, rows, sid, done, note, pointer):
    i, row = rows[sid]
    require(row[3] == "doing", "inactive_task")
    row[3] = "done" if done else "doing"
    row[-2] = "按需跟进" if done else cell(note)
    row[-1] = pointer
    lines[i] = "| " + " | ".join(row) + " |"
    save(root, lines)

def plans(root, rows):
    result = {}
    for owner in rows:
        for folder in batch(root,owner).glob("SP-*"):
            require(not folder.is_symlink(), "unsafe_stage")
            if not (folder/"plan.json").exists():
                continue
            key = folder.name
            require(re.fullmatch("SP-[0-9]{3,}",key) and key not in result, "duplicate_or_invalid_stage")
            plan = load(safe(folder,"plan.json"))
            members = plan["members"]
            require(plan["id"] == key and owner in members and plan["goal"].strip()
                    and plan["accept"].strip() and safe(folder,"README.md").is_file()
                    and all(s in rows and rows[s][1][1] == track for s,track in members.items()),
                    "stage_membership_mismatch: "+key)
            states = {s:rows[s][1][3] for s in members}
            result[key] = dict(plan, entry=str(folder.relative_to(root)/"README.md"),
                               states=states, all_done=all(v=="done" for v in states.values()),
                               acceptance="另查阶段整体验收，不从任务状态推断")
    return result


def manage(root, skills, source, args):
    lines, rows, tracks = read(root,skills,source)
    if args.command == "register":
        info = reserve(root,skills,source,lines,rows,tracks,args)
        return dict(id=info["row"][0], status="todo", registration=info, may_publish=False)
    if args.command == "stage":
        require(re.fullmatch("SP-[0-9]{3,}", args.id) and args.id not in plans(root,rows)
                and len(set(args.member)) == len(args.member) and all(s in rows for s in args.member)
                and args.goal.strip() and args.accept.strip(), "invalid_stage")
        members = {s:rows[s][1][1] for s in args.member}
        owner = args.member[0]
        require(rows[owner][1][3] in {"todo","doing"}, "inactive_plan_owner")
        folder = safe(batch(root,owner), args.id)
        folder.mkdir()
        plan = dict(id=args.id,goal=args.goal,accept=args.accept,members=members,created=now())
        body = [f"# {args.id} · {cell(args.goal)}", "", "[主表](../../../Sessions.md)",
                "", "统一验收 "+cell(args.accept), ""]
        body += [f"- {track} · [{sid} 首次登记](../../Goal-{sid}/README.md) · 当前进度见主表 {sid}" for sid,track in members.items()]
        write(folder/"README.md",("\n".join(body)+"\n").encode())
        write(folder/"plan.json",encoded(plan))
        return plans(root,rows)[args.id]
    require(args.id in rows and args.source.strip() and args.reason.strip(),"cancel_reason_required")
    i,row = rows[args.id]
    dest = batch(root,args.id)
    from . import task_status
    if args.command == "status" or row[3] != "todo" or task_status.changed(root,row):
        return task_status.decide(root,skills,source,lines,i,row,args)
    info = manual(dest,row)
    write(safe(dest,"cancel.json"),encoded(dict(row=row,reason=args.reason,source=args.source,
                                                original=info["original"],time=now())))
    row[3] = "cancelled"
    row[6:] = ["保留原号",cell(args.reason)]
    lines[i] = "| "+" | ".join(row)+" |"
    save(root,lines)
    manual(dest,read(root,skills,source)[1][args.id][1])
    return dict(id=args.id,status="cancelled",may_publish=False)


def project_pages(dest, record, state, final=None, *, check=False,collect=False):
    """保留首次登记入口，新增执行页与旧版主入口分开。"""
    from . import journal
    if "registration" not in record:
        return journal.render(dest,record,state,final,check=check)
    collected = {}
    result = journal.pages(record,state,final)
    for key in journal.PAGES:
        path = safe(dest,"Progress.md" if key=="README.md" else key)
        if key not in result:
            require(not path.exists(),"unexpected_projection: "+key)
            continue
        raw = result[key].replace(b"](README.md)",b"](Progress.md)")
        if key == "README.md":
            info = record["registration"]
            raw += ("\n[首次登记](README.md) · 开工 "+cell(info["started"])+"\n").encode()
            stage = record["plan"]["stage"]
            if stage and re.fullmatch("SP-[0-9]{3,}",stage):
                entry = record.get("stage_entry",f"Dashboard/Artifacts/Goal-{record['id']}/{stage}/README.md")
                raw += f"\n[阶段计划](../../{entry.removeprefix('Dashboard/')})\n".encode()
        if collect:
            collected[path.name]=raw
        elif check:
            require(path.is_file() and path.read_bytes()==raw,"task_page_drift: "+path.name)
        else:
            write(path,raw)
    return collected
