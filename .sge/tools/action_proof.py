"""新外发通过事件的宿主证明。普通 CLI 无受信宿主，默认拒绝。"""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import json
import re
import unicodedata

from .common import digest, encoded, require, unique


KEY = "action_proof"
MAX_AGE = timedelta(seconds=30)
_HOST_LOOKUP = ContextVar("sge_action_proof_lookup", default=None)
_EVENT_FIELDS = (
    "kind", "owner", "previous", "item", "entry", "input", "observed",
    "outcome", "evidence", "before", "counterexample", "sha256", "candidate",
)
_ITEM_FIELDS = ("expected", "source", "level", "external", "authorization", "target")


@contextmanager
def host_session(lease):
    """宿主进程内的入口。lease 持有授权源的同一撤销锁，直到登记命令退出。"""
    require(_HOST_LOOKUP.get() is None, "action_proof_host_already_bound")
    with lease as lookup:
        require(callable(lookup), "action_proof_host_invalid")
        token = _HOST_LOOKUP.set(lookup)
        try:
            yield
        finally:
            _HOST_LOOKUP.reset(token)


def text(value):
    return (isinstance(value, str) and value and value == value.strip()
            and value.casefold() not in {"待填", "占位", "todo", "tbd", "...", "…", "-", "无", "n/a"}
            and not any(unicodedata.category(char).startswith("C") for char in value))


def target_name(value):
    require(text(value) and unicodedata.normalize("NFC", value) == value,
            "action_proof_target_required")
    return value


def timestamp(value):
    require(isinstance(value, str)
            and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)", value),
            "action_proof_invalid_time")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("action_proof_invalid_time") from exc


def worktree_id(root):
    stat = root.stat()
    return digest(encoded([str(root.resolve()), stat.st_dev, stat.st_ino]))


def binding(record, target, event, worktree):
    require(isinstance(worktree, str) and re.fullmatch(r"[0-9a-f]{64}", worktree),
            "action_proof_worktree_invalid")
    return dict(
        worktree=worktree,
        task=record["id"],
        start=digest(encoded(record)),
        previous=event["previous"],
        item=event["item"],
        requirement=digest(encoded({key: target.get(key) for key in _ITEM_FIELDS})),
        candidate=event["candidate"],
        target=target_name(target.get("target")),
        evidence_sha256=event["sha256"],
        event_sha256=digest(encoded({key: event.get(key) for key in _EVENT_FIELDS})),
    )


def verify(receipt, request, record, target, event, recorded_at):
    require(isinstance(receipt, dict) and receipt.get("version") == 1
            and set(receipt) == {"version", "binding", "grant", "execution", "revocation"}
            and receipt["binding"] == request, "action_proof_binding_mismatch")
    grant, execution, revocation = (receipt[key] for key in ("grant", "execution", "revocation"))
    require(all(isinstance(part, dict) for part in (grant, execution, revocation)),
            "action_proof_incomplete")
    require(set(grant) == {"id", "source", "authorizer", "actor", "action", "target", "scope",
                           "valid_from", "valid_until"}
            and all(text(grant.get(key)) for key in ("id", "source", "authorizer", "actor", "action", "target")),
            "action_proof_grant_required")
    require(not target.get("authorization") or grant["source"] == target["authorization"],
            "action_proof_grant_source_mismatch")
    require(grant["scope"] == {key: request[key] for key in ("task", "item", "requirement", "candidate")}
            and grant["target"] == request["target"]
            and grant["actor"] == event["owner"], "action_proof_grant_scope_mismatch")
    require(set(execution) == {"id", "source", "observer", "actor", "action", "target",
                               "evidence_sha256", "happened_at"}
            and all(text(execution.get(key)) for key in ("id", "source", "observer"))
            and execution["source"] != grant["source"]
            and execution["observer"] not in {record["builder"], event["owner"]}
            and all(execution[key] == grant[key] for key in ("actor", "action", "target"))
            and execution["evidence_sha256"] == request["evidence_sha256"],
            "action_proof_execution_mismatch")
    require(set(revocation) == {"grant_id", "state", "checked_at"}
            and revocation["grant_id"] == grant["id"]
            and revocation["state"] == "active", "action_proof_revocation_unverified")
    start, end = timestamp(grant["valid_from"]), timestamp(grant["valid_until"])
    happened, checked = timestamp(execution["happened_at"]), timestamp(revocation["checked_at"])
    recorded = timestamp(recorded_at)
    require(start <= happened <= checked <= recorded < end, "action_proof_outside_validity")
    require(recorded - checked <= MAX_AGE, "action_proof_stale")
    return dict(source=grant["source"], target=grant["target"])


def create(root, dest, record, target, event):
    lookup = _HOST_LOOKUP.get()
    require(lookup is not None, "action_proof_host_required: 受信宿主未接入，外发可记录为受阻")
    request = binding(record, target, event, worktree_id(root))
    raw = lookup(request.copy(), dest / event["evidence"])
    require(isinstance(raw, bytes), "action_proof_host_invalid")
    receipts = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(receipts, list) and len(receipts) == 1, "action_proof_unique_receipt_required")
    receipt = receipts[0]
    at = datetime.now(timezone.utc).isoformat()
    authority = verify(receipt, request, record, target, event, at)
    return authority, dict(recorded_at=at, receipt=receipt)


def replay(record, target, event):
    saved = event[KEY]
    require(isinstance(saved, dict) and set(saved) == {"recorded_at", "receipt"}
            and isinstance(saved["receipt"], dict)
            and isinstance(saved["receipt"].get("binding"), dict), "action_proof_invalid_history")
    request = binding(record, target, event, saved["receipt"]["binding"].get("worktree"))
    require(event.get("authority") == verify(saved["receipt"], request, record, target,
                                             event, saved["recorded_at"]),
            "action_proof_authority_mismatch")
