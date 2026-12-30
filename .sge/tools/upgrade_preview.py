"""只读列出完成任务缺失的历史依据，不判定收尾或放宽旧门槛。"""
from pathlib import Path
from . import history, board, lifecycle
from .common import safe
from .changes import SESSION


def inspect(root: Path, source: Path) -> dict:
    lines = safe(root, SESSION).read_text(encoding="utf-8").splitlines()
    rows = {row[0]: row for _, row in board.table(lines, 8, "S")}
    risks = []
    for sid, row in sorted(rows.items()):
        if row[3] != "done":
            continue
        try:
            folder, record = lifecycle.record_for(root, sid, row)
            if history.current_tool(root, source, record):
                continue
        except (OSError, ValueError, KeyError, TypeError) as exc:
            folder, record = root / "Dashboard" / "Artifacts" / f"Goal-{sid}", {}
            record_error = type(exc).__name__
        else:
            record_error = None
        missing = ["record_unreadable"] if record_error else ["not_reverified"]
        if missing:
            folder = root / "Dashboard" / "Artifacts" / f"Goal-{sid}"
            risks.append({
                "task": sid,
                "status": row[3],
                "owner": record.get("builder", "未知"),
                "missing_originals": missing,
                "record_read_error": record_error,
                "task_evidence_directory_exists": folder.is_dir(),
                "recovery_path": "已知旧版无关记录仅提示，用户明确接受历史缺证可在本次收尾说明。需证明历史有效时再核原件，禁止补造。",
            })
    return {
        "status": "preview_only",
        "authority": False,
        "closeout_eligibility": "not_decided",
        "tasks_reviewed": len(rows),
        "risk_count": len(risks),
        "risks": risks,
        "isolation_rule": "实际影响由执行 Agent 核对，旧任务不决定本次状态。",
        "claim_ceiling": "根据当前登记和本地记录列出缺口；不能证明旧任务可关闭或其他任务可放行。",
    }
