"""按当前对象分别判断定稿、实施和验收。这里只核证据结构，角色及来源由执行者核对，工具不认证身份。"""

PHASES = ("semantic", "admission", "acceptance")
RISK = ("standard", "permission", "identity", "money", "state", "promotion")


def present(obj, *fields):
    return all(isinstance(obj.get(k), str) and obj[k].strip() for k in fields)


def decision(facts):
    if any(facts.get(k) is True for k in RISK):
        return "joint"
    if facts.get("dispute") or facts.get("reuse") or facts.get("require_review"):
        return "independent"
    if facts.get("ambiguous"):
        return "decision"
    return "ordinary"


def evaluate(context):
    try:
        return _evaluate(context)
    except (KeyError, TypeError, ValueError, AttributeError):
        return dict(version=1, status="unknown", independent_review=None, may_publish=False,
                    checks=[dict(id=p, status="unknown", reason="证据或版本缺失",
                                 evidence=[], blocks=[p], next="核对原件") for p in PHASES])


def _evaluate(ctx):
    facts, current, author = ctx["facts"], ctx["candidate"], ctx["author"]
    if (type(ctx["version"]) is not int or ctx["version"] != 1 or not isinstance(facts, dict) or not present(ctx, "author")
            or not present(current, "tree", "revision", "base", "scope")
            or not isinstance(ctx["history"], list) or not isinstance(ctx["participants"], list)
            or not set((*RISK,"reuse","ambiguous","dispute","require_review","require_acceptance")) <= facts.keys()
            or any(type(v) is not bool for v in facts.values())
            or facts.get("unknown")):
        raise ValueError
    mode = decision(facts)
    required = set()
    if mode != "ordinary":
        required.add("semantic")
    if mode == "joint":
        required.update(PHASES)
    if facts.get("require_acceptance"):
        required.add("acceptance")
    checks = []
    participants = {s.strip().casefold() for s in [author, *ctx["participants"]]}
    for phase in PHASES:
        status = "unknown" if phase in required else "not_applicable"
        reason = "待审" if phase in required else "未触发专项要求"
        open_issues, replies, refs = {}, {}, []
        for entry in ctx["history"]:
            if entry.get("phase") not in PHASES:
                raise ValueError
            if entry.get("phase") != phase:
                continue
            actor = entry["actor"].strip().casefold()
            kind = entry["kind"]
            matching = entry.get("candidate") == current
            if phase == "acceptance" and "evidence" in ctx:
                from .common import encoded, digest
                matching = (matching and bool(ctx["evidence"])
                            and entry.get("results") == digest(encoded(ctx["evidence"])))
            if kind == "reply":
                if (matching and actor == author.strip().casefold()
                        and present(entry, "issue", "change", "basis") and entry["issue"] in open_issues):
                    replies[entry["issue"]] = entry["basis"]
                continue
            if (kind not in ("review", "recheck", "waiver") or not actor
                    or entry.get("verified") is not True or actor in participants
                    or not present(entry, "source", "understanding", "clause", "counterexample", "opinion")
                    or entry["opinion"].strip().lower() in ("通过", "pass", "同意", "ok")):
                continue
            if kind == "waiver" and (phase != "semantic" or mode != "decision"
                                     or entry.get("coordinator") is not True):
                continue
            verdict = entry.get("verdict")
            if verdict not in ("pass", "block", "pending", "suggestion"):
                raise ValueError
            if verdict == "block" and not present(entry, "issue"):
                raise ValueError
            if verdict == "block":
                open_issues.setdefault(entry["issue"], actor)
                replies.pop(entry["issue"], None)
            if not matching:
                if status == "unknown":
                    reason = "原意见对象已变化，核对工作树与版本"
                continue
            refs.append(entry["source"])
            if kind == "recheck":
                issue = entry["issue"]
                if not (open_issues.get(issue) == actor and issue in replies
                        and entry.get("response") == replies[issue] and verdict == "pass"):
                    continue
                del open_issues[issue]
            if verdict == "pass":
                status, reason = ("exempt", "已说明免审") if kind == "waiver" else ("pass", "已通过")
            elif verdict == "block":
                status, reason = "fail", "需修改"
            elif verdict == "pending":
                status, reason = "unknown", "审查中"
        if open_issues:
            status, reason = "fail", "阻断意见待原审查者复查"
        blocked = status in ("unknown", "fail")
        checks.append(dict(id=phase, status="not_applicable" if status == "exempt" else status,
                           required=phase in required, reason=reason, evidence=refs,
                           issues=sorted(open_issues), blocks=[phase] if blocked else [],
                           next="核对当前对象、意见及处置依据" if blocked else "保留原件"))
    passed = checks[0]["status"] == "pass"
    return dict(version=1, mode=mode, checks=checks, independent_review=passed,
                status="pending" if any(c["blocks"] for c in checks) else "clear",
                may_publish=False)
