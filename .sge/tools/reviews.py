"""Detached OpenSSH signatures. No project-supplied reviewer keys."""

import os
import re
import subprocess
from pathlib import Path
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


def verify(root, path, reviewer, role="SGE_REVIEWERS"):
    value = os.environ.get(role, "")
    trusted = Path(value).resolve()
    require(
        value and trusted.is_file() and not trusted.is_relative_to(root),
        f"untrusted_reviewers: set {role} to an owner-managed allowed_signers outside project",
    )
    sig = path.with_suffix(".json.sig")
    require(sig.is_file() and not sig.is_symlink(), f"pending_signature: {path.name}")
    res = subprocess.run(
        [
            "ssh-keygen",
            "-Y",
            "verify",
            "-f",
            str(trusted),
            "-I",
            reviewer,
            "-n",
            "bm-sge",
            "-s",
            str(sig),
        ],
        input=path.read_bytes(),
        capture_output=True,
        timeout=15,
    )
    require(res.returncode == 0, "untrusted_review_signature")
    # Compare cryptographic signing keys, not just user-supplied display names.
    key = re.search(rb"SHA256:[A-Za-z0-9+/=]+", res.stdout + res.stderr)
    require(key, "unknown_signer_identity")
    return key.group()


def independent(root, dest, record, reviewer, path):
    builder = verify(root, dest / "start.json", record["builder"], "SGE_BUILDERS")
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


def request(root, dest, record, args, changes):
    phase = args.phase
    out = safe(dest, phase + ".json")
    require(
        not (dest / (phase + ".json.sig")).exists(),
        "signed_record_exists: preserve prior review before re-review",
    )
    execution = {k: getattr(args, k) for k in ("entry", "input", "expected", "observed")}
    body = proposal(
        dest, record, phase, args.reviewer, args.reason, changes, args.kb, args.evidence, execution
    )
    verify(root, dest / "start.json", record["builder"], "SGE_BUILDERS")
    write(out, encoded(body))
    return {
        "statement": str(out.relative_to(root)),
        "status": "pending_signature",
        "next": "Independent reviewer must inspect scope and evidence. Sign only on acceptance.",
    }


def signed(root, dest, record, phase, changes=None):
    path = safe(dest, phase + ".json")
    require(path.is_file(), f"pending_{phase}_review")
    raw = load(path)
    expected = proposal(
        dest,
        record,
        phase,
        raw["reviewer"],
        raw["reason"],
        changes,
        raw.get("kb"),
        raw.get("primary"),
        raw.get("execution"),
    )
    if changes is None and phase == "final":
        expected["candidate"] = raw["candidate"]
    require(expected.get("candidate") == raw.get("candidate"), "candidate_drift")
    require(expected.get("evidence") == raw.get("evidence"), "evidence_drift")
    require(raw == expected, "review_binding_mismatch")
    independent(root, dest, record, raw["reviewer"], path)
    return raw
