"""Detached OpenSSH signatures. No project-supplied reviewer keys."""

import re
import secrets

from . import changes as tree
from . import signing
from .signing import verify
from .common import digest, encoded, require, load, safe, write


def hashes(dest):
    evidence = {}
    for p in sorted(dest.rglob("*")):
        require(not p.is_symlink(), "unsafe_evidence_link")
        name = p.relative_to(dest).as_posix()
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
        all_files = hashes(dest)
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


def request(root, dest, record, args, changes):
    phase = args.phase
    managed = "signing" in record
    out = safe(dest, phase + (".request.json" if managed else ".json"))
    require(
        not safe(dest, phase + ".json.sig").exists()
        and not (managed and safe(dest, phase + ".json").exists()),
        "signed_record_exists: preserve prior review before re-review",
    )
    execution = {k: getattr(args, k) for k in ("entry", "input", "expected", "observed")}
    reason = args.reason or ("请独立核对原约定、反例和证据" if managed else "")
    body = proposal(
        dest, record, phase, args.reviewer, reason, changes, args.kb, args.evidence, execution
    )
    verify_start(root, dest, record)
    if managed:
        body = draft(root, dest, record, body, secrets.token_hex(16))
    data = encoded(body)
    write(out, data)
    if managed:
        return dict(statement=str(out.relative_to(root)), status="pending_feedback",
                    reviewer=args.reviewer, phase=phase, sha256=digest(data),
                    next="将原件及摘要交给独立复核者。复核后由对方提交 feedback。")
    return {
        "statement": str(out.relative_to(root)),
        "status": "pending_signature",
        "next": "Independent reviewer must inspect scope and evidence. Sign only on acceptance.",
    }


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


def feedback(root, source, dest, record, args, changes, validate):
    require(record.get("signing") == signing.MODE, "service_task_required")
    require(args.reason.strip(), "review_reason_required")
    phase = args.phase
    path = safe(dest, phase + ".json")
    require(not path.exists() and not safe(dest, phase + ".json.sig").exists(),
            "signed_record_exists")

    def inspect(actual):
        builder = verify_start(root, dest, record)
        request = reviewed_request(root, dest, record, phase, actual, args.expected_sha256)
        validate(request, actual)
        return builder, request

    builder, request = inspect(changes)
    if args.decision == "accept":
        body = acceptance(request, args.reason)
    else:
        body = dict(request=request, decision=args.decision, reason=args.reason)
        path = safe(dest, f"feedback/{phase}-{args.expected_sha256}.json")
    data = encoded(body)
    signature = signing.sign(root, source, "reviewer", request["reviewer"], data, builder)
    # 等待服务期间仍可能发生变动。只发布刚才审阅且仍然有效的结果。
    tree.check_index(root)
    require(inspect(tree.delta(root, record["baseline"])) == (builder, request),
            "review_request_changed")
    path.parent.mkdir(exist_ok=True)
    signing.publish(path, data)
    signing.publish(path.with_suffix(".json.sig"), signature)
    return dict(status="feedback_recorded", decision=args.decision, phase=phase,
                statement=str(path.relative_to(root)), may_publish=False,
                next=("交回主 Agent 判断是否准入或关单" if args.decision == "accept"
                      else "保留本次反馈，处理后重新 prepare"))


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
