"""只读回查同项目明确使用的事实。历史判定、候选和权限均不在这里修改。"""
import re

from .common import digest, encoded, load, require, safe
from .verification import pin

KEY = "sge_fact_v1"
SHA = re.compile("[a-f0-9]{64}")
ITEM = re.compile(r"S-[0-9]{3,}/(?:P-)*(?:R|M|F)[1-9][0-9]*")
MARK = re.compile(r"<!-- facts:([a-f0-9,S-]+) -->")


def text(value):
    return isinstance(value, str) and value.strip() == value and 0 < len(value) <= 512


def hashes(values):
    return (isinstance(values, list) and all(isinstance(x, str) and SHA.fullmatch(x) for x in values)
            and len(set(values)) == len(values))


def binding(dest, event, target):
    """只在写入时明确选择的记录上读证据。来源沿原验收项，不接受任意路径。"""
    raw = safe(dest, event["evidence"])
    require(digest(raw.read_bytes()) == event["sha256"], "fact_evidence_changed")
    data = load(raw)
    f = data.get(KEY) if isinstance(data, dict) else None
    require(isinstance(f, dict) and len(data) > 1 and text(f.get("basis")) and
            set(f) <= {"basis", "field", "version", "uses", "change", "respond", "retests"},
            "fact_binding_invalid")
    uses = f.get("uses", {})
    require(isinstance(uses, dict) and all(ITEM.fullmatch(k) and
            (v is None or isinstance(v, str) and SHA.fullmatch(v)) for k, v in uses.items()),
            "fact_dependency_invalid")
    require((bool(uses) and "field" not in f and "version" not in f) or
            (not uses and text(f.get("field")) and "version" in f and
             (f["version"] is None or text(f["version"]))), "fact_source_required")
    require(hashes(f.get("respond", [])) and hashes(f.get("retests", [])), "fact_reference_invalid")
    if event["outcome"] == "passed":
        require("change" not in f and "respond" not in f, "fact_failure_required")
    else:
        require("retests" not in f and ("change" in f) != bool(f.get("respond")),
                "fact_failure_reference_required")
    if "change" in f:
        c = f["change"]
        require(not uses and isinstance(c, dict) and set(c) == {"prior", "to"} and
                text(c["prior"]) and SHA.fullmatch(c["prior"]) and text(c["to"]) and
                f["version"] and c["to"] != f["version"], "fact_change_invalid")
    return dict(f, source=target["source"])


def index(events):
    # 主表只存选取相关原号所需的摘要和编号。以下仍逐号核对原件、事件及指针。
    keys = set()
    for e in events:
        if KEY in e:
            f = e[KEY]
            if "field" in f:
                keys.add(pin([f["source"], f["field"]]))
            keys.update(k.split("/")[0] for k in f.get("uses", {}))
    return " <!-- facts:" + ",".join(sorted(keys)) + " -->" if keys else ""


def group(rows, sid, state):
    tags = {}
    for name, (_, row) in rows.items():
        m = MARK.search(row[7])
        if m:
            tags[name] = set(m[1].split(",")) | {name}
    own = index(state["events"])
    if not own:
        return set()
    connected = set(MARK.search(own)[1].split(",")) | {sid}
    while True:
        before = len(connected)
        for values in tags.values():
            if connected & values:
                connected.update(values)
        if len(connected) == before:
            return connected.intersection(tags) | {sid}


def case(event):
    return event["entry"], event["input"]


