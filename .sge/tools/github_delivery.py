"""仅核实用户指定的 GitHub 分支是否收到了这次提交。只读，不执行推送。"""
import json
import re
import subprocess
from datetime import datetime, timezone
from . import changes, inventory, action_proof
from .common import digest, encoded, load, require

KEY = "github_readback"
TARGET = re.compile(r"([A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*):(refs/heads/[A-Za-z0-9][A-Za-z0-9_./-]*)")
LOCAL = {"本地核验版本","本地检查","本地提交","本地验证","本地测试","离线检查","local check","local commit"}
RESULT = {"回读远端提交","核对远端提交","核对 GitHub 分支提交","verify GitHub branch commit"}


def location(value):
    m = TARGET.fullmatch(value or "")
    require(m and ".." not in value and "//" not in value and not value.endswith(("/", ".", ".lock")),
            "github_target_required: 需明确 owner/repo:refs/heads/branch")
    return m.groups()


def local_items(plan, external):
    keys = plan.get("local_items", [])
    if not keys:
        return set()
    indices = {"R"+str(i): v for i,v in enumerate(plan["criteria"],1)}
    require(external and plan["level"]=="local" and len(set(keys))==len(keys)
            and set(keys) < indices.keys(), "local_items_require_mixed_delivery")
    for key in keys:
        text = indices[key]
        require(text.strip() in LOCAL,
                "local_item_has_external_action: "+key)
    return set(keys)


def read(args):
    try:
        return subprocess.run(args, timeout=35, check=True, capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise ValueError("github_readback_failed: 实际查询失败，保留待核") from exc


def live(root, target, head):
    repo, ref = location(target)
    url = changes.git(root, "remote", "get-url", "origin").decode().strip()
    require(url in {prefix+repo+suffix for prefix in ("https://github.com/", "git@github.com:")
                    for suffix in ("", ".git")}, "github_origin_mismatch")
    remote = read(["git", "-C", str(root), "ls-remote", "--exit-code", "origin", ref])
    data = json.loads(read(["gh", "api", "--hostname", "github.com", "repos/"+repo+"/git/ref/"+ref[5:]]))
    require(remote == head+"\t"+ref and data.get("ref")==ref
            and data.get("object",{}).get("type")=="commit" and data["object"].get("sha")==head,
            "github_remote_mismatch: Git、GitHub 分支和本地提交必须一致")
    return {"git":remote,"api":head,"ref":ref,"checked_at":datetime.now(timezone.utc).isoformat()}


def verify(record, item, event, path, proof, root=None):
    target = item.get("target")
    _, ref = location(target)
    text = item["expected"]
    require(item["external"] and item["level"] in ("local","remote") and (event.get("result_only") or
            item.get("authorization") == "用户本次明确授权推送至"+target)
            and text.strip() in RESULT,
            "github_branch_result_only: 仅适用于明确授权的 GitHub 分支提交结果")
    raw = load(path)
    inventory.remote(root, target, path)
    head = raw["commit"]
    require(raw["ref"]==ref and raw.get("github_api",head)==head and head!=record["baseline"]["head"],
            "github_receipt_mismatch")
    for key, expected in (("task",record["id"]),("item",event["item"]),("base",record["baseline"]["head"])):
        require(raw.get(key,expected)==expected,"github_receipt_mismatch")
    if root is not None:
        require(record["baseline"]["head"],"github_baseline_required")
        changes.git(root,"merge-base","--is-ancestor",record["baseline"]["head"],head)
    binding = digest(encoded([record["id"],record["baseline"]["head"],item["authorization"],
                              text,target,event["item"],event["candidate"],event["sha256"],event["previous"]]))
    if proof is None:
        require(root is not None,"github_readback_missing")
        proof = dict(live(root,target,head),binding=binding)
    require(proof["binding"]==binding and proof["api"]==head and proof["git"]==head+"\t"+ref
            and proof["ref"]==ref and action_proof.timestamp(proof["checked_at"]), "github_binding_mismatch")
    return proof
