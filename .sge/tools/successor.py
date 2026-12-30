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
    require(sid in rows and rows[sid][1][3] in ("doing","done"), "missing_review_task")
    tasks, participants, closed, starts = {}, set(), {}, {}
    for key, (_, row) in rows.items():
        task = tasks[key] = dict(state=row[3])
        # 本次核验对象必须可重放。其他任务仅提供历史线索，问题单列供执行者核查。
        try:
            dest, record = lifecycle.record_for(root,key,row)
            task["original"] = digest(encoded(record))
            if record.get("manual"):
                require(key != sid, "machine_review_task_required")
                task["observation"] = "manual"
                continue
            require("plan" in record, "legacy_review_requires_continuation")
            if key == sid:
                require(record["route"]["high"], "high_risk_review_required")
            state, final = lifecycle.verify_pages(dest,record,row)
            start = record["baseline"]
            changes.git(root, "merge-base", "--is-ancestor", changes.revision(root,start["head"]), "HEAD")
            if final:
                journal.validate_targets(root,dest,record,state,historical=True)
                closed[key] = final["candidate"]
            starts[key] = start
            if key == sid:
                participants.add(record["builder"])
                participants.update(e["owner"] for e in state["events"] if e["kind"] == "record")
            task.update(head=state["head"], pending=sorted(state["pending"]), scope=record["scope"],
                        amendments=[e["accept"] for e in state["events"] if e["kind"] == "amend"])
        except (KeyError, IndexError, TypeError, ValueError, OSError) as exc:
            if key == sid:
                raise
            task.update(observation="unknown", reason=str(exc))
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
            result.append(dict(task=key, path=name, prior=old, now=current.get(name),
                               matching_baselines=sorted(anchors),
                               observation="matched" if anchors else "missing_prior_snapshot"))
    return result


def verify(root, dist, manifest, receipt):
    """仅核对意见原件和本次候选，不认证提供者身份。"""
    path = receipt.absolute()
    require(path.resolve() == path and path.is_file() and path.stat().st_nlink == 1
            and dist not in path.parents and (root not in path.parents or
            path == board.batch(root, manifest["task"])/"successor-review.json"),
            "invalid_review_receipt")
    raw = path.read_bytes()
    result = load(path)
    require(raw == path.read_bytes(), "receipt_changed")
    pin = digest(raw)
    actor = result["actor"].strip().casefold()
    require(actor and actor not in {v.strip().casefold() for v in manifest["participants"]}
            and result["origin"].strip(), "independent_origin_unverified")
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
    # 本项意见不递归绑定自身。禁止借回执参数排除任意产品文件或已发布内容。
    review = board.batch(root,args.id)/"successor-review.json"
    if review.is_file():
        name = review.relative_to(root).as_posix()
        require(name not in published, "review_receipt_in_distribution")
        local.pop(name, None)
    require(all(p.startswith(("Dashboard/", "kb/data/architecture/")) or p=="BM-SGE.project.md"
                for p in local), "uncommitted_product_change")
    knowledge.render(root,check=True)
    tasks, people, closed, starts = sessions(root,source,shared,current,args.id)
    manifest = dict(version=1, task=args.id, base=base, head=head, template=template_id,
                    distribution=difference(before,published), local=local,
                    history=history(root,current,closed,starts), sessions=tasks, participants=people,
                    open=sorted(k for k,v in tasks.items() if v["state"] in ("doing","todo","paused")))
    pin = verify(root,dist,manifest,args.receipt) if args.receipt else None
    require(head==changes.head(root) and snapshot(root)==current and snapshot(dist)==published,
            "review_inputs_changed")
    if pin:
        require(pin == digest(args.receipt.read_bytes()), "receipt_changed")
    return dict(reading="执行者核查历史缺口和真实影响。意见文件只核对内容和候选，不能认证独立人员身份。",
                identity_verified=False, global_verified=False,
                manifest=manifest, binding=digest(encoded(manifest)), receipt=pin,
                status="scope_reviewed" if pin else "pending_independent_review",
                tasks_closed=False, may_publish=False)
