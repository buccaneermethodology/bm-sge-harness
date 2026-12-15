"""Single human-readable session table. Evidence and review live in each linked batch."""

import html
import re
from .common import require, safe, script, write
from .routing import BOARD
from .changes import SESSION, BATCH


def batch(root, sid):
    require(re.fullmatch("S-[0-9]{3,}", sid), "invalid_session")
    return safe(root, BATCH + "Goal-" + sid)


def cell(text):
    return html.escape(" ".join(text.split())).replace("|", "&#124;").replace("\\", "&#92;")


def anchor(sid):
    return f"[记录](Artifacts/Goal-{sid}/README.md)"


def validate(root, skills, source):
    for name in [
        "dashboard_governance_contract.json",
        "Big_Ideas.md",
        "Sessions.md",
        "Decisions.md",
        "README.md",
    ]:
        safe(root, "Dashboard/" + name)
    script(
        root,
        skills[BOARD] / "scripts/validate_dashboard.py",
        "Dashboard",
        "--contract",
        str(source / "Dashboard/dashboard_governance_contract.json"),
    )


def read(root, skills, source, *, defer_validation=False):
    if not defer_validation:
        validate(root, skills, source)
    lines = safe(root, SESSION).read_text(encoding="utf-8").splitlines()
    rows = {}
    tracks = {
        line.split("|")[1].strip()
        for line in (root / "Dashboard/Big_Ideas.md").read_text(encoding="utf-8").splitlines()
        if line.startswith("| BI-")
    }
    for i, line in enumerate(lines):
        if not line.strip().startswith("|") or line.startswith(("| ID |", "| --- |")):
            continue
        row = [x.strip() for x in line.strip().strip("|").split("|")]
        require(len(row) == 8 and row[0] not in rows and row[1] in tracks, "invalid_registry")
        require(row[4] == anchor(row[0]) and row[6], "missing_evidence_link_or_next")
        require(safe(batch(root, row[0]), "README.md").is_file(), "missing_batch")
        rows[row[0]] = (i, row)
    return lines, rows, tracks


def save(root, lines):
    write(root / SESSION, ("\n".join(lines) + "\n").encode())


def add(root, lines, record):
    sid = record["id"]
    dest = batch(root, sid)
    dest.mkdir(parents=True, exist_ok=False)
    from .common import encoded

    write(dest / "start.json", encoded(record))
    write(
        dest / "README.md",
        (
            f"# {sid}\n\n{record['goal']}\n\n## 验收条件\n\n{record['accept']}\n\n"
            "[原始约定及基线](start.json)\n\n## 执行、失败、修复和结论\n\n"
        ).encode(),
    )
    lines.append(
        "| "
        + " | ".join(
            [
                sid,
                record["track"],
                cell(record["goal"])[:100],
                "doing",
                anchor(sid),
                cell(record["accept"])[:150],
                "先完成前审" if record["pre"] else "实施与验证",
                "待独立验收",
            ]
        )
        + " |"
    )
    save(root, lines)


def update(root, lines, rows, sid, done, note):
    i, row = rows[sid]
    require(row[3] == "doing", "inactive_task")
    row[3] = "done" if done else "doing"
    row[-2] = "按需跟进" if done else cell(note)
    row[-1] = "已复核，范围见签署记录" if done else "进行中或待验收"
    lines[i] = "| " + " | ".join(row) + " |"
    save(root, lines)
