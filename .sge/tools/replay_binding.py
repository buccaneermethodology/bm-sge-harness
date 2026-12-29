"""仅核对登记事件与原件中的样例。摘要不证明实际运行或身份。"""
from collections import Counter
from hashlib import sha256
import json
from .common import safe, unique, require


def _values(task, event):
    try:
        path = safe(task, event["evidence"])
        if not path.is_file() or path.stat().st_size > 4194304:
            return None, "unavailable"
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != event["sha256"]:
            return None, "drift"
        doc = json.loads(raw, object_pairs_hook=unique)
        if not isinstance(doc, dict) or doc.get("schema") != "sge-replay-v1":
            return None, "no_case_data"
        if (doc.get("task") != task.name.removeprefix("Goal-")
                or any(doc.get(k) != event[k] for k in ("entry", "item", "outcome"))):
            return None, "wrong_context"
        rows = doc["cases"]
        if not isinstance(rows, list) or not rows:
            return None, "missing_cases"
        counts = Counter()
        for row in rows:
            if not isinstance(row, dict) or row.get("outcome") not in ("failed", "passed"):
                return None, "invalid_case"
            key = json.dumps(row["input"], ensure_ascii=True, sort_keys=True, allow_nan=False)
            counts[key] += 1
        outcome = "failed" if any(r["outcome"] == "failed" for r in rows) else "passed"
        if outcome != event["outcome"]:
            return None, "outcome_conflict"
        return counts, "bound"
    except (KeyError, ValueError, TypeError, OSError, RecursionError, RuntimeError):
        return None, "unreadable"


def inspect(task):
    events = safe(task, "events")
    pending, comparisons, gaps = [], [], []
    for path in sorted(events.glob("*.json")):
        try:
            require(not path.is_symlink() and path.is_file(), "unsafe_event")
            event = json.loads(path.read_bytes(), object_pairs_hook=unique)
            if event["kind"] != "record":
                continue
            require(all(isinstance(event[k], str) and event[k].strip()
                        for k in ("item", "entry", "input", "evidence", "sha256", "outcome")), "invalid")
        except (ValueError, OSError, TypeError, KeyError, RecursionError):
            gaps.append(path.name)
            continue
        if event["outcome"] == "failed":
            pending.append((path.name, event))
        elif event["outcome"] == "passed":
            for name, first in list(pending):
                if first["item"] != event["item"]:
                    continue
                a, left = _values(task, first)
                b, right = _values(task, event)
                pair = dict(first=name, later=path.name, item=event["item"], bindings=[left, right],
                            candidate_before=first.get("candidate"), candidate_after=event.get("candidate"))
                if first["evidence"] == event["evidence"] or first["sha256"] == event["sha256"]:
                    status = "reused_evidence"
                elif first["entry"] != event["entry"] or first["input"] != event["input"]:
                    status = "changed_declaration"
                elif a is None or b is None:
                    status = "unknown"
                else:
                    missing = sum((a-b).values())
                    pair.update(original=sum(a.values()), missing=missing, additional=sum((b-a).values()))
                    status = "missing_inputs" if missing else "inputs_preserved"
                    if not missing:
                        pending.remove((name, first))
                comparisons.append(dict(pair, status=status))
    return dict(comparisons=comparisons, unresolved=[n for n, _ in pending], unreadable=gaps,
                visibility="partial" if gaps else ("paired" if comparisons else "unknown"),
                authority=False, limit="仅比较任务事件和已绑定文件的内容。不能证明谁运行了测试、真实运行或最终通过。")
