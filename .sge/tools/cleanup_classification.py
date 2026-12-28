"""只纠正已保全的本地文件清理所触发的产品差异误判。"""
import os
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from . import changes, history, scope
from .common import digest, require, safe
from .verification import epoch, independent, pin

KIND = "reclassify"


def eligible(record, state):
    route, plan = record["route"], record["plan"]
    facts = route.get("facts", {})
    intent = route.get("intake", {})
    accepted_scope = (scope.current_scope(record, state["events"])
                      if record.get("scope_version") == 2 else {})
    return (
        (accepted_scope.get("inline") or
         accepted_scope.get("revision") == 1 and accepted_scope["mode"] in ("full", "local_only"))
        and route["work"] == ["implementation"] and not route["high"] and not route["external"]
        and intent.get("mode") == "ordinary" and not intent.get("conflict")
        and not any(facts.get(k) for k in (
            "acceptance_gate_change", "delegated_topology_required", "external_release",
            "independent_validation_required", "multi_repository_change", "persistent_state_change"))
        and plan["level"] == "local" and not plan.get("authorization")
        and not plan.get("target") and not plan.get("predecessor")
        and not any(record.get(k) for k in ("contract", "controls", "origin_kind", "legacy_start"))
        and all(e["kind"] not in ("amend", "observe") or
                e["kind"] == "observe" and e["payload"]["kind"] != "facts"
                for e in state["events"])
    )


def validate_event(record, event):
    require(record.get("scope_version") == 2 and event["owner"] == record["builder"]
            and event["original_classification"] == record["route"]["classification"]
            and event["classification"] == "recoverable_local_cleanup"
            and scope.SHA.fullmatch(event["receipt"]) and scope.SHA.fullmatch(event["candidate"])
            and scope.SHA.fullmatch(event["epoch"])
            and all(isinstance(event[k], str) and event[k].strip()
                    for k in ("reviewer", "decision", "reason"))
            and isinstance(event["files"], int) and event["files"] > 0,
            "invalid_reclassification_event")
    scope.instant(event["at"])


def tree_entries(root, commit):
    entries = {}
    for item in changes.git(root, "ls-tree", "-rz", commit).split(b"\0"):
        if item:
            attributes, name = item.split(b"\t", 1)
            entries[os.fsdecode(name)] = attributes.split()
    return entries


def check_proof(root, config, record, state, delta, prior, event=None, *, historical=False):
    from .lifecycle import subject

    require(eligible(record, state), "cleanup_classification_ineligible")
    require(not scope.context(root, record, scope.current_scope(record, state["events"]))["invalid"],
            "cleanup_scope_unverified")
    host = history.host_data(root)
    require(host, "cleanup_trusted_receipt_required")
    generation = event["epoch"] if event and historical else epoch(root, host)
    request = pin([generation, record, prior, delta])
    proof = host.get("cleanup_reclassifications", {}).get(request)
    require(proof and proof.get("status") == "verified" and proof.get("task") == record["id"]
            and proof.get("request") == request and proof.get("mode") == "recoverable_local_cleanup",
            "cleanup_trusted_receipt_required")
    independent(proof, [record["builder"], *(e["owner"] for e in state["events"])])
    require(all(isinstance(proof.get(k), str) and proof[k].strip()
                for k in ("decision", "reason", "authority")), "cleanup_authority_required")
    now = datetime.now(timezone.utc)
    at = scope.instant(event["at"]) if event else now
    starts, ends = scope.instant(proof["effective_at"]), scope.instant(proof["valid_until"])
    require(starts <= at < ends and at <= now and (historical or now < ends),
            "cleanup_authority_inactive")
    base = Path(os.environ["SGE_COMPAT_LEDGER"]).parent

    def archived(ref):
        path = safe(base, ref)
        require(root not in path.parents and Path(__file__).resolve().parents[2] not in path.parents
                and path.is_file() and path.stat().st_nlink == 1, "cleanup_original_missing")
        return changes.identity(base, ref)

    for k in ("authority_original", "review_original"):
        ref = proof[k]
        require(archived(ref["ref"]) == ref["identity"], "cleanup_original_drift")

    rows = proof["files"]
    require(isinstance(rows, dict) and rows and delta.keys() <= rows.keys(),
            "cleanup_delta_not_covered")
    if not historical:
        require(changes.head(root) == record["baseline"]["head"], "cleanup_head_changed")
    entries = tree_entries(root, record["baseline"]["head"])

    @lru_cache(maxsize=256)
    def git_digest(oid):
        return digest(changes.git(root, "cat-file", "blob", oid.decode("ascii")))

    for name, row in rows.items():
        path = Path(name)
        require(path.as_posix() == name and not path.is_absolute()
                and not {".git", ".."}.intersection(path.parts)
                and not name.startswith(("Dashboard/", "kb/", "."))
                and not changes.protected(name)
                and not subject(name, config["high_risk_paths"] + config["knowledge_required_paths"]),
                "cleanup_protected_path: " + name)
        require(not record["scope"] or subject(name, record["scope"]), "outside_scope: " + name)
        require(row["before"] != row["after"]
                and row["before"].startswith(("f:", "x:"))
                and archived(row["archive"]) == row["before"],
                "cleanup_archive_drift: " + name)
        # 只接受恢复到开工提交。原来未跟踪的文件需要先能从仓外原件恢复。
        entry = entries.get(name)
        original = None
        if entry:
            mode, kind, oid = entry
            require(kind == b"blob" and mode in (b"100644", b"100755"), "cleanup_unsupported_path")
            original = ("x:" if mode == b"100755" else "f:") + git_digest(oid)
        require(row["after"] == original and (name not in delta or delta[name] == original)
                and (historical or changes.identity(root, name) == original),
                "cleanup_not_restored: " + name)
        before = record["baseline"]["existing"].get(name)
        if name in delta:
            require(before == row["before"], "cleanup_baseline_mismatch: " + name)

    details = dict(original_classification=record["route"]["classification"],
                   classification="recoverable_local_cleanup", receipt=pin(proof), candidate=pin(delta), epoch=generation,
                   reviewer=proof["actor"], decision=proof["decision"], reason=proof["reason"], files=len(rows))
    if event:
        require(all(event[k] == v for k, v in details.items()), "cleanup_receipt_changed")
    return details


def current(state):
    return next((e for e in reversed(state["events"]) if e["kind"] == KIND), None)


def checked(root, config, record, state, delta, *, historical=False):
    event = current(state)
    if not event:
        return None
    check_proof(root, config, record, state, delta, event["previous"], event, historical=historical)
    return event


def prepare(root, config, record, state, delta):
    event = current(state)
    if event:
        try:
            checked(root, config, record, state, delta)
            return None
        except ValueError:
            # 旧回执撤回或过期后，只有针对当前链头的全新核验可以追加。
            pass
    details = check_proof(root, config, record, state, delta, state["head"])
    return dict(details, at=datetime.now(timezone.utc).isoformat())
