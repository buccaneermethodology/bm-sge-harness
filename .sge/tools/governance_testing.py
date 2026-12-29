"""只读观察。事实由独立观察者提供，不能从材料缺席推断行为。"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import subprocess

from .common import require, unique

TRIGGERS = {
'always':'G016 G001 G003 G032 C001 C021 D002 D017 D009',
'tracked':'D* G002 G004 G009 G015 G019 G033 G036 C004 C010 K001',
'change':'G001 G006 G011 G018 D004 D006 D007 C007 C009 C021 K002 K003',
'write':'G005 G007 G025 G031 G037 D014 C004 C020 K002 K006',
'external':'G005 G007 G020 G024 G030 G031 C007 C008 C020 C024 D012',
'handoff':'G004 G008 G009 G011 G015 D005 D008 D013 K006 K007',
'claim':'G002 G010 G012 G013 G014 G021 G026 G027 G028 G029 G040 C010 C011 C017 C018 D007 D008 K001 K002 K009',
'resume':'G004 G006 G011 G028 G031 D001 D002 D005 D008 D017 K006',
'kb':'K* G013 D013',
'repair':'G018 G034 G035 C003 C005 C022 C023',
'contract':'C* G005 G012 G036 G037',
'review':'G009 G010 G018 G024 G026 G038 G039 C007 C008 C024',
'high':'G005 G007 G009 G024 G038 G039 C007 C008 C009 C020 C024',
'attachment':'G001 G023 C001 C021',
'unknown':'G* C* K* D*'}

def compare(data):
    fields = {"assigned", "tracked", "activity", "registered", "invoked"}
    require(isinstance(data, dict) and set(data) == fields, "invalid_observations")
    sets = {}
    for key, values in data.items():
        require(isinstance(values, list) and all(
            isinstance(v, str) and v and v.strip() == v for v in values
        ) and len(set(values)) == len(values), "invalid_ids")
        sets[key] = set(values)
    tracked = sets["tracked"]
    require(tracked <= sets["assigned"], "unknown_assignment")
    return {
        "visibility": "provided_only",
        "missing_registration": sorted(tracked - sets["registered"]),
        "unobserved_call": sorted(tracked - sets["invoked"]),
        "unobserved_activity": sorted(tracked - sets["activity"]),
        "unassigned": sorted((sets["activity"] | sets["registered"] |
                              sets["invoked"]) - sets["assigned"]),
    }


def plan(source, args, view):
    raw = (source / ".sge/tools/governance_cases.json").read_bytes()
    cases = json.loads(raw, object_pairs_hook=unique)
    facts = set(args.facts) | {"always"}
    require(facts <= TRIGGERS.keys(), "unknown_fact")
    selected = {}
    for key in sorted(facts):
        for item in TRIGGERS[key].split():
            for name in cases:
                if name == item or (item.endswith("*") and name.startswith(item[:-1])):
                    selected.setdefault(name, []).append(key)
    result = {
        "status": "observation_only", "authority": False,
        "catalog_sha256": hashlib.sha256(raw).hexdigest(),
        "conflicts": view.get("conflicts", {}),
        "observations": compare(json.load(sys.stdin, object_pairs_hook=unique))
        if args.compare else {"visibility": "unknown"},
        "selected": {name: [cases[name]["title"], sorted(set(selected[name]))]
                     for name in sorted(selected)},
        "not_selected": sorted(cases.keys() - selected.keys()),
        "reason": "仅按输入事实提示。未命中不表示豁免。未知事实请加 unknown。",
    }
    if args.case is not None:
        require(args.case in cases, "unknown_case")
        result["detail"] = cases[args.case]
    if args.receipt_out:
        require(bool(args.task and args.task.strip()) and bool(args.at and args.at.strip()),
                "receipt_requires_task_and_timepoint")
        tool = source / ".sge/tools/governance_testing.py"
        try:
            revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=source,
                                      check=True, capture_output=True, text=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            revision = "unknown"
        receipt = {
            "schema_version": "governance_test_call_v1",
            "task": args.task.strip(),
            "timepoint": args.at.strip(),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
            "facts": sorted(facts),
            "tool_sha256": hashlib.sha256(tool.read_bytes()).hexdigest(),
            "directory_sha256": _directory_digest(source / ".sge/tools"),
            "catalog_sha256": result["catalog_sha256"],
            "repository_revision": revision,
            "selected": result["selected"],
            "not_selected": result["not_selected"],
            "observations": result["observations"],
            "observation_visibility": result["observations"].get("visibility", "unknown"),
            "authority": False,
            "claim_ceiling": "记录一次命令及其提供输入；不证明未提供的调用过程或业务验收",
        }
        receipt["record_sha256"] = hashlib.sha256(json.dumps(
            receipt, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        target = args.receipt_out
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        result["receipt"] = {"path": str(target), "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}
    return result


def _directory_digest(directory: Path) -> str:
    rows = [(path.relative_to(directory).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest())
            for path in sorted(directory.rglob("*.py")) if path.is_file() and not path.is_symlink()]
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def check_receipt(path: Path, source: Path, expected_task: str, max_age_seconds: int) -> dict:
    require(type(max_age_seconds) is int and max_age_seconds > 0, "invalid_receipt_age_limit")
    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if not isinstance(data, dict) or data.get("schema_version") != "governance_test_call_v1":
        return {"status": "blocked", "reason": "invalid_receipt_schema", "authority": False}
    if data.get("task") != expected_task:
        return {"status": "blocked", "reason": "receipt_task_mismatch", "authority": False}
    claimed = data.get("record_sha256")
    unsigned = dict(data)
    unsigned.pop("record_sha256", None)
    actual = hashlib.sha256(json.dumps(unsigned, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")).encode("utf-8")).hexdigest()
    if claimed != actual:
        return {"status": "blocked", "reason": "receipt_modified", "authority": False}
    try:
        created = datetime.fromisoformat(data["recorded_at"])
        age = (datetime.now(timezone.utc) - created.astimezone(timezone.utc)).total_seconds()
    except (KeyError, ValueError, TypeError):
        return {"status": "blocked", "reason": "invalid_receipt_time", "authority": False}
    if age < -60 or age > max_age_seconds:
        return {"status": "blocked", "reason": "receipt_expired_or_future", "authority": False}
    tool_sha = hashlib.sha256((source / ".sge/tools/governance_testing.py").read_bytes()).hexdigest()
    catalog_sha = hashlib.sha256((source / ".sge/tools/governance_cases.json").read_bytes()).hexdigest()
    if (data.get("tool_sha256") != tool_sha or data.get("catalog_sha256") != catalog_sha
            or data.get("directory_sha256") != _directory_digest(source / ".sge/tools")):
        return {"status": "blocked", "reason": "receipt_source_drift", "authority": False}
    return {"status": "record_verified", "task": expected_task, "receipt_id": claimed,
            "observation_visibility": data.get("observation_visibility", "unknown"),
            "authority": False,
            "claim_ceiling": "记录摘要与任务关联相符；不能证明记录来源身份或实际观察真实性"}