def validate_new(event, state):
    """同一项的事实链固定样本。更正须能回指原用例或前一次更正。"""
    f = event[KEY]
    prior = [e for e in state["events"] if e["kind"] == "record" and e["item"] == event["item"]]
    bound = [e for e in prior if KEY in e]
    if bound:
        first = bound[0]
        require(case(first) == case(event) and first[KEY].get("field") == f.get("field")
                and first[KEY]["source"] == f["source"]
                and set(first[KEY].get("uses", {})) == set(f.get("uses", {})), "fact_case_changed")
    if "change" in f:
        c = f["change"]
        old = next((e for e in prior if pin(e) == c["prior"]), None)
        # 无标记原件的版本只取首次显式更正。重送和分叉仍须核同一旧通过。
        require(old and case(old) == case(event), "fact_prior_mismatch")
        if KEY in old:
            source_version = (old[KEY].get("version") if old["outcome"] == "passed"
                              else old[KEY].get("change", {}).get("to"))
        else:
            initial = bound[0][KEY] if bound else f
            require(old["outcome"] == "passed" and initial.get("change", {}).get("prior") == c["prior"],
                    "fact_prior_mismatch")
            source_version = initial["version"]
        require(source_version == f["version"], "fact_prior_mismatch")
        if any(e[KEY].get("change") == c and e[KEY]["version"] == f["version"] and
               e[KEY]["basis"] == f["basis"] for e in bound):
            return False
    require(not any(e["sha256"] == event["sha256"] or e["evidence"] == event["evidence"]
                    for e in prior), "fact_evidence_reuse")
    if f.get("retests"):
        require(event.get("before") and set(f["retests"]) <=
                {pin(e) for e in bound if e["outcome"] != "passed"}, "fact_retest_mismatch")
    return True


def scope_id(record, events):
    from . import scope
    return pin(scope.current_scope(record, events)) if "intent" in record else None


def collect(project, rows, sid, rec, state):
    from . import lifecycle
    nodes = {}
    for name in sorted(group(rows, sid, state)):
        record, saved = rec, state
        if name != sid:
            row = rows[name][1]
            dest, record = lifecycle.record_for(project, name, row)
            saved, _ = lifecycle.verify_pages(dest, record, row)
        revision = scope_id(record, saved["events"])
        for event in saved["events"]:
            if event["kind"] != "record":
                continue
            key = name + "/" + event["item"]
            if KEY in event:
                target = saved["items"][event["item"]]
                if key not in nodes:
                    nodes[key] = dict(owner=target["owner"], events=[], scope=revision, head=saved["head"],
                                      status=target["status"], archived=rows[name][1][3] == "done")
                nodes[key]["events"].append(event)
            if key in nodes and case(event) == case(nodes[key]["events"][0]):
                nodes[key]["latest"] = event
    return nodes


