"""独立复核的取证入口。不得借此关闭旧任务、替换 check 或授予发布权限。"""
import os
from pathlib import Path
import subprocess

from . import board, changes, integrity, journal, knowledge, lifecycle
from .common import digest, encoded, load, require, safe


def tree(root, commit):
    """取 Git 对象原字节和执行位，不依赖索引缓存、文本转换或目标代码。"""
    entries = []
    for entry in changes.git(root, "ls-tree", "-rz", commit).split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        mode, kind, oid = meta.split()
        require(kind == b"blob" and mode in (b"100644", b"100755"), "unsupported_tree_entry")
        entries.append((name.decode(), mode, oid))
    result = {}
    if not entries:
        return result
    data = subprocess.run(["git", "--no-replace-objects", "cat-file", "--batch"],
                          cwd=root, input=b"".join(v + b"\n" for _, _, v in entries),
                          capture_output=True, check=True, timeout=120).stdout
    pos = 0
    for name, mode, oid in entries:
        end = data.index(b"\n", pos)
        actual, kind, size = data[pos:end].split()
        require((actual, kind) == (oid, b"blob"), "unexpected_git_object")
        pos = end + 1 + int(size)
        require(data[pos:pos+1] == b"\n", "incomplete_git_object")
        result[name] = ("x:" if mode == b"100755" else "f:") + digest(data[end+1:pos])
        pos += 1
    require(pos == len(data), "trailing_git_object")
    return result


def snapshot(root):
    result = {}
    for parent, dirs, files in os.walk(root, onerror=raise_error):
        folder = Path(parent)
        if folder == root:
            if ".git" in dirs:
                dirs.remove(".git")
            if ".git" in files:
                files.remove(".git")
        for name in dirs + files:
            require(not (folder/name).is_symlink(), "linked_candidate")
        for name in files:
            path = (folder/name).relative_to(root).as_posix()
            result[path] = changes.identity(root, path)
    return result


def raise_error(exc):
    raise exc


def difference(before, after):
    return {p: [before.get(p), after.get(p)] for p in sorted(before.keys() | after.keys())
            if before.get(p) != after.get(p)}


def sessions(root, source, shared, current, sid):
    _, rows, _ = board.read(root, shared, source)
    board.plans(root, rows)
    require(sid in rows and rows[sid][1][3] in ("doing","done"), "missing_review_task")
    for path in current:
        if path.startswith(changes.BATCH):
            require(path.split("/")[2] in {"Goal-"+key for key in rows}, "orphan: "+path)
    tasks, participants, closed, starts = {}, set(), {}, {}
    for key, (_, row) in rows.items():
        dest, record = lifecycle.record_for(root,key,row)
        task = tasks[key] = dict(state=row[3], original=digest(encoded(record)))
        if record.get("manual"):
            require(key != sid, "machine_review_task_required")
            continue
        require("plan" in record, "legacy_review_requires_continuation")
        if key == sid:
            require(record["route"]["high"], "high_risk_review_required")
        state, final = lifecycle.verify_pages(dest,record,row)
        participants.add(record["builder"])
        participants.update(e["owner"] for e in state["events"] if e["kind"] == "record")
        start = starts[key] = record["baseline"]
        changes.git(root, "merge-base", "--is-ancestor", changes.revision(root,start["head"]), "HEAD")
        task.update(head=state["head"], pending=sorted(state["pending"]), scope=record["scope"],
                    amendments=[e["accept"] for e in state["events"] if e["kind"] == "amend"])
        if final:
            journal.validate_targets(root,dest,record,state,historical=True)
            closed[key] = final["candidate"]
    return tasks, sorted(participants), closed, starts


def history(root, current, closed, starts):
    result = []
    originals = {}
    for key, files in closed.items():
        for name, old in files.items():
            if current.get(name) == old:
                continue
            anchors = []
            for task, start in starts.items():
                if key == task:
                    continue
                commit = start["head"]
                if commit not in originals:
                    originals[commit] = tree(root,commit)
                source = start["existing"].get(name, originals[commit].get(name))
                if old == source:
                    anchors.append(task)
            require(anchors, "missing_prior_snapshot: "+name)
            result.append(dict(task=key, path=name, prior=old, now=current.get(name),
                               matching_baselines=sorted(anchors)))
    return result


def verify(root, dist, manifest, receipt):
    """原件和宿主独立性台账均在两棵树之外。台账由受信宿主提供。"""
    paths = [receipt, Path(os.environ.get("SGE_REVIEW_LEDGER", ""))]
    for path in paths:
        require(path.is_absolute() and path.resolve() == path and path.is_file()
                and path.stat().st_nlink == 1 and root not in path.parents and dist not in path.parents,
                "external_review_required")
    raw = receipt.read_bytes()
    result = load(receipt)
    require(raw == receipt.read_bytes(), "receipt_changed")
    pin = digest(raw)
    attestation = load(paths[1]).get(pin, {})
    actor = result["actor"].strip().casefold()
    require(actor and actor not in {v.strip().casefold() for v in manifest["participants"]}
            and attestation.get("independent") is True and attestation.get("actor")==result["actor"]
            and result["origin"].strip() and attestation.get("origin")==result["origin"],
            "independent_origin_unverified")
    require(result["version"] == 1 and result["binding"] == digest(encoded(manifest))
            and result["base"] == manifest["base"] and result["head"] == manifest["head"]
            and result["task"] == manifest["task"], "review_candidate_mismatch")
    for key in ("distribution", "local"):
        require(result[key] == sorted(manifest[key]), "review_scope_mismatch")
    require(result["open"] == manifest["open"] and result["verdict"] == "verified"
            and result["evidence"].strip() and result["limitations"].strip(), "incomplete_review")
    return pin


def inspect(root, source, shared, args):
    dist = args.distribution.absolute()
    require(dist.resolve()==dist and dist.is_dir() and not dist.is_relative_to(root)
            and not root.is_relative_to(dist), "separate_distribution_required")
    changes.check_index(root)
    require(not changes.git(root,"diff","--cached","--name-only","-z"), "staged_work_pending")
    base, head = changes.revision(root,args.base), changes.head(root)
    require(head and base != head, "different_base_required")
    changes.git(root,"merge-base","--is-ancestor",base,head)
    require(not changes.git(root,"replace","-l"), "replacement_objects")
    before, published = tree(root,base), tree(root,head)
    require(snapshot(dist)==published, "distribution_drift")
    template_id = integrity.template(dist)
    require(set(load(dist/integrity.LIST)) == set(published), "distribution_inventory")
    current = snapshot(root)
    local = difference(published,current)
    require(all(p.startswith(("Dashboard/", "kb/data/architecture/")) or p=="BM-SGE.project.md"
                for p in local), "uncommitted_product_change")
    knowledge.render(root,check=True)
    tasks, people, closed, starts = sessions(root,source,shared,current,args.id)
    manifest = dict(version=1, task=args.id, base=base, head=head, template=template_id,
                    distribution=difference(before,published), local=local,
                    history=history(root,current,closed,starts), sessions=tasks, participants=people,
                    open=sorted(k for k,v in tasks.items() if v["state"] in ("doing","todo")))
    pin = verify(root,dist,manifest,args.receipt) if args.receipt else None
    require(head==changes.head(root) and snapshot(root)==current and snapshot(dist)==published,
            "review_inputs_changed")
    return dict(reading="清单保留登记与父项待办。逐项 resume 核对当前分项、未交付和阻断。",
                manifest=manifest, binding=digest(encoded(manifest)), receipt=pin,
                status="scope_reviewed" if pin else "pending_independent_review",
                tasks_closed=False, may_publish=False)
