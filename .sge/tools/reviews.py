"""Detached OpenSSH signatures. No project-supplied reviewer keys."""

import re

from . import signing
from .signing import verify
from .common import digest, encoded, require, load, safe


def hashes(dest, *, original=False):
    evidence = {}
    for p in sorted(dest.rglob("*")):
        require(not p.is_symlink(), "unsafe_evidence_link")
        name = p.relative_to(dest).as_posix()
        if original and name.startswith("continuation/") and (dest / "continuation/start.json").is_file():
            continue
        if p.is_dir() or name in {"start.json", "final.json", "final.json.sig"}:
            continue
        require(p.is_file(), "unsupported_evidence")
        evidence[name] = digest(p.read_bytes())
    return evidence


def independent(root, dest, record, reviewer, path):
    builder = verify_start(root, dest, record)
    other = verify(root, path, reviewer)
    require(builder != other, "self_review_key_alias")


def person(record, who):
    require(re.fullmatch(r"[\w.@+-]+", who), "invalid_reviewer")
    require(who.casefold() != record["builder"].strip().casefold(), "self_review")


def proposal(dest, record, phase, reviewer, reason, changes, kb, evidence, execution):
    person(record, reviewer)
    require(reason.strip(), "review_reason_required")
    statement = dict(
        version=1,
        task=record["id"],
        start=digest(encoded(record)),
        phase=phase,
        reviewer=reviewer,
        reason=reason,
        verdict="accepted",
    )
    if phase == "pre" and record["route"]["external"]:
        # A signed reviewer checks the grant against the owner-controlled source.
        # It is never a token for an unattended publisher.
        grant = safe(dest, "authorization.json")
        require(grant.is_file(), "external_authority_missing")
        data = load(grant)
        required = {"owner", "action", "target", "scope", "validity", "source"}
        require(
            all(isinstance(data.get(k), str) and data[k].strip() for k in required),
            "incomplete_authority_reference",
        )
        statement["authority_reference"] = digest(grant.read_bytes())
    if phase == "final":
        require(kb in ("updated", "unchanged"), "kb_impact_pending")
        all_files = hashes(dest, original=True)
        if "signing" in record:
            # 自身由 request_sha256 单独绑定，避免文件对自身取摘要。
            all_files.pop("final.request.json", None)
            require(not (evidence or "").startswith("feedback/")
                    and evidence != "pre.request.json", "missing_execution_evidence")
        require(
            evidence
            and evidence in all_files
            and evidence
            not in {"README.md", "pre.json", "pre.json.sig", "admitted.json", "authorization.json"}
            and safe(dest, evidence).stat().st_size,
            "missing_execution_evidence",
        )
        require(
            isinstance(execution, dict)
            and all(
                isinstance(execution.get(k), str) and execution[k].strip()
                for k in ("entry", "input", "expected", "observed")
            ),
            "execution_facts_required: entry, input, expected, observed",
        )
        require(
            evidence != "start.json.sig" and safe(dest, evidence).read_bytes().strip(),
            "missing_execution_evidence",
        )
        statement.update(
            candidate=changes, evidence=all_files, primary=evidence, kb=kb, execution=execution
        )
    return statement


def verify_start(root, dest, record):
    path = safe(dest, "start.json")
    if "signing" in record:
        data = encoded(record)
        require(record["signing"] == signing.MODE and path.read_bytes() == data,
                "start_binding_mismatch")
        return signing.verify_bytes(root, data, dest / "start.json.sig", record["builder"],
                                    "SGE_BUILDERS")
    return verify(root, path, record["builder"], "SGE_BUILDERS")


def history(root, dest, record, phase):
    """逐条保留并验证未通过的意见。前审只读本阶段，终审还绑定整批证据。"""
    folder = safe(dest, "feedback")
    result = {}
    if not folder.exists():
        return result
    require(folder.is_dir(), "invalid_feedback_history")
    for path in sorted(folder.glob(phase + "-*.json")):
        entry = load(path)
        original = entry["request"]
        key = digest(encoded(original))
        require(path.name == f"{phase}-{key}.json" and original["task"] == record["id"]
                and original["phase"] == phase and original["start"] == digest(encoded(record))
                and entry["decision"] in ("changes_requested", "insufficient")
                and entry["reason"].strip(), "invalid_feedback_history")
        person(record, original["reviewer"])
        independent(root, dest, record, original["reviewer"], path)
        result[key] = digest(path.read_bytes())
    return result


def draft(root, dest, record, body, token):
    require(re.fullmatch("[0-9a-f]{32}", token), "invalid_request_id")
    prior = history(root, dest, record, body["phase"])
    return dict(body, verdict="pending", request_id=token, previous=prior)


def reviewed_request(root, dest, record, phase, changes, expected_sha256):
    path = safe(dest, phase + ".request.json")
    raw = load(path)
    require(digest(encoded(raw)) == expected_sha256 and path.read_bytes() == encoded(raw),
            "review_request_changed")
    body = proposal(dest, record, phase, raw["reviewer"], raw["reason"], changes,
                    raw.get("kb"), raw.get("primary"), raw.get("execution"))
    expected = draft(root, dest, record, body, raw["request_id"])
    require(expected_sha256 not in expected["previous"], "feedback_already_recorded")
    require(raw.get("candidate") == expected.get("candidate"), "candidate_drift")
    require(raw.get("evidence") == expected.get("evidence"), "evidence_drift")
    require(raw == expected, "review_binding_mismatch")
    return raw


def acceptance(request, reason):
    require(reason.strip(), "review_reason_required")
    return dict(request, verdict="accepted", reason=reason, request_sha256=digest(encoded(request)))


def signed(root, dest, record, phase, changes=None):
    path = safe(dest, phase + ".json")
    require(path.is_file(), f"pending_{phase}_review")
    raw = load(path)
    if changes is None and phase == "final":
        changes = raw["candidate"]
    if "signing" in record:
        require(raw.get("verdict") == "accepted" and raw.get("request_sha256"),
                "service_feedback_required")
        request = reviewed_request(root, dest, record, phase, changes, raw["request_sha256"])
        expected = acceptance(request, raw["reason"])
    else:
        expected = proposal(
            dest, record, phase, raw["reviewer"], raw["reason"], changes,
            raw.get("kb"), raw.get("primary"), raw.get("execution"),
        )
    require(expected.get("candidate") == raw.get("candidate"), "candidate_drift")
    require(expected.get("evidence") == raw.get("evidence"), "evidence_drift")
    require(raw == expected, "review_binding_mismatch")
    independent(root, dest, record, raw["reviewer"], path)
    return raw


def verify_history(project, dest, sid, phase):
    record = load(safe(dest, "start.json"))
    require("plan" not in record and record["id"] == sid, "historical_task_required")
    verify_start(project, dest, record)
    if phase == "feedback":
        results = {k: history(project, dest, record, k) for k in ("pre", "final")}
        require(any(results.values()), "missing_historical_feedback")
        return dict(id=sid, phase=phase, status="historical_feedback_verified",
                    feedback=results, may_publish=False)
    if phase != "start":
        if phase == "final" and record.get("pre"):
            signed(project, dest, record, "pre")
            require(load(safe(dest, "admitted.json")) ==
                    {"pre": digest(safe(dest, "pre.json").read_bytes())}, "pre_not_admitted")
        signed(project, dest, record, phase)
    return dict(id=sid, phase=phase, status="historical_signature_verified",
                scope="仅对应历史原件，不证明当前任务完成或发布授权", may_publish=False)