def describe(nodes):
    changes = {}
    for key, node in nodes.items():
        for event in node["events"]:
            f = event[KEY]
            if "change" in f:
                c = f["change"]
                # 同一变更可以有多个原号分别作证。按版本建边，保留每份可核引用。
                line = changes.setdefault((f["source"], f["field"]), {})
                line.setdefault((f["version"], c["to"]), []).append(dict(
                    origin=key, event=pin(event), evidence=event["sha256"], old=f["version"],
                    new=c["to"], reason=event["observed"], basis=f["basis"], prior=c["prior"],
                    source=f["source"], field=f["field"]))

    def correction(row):
        return row["source"], row["field"], row["old"], row["new"], row["basis"]

    results = {}

    def visit(key, path):
        if key in results:
            return results[key]
        if key in path or key not in nodes:
            return dict(status="unknown", changes=[], reason="循环依赖" if key in path else "缺上游原件")
        node = nodes[key]
        events = node["events"]
        last = events[-1]
        f = last[KEY]
        used = f.get("uses", {})
        issues, waiting, related = [], [], {}
        if last.get("fact_scope") != node["scope"] or node["status"] in ("replaced", "deferred"):
            issues.append("核对当前有效范围与原项")
        if used:
            for parent, stamp in used.items():
                upstream = visit(parent, path | {key})
                related.update({x["event"]: x for x in upstream["changes"]})
                if upstream["status"] == "unknown":
                    issues.append(parent + " " + upstream["reason"])
                if not stamp or not any(pin(e) == stamp and e["outcome"] == "passed"
                                        for e in nodes.get(parent, {}).get("events", [])):
                    issues.append(parent + " 结果引用缺失或不符")
                elif (upstream["status"] == "recheck" or stamp != pin(nodes[parent]["latest"])
                      or nodes[parent]["status"] != "passed"):
                    waiting.append(parent + " 须先核最新结果并重新使用")
        else:
            line = changes.get((f["source"], f["field"]), {})
            for group in line.values():
                related.update({x["event"]: x for x in group})
                if len({x["basis"] for x in group}) > 1:
                    issues.append("同一版本更正的依据不一致")
            if not f["version"]:
                issues.append("事实版本待核")
            if line:
                edges = {old: new for old, new in line}
                ends = set(edges.values()) - set(edges)
                start = set(edges) - set(edges.values())
                seen = set()
                version = next(iter(start), None)
                while version in edges and version not in seen:
                    seen.add(version)
                    version = edges[version]
                if (len(ends) != 1 or len(start) != 1 or len(seen) != len(line)
                        or version not in ends or f["version"] not in seen | ends):
                    issues.append("版本冲突、循环或缺少中间依据")
                elif f["version"] != version:
                    waiting.append("按更正后的版本重算")
        failures = {pin(e): e for e in events if e["outcome"] != "passed"}
        proof = set(f.get("retests", []))
        covered = set()
        for stamp in proof.intersection(failures):
            linked = failures[stamp][KEY]
            if "change" in linked:
                covered.add(stamp)
            covered.update(linked.get("respond", []))
        # 每轮须有已核的原件。等价只用于覆盖比较，不能抵扣本号留下的任何一次失败。
        required = {correction(x) for x in related.values()}
        confirmed = {correction(related[stamp]) for stamp in covered.intersection(related)}
        if related and (not required <= confirmed or not set(failures) <= proof or
                        last["outcome"] != "passed" or last != node["latest"]):
            waiting.append("逐轮留错并按原入口、原输入和新证复验")
        if any(set(e[KEY].get("respond", [])) - set(related) for e in events):
            issues.append("更正原件待核")
        status = "unknown" if issues else "recheck" if waiting else "verified" if related else "bound"
        row = dict(item=key, owner=node["owner"], status=status, archived=node["archived"],
                   action=("查原件、来源版本和依赖" if issues else "原号同例复验" if waiting else "保留依据"),
                   basis=f["basis"], scope=node["scope"], head=node["head"],
                   source=f["source"], field=f.get("field"), version=f.get("version"), uses=used,
                   changes=list(related.values()), failures=list(failures), evidence=last["sha256"],
                   result=pin(last), reason="，".join(issues + waiting), retests=sorted(proof))
        results[key] = row
        return row

    for key in nodes:
        visit(key, set())
    return results


def review(project, rows, sid, rec, state):
    if not any(KEY in e for e in state["events"]):
        return None
    items = describe(collect(project, rows, sid, rec, state))
    waiting = [key for key, row in items.items() if key.startswith(sid + "/")
               and row["status"] in ("unknown", "recheck")]
    return dict(items=items, waiting=waiting, coverage="仅列已显式绑定的事实及依赖，未登记关系需另核")


def present(result, review):
    """限制只作用于当前读回，不参与原决定、完成件或交接包摘要。"""
    if not review:
        return result
    result["fact_review"] = review
    if review["waiting"]:
        note = "事实更正或依赖待核，原页只供追溯。按原号核对 " + "、".join(review["waiting"])
        result["next"] = note
        if "intent_check" in result:
            result["intent_check"] = note
        for obj in (result, result.get("assessment", {})):
            for key in ("boundary", "current_scope"):
                b = obj.get(key)
                if b:
                    obj[key] = dict(b, can_finish=False, next=note,
                                    blockers=b.get("blockers", []) + ["fact_recheck_required"])
    return result
