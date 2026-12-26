"""固定实验材料的离线判断。预留是提案，必须由宿主按 head 原子追加后才能使用。"""
import hashlib
from .evidence_checks import DATA_ERRORS, _check, _key, _names, _text


def fingerprint(value):
    return hashlib.sha256(_key(value).encode("utf-8")).hexdigest()


def _integer(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError
    return value


def _budget(c):
    rules, history, requests = c["rules"], c["history"], c["request"]
    if not isinstance(history, list) or not isinstance(requests, list):
        raise ValueError
    head = fingerprint([rules, history])
    if head != c["head"]:
        raise ValueError
    scope = rules["scope"]
    _text(scope, rules["source"])
    balance = _integer(rules["limit"])
    objects = {k: _integer(v) for k, v in rules["objects"].items()}
    if not objects:
        raise ValueError
    _text(*objects)
    attempts = _integer(rules["attempts"])
    pending, seen, proposed, denied, overruns = {}, set(), [], [], []
    def eligible(event):
        key, obj, cap = event["id"], event["object"], _integer(event["cap"], 1)
        _text(key, obj)
        return (key not in seen and len(seen) < attempts and cap <= balance
                and cap <= objects[obj] and not overruns)

    def take(event):
        nonlocal balance
        key, obj, cap = event["id"], event["object"], event["cap"]
        pending[key] = (obj, cap)
        seen.add(key)
        balance -= cap
        objects[obj] -= cap

    for event in history:
        if event["scope"] != scope:
            raise ValueError
        key = event["id"]
        if event["kind"] == "reserve":
            if not eligible(event):
                raise ValueError
            take(event)
        elif event["kind"] == "receipt":
            _text(event["ref"])
            obj, cap = pending.pop(key)
            delta = cap - _integer(event["used"])
            if delta < 0:
                overruns.append(key)
            balance += delta
            objects[obj] += delta
        else:
            raise ValueError
    current, available = balance, objects.copy()
    unresolved = sorted(pending)
    for item in requests:
        if not unresolved and eligible(item):
            event = dict(kind="reserve", scope=scope, id=item["id"], object=item["object"], cap=item["cap"])
            proposed.append(event)
            take(event)
        else:
            denied.append(item["id"])
    if overruns:
        check = _check("A18", "fail", "实际消费超过预留，撤回依赖结论", overruns)
    elif unresolved:
        check = _check("A18", "unknown", "缺回执，保留预留并暂停后续调用", unresolved)
    elif denied:
        check = _check("A18", "fail", "任务、对象、次数或重复编号限制", denied)
    elif proposed:
        check = _check("A18", "unknown", "待原子写入预留、独立授权与回执")
    else:
        check = _check("A18", "pass", "已按完整历史对账")
    return check, dict(remaining=current, objects=available, reservations=proposed, denied=denied,
                       projected_remaining=balance, projected_objects=objects,
                       pending=unresolved, attempts_left=attempts-len(seen), head=head,
                       proposed_head=fingerprint([rules, history + proposed]))


def _sampling(c):
    p, samples = c["plan"], c["samples"]
    if not isinstance(samples, list) or fingerprint(p) != c["frozen"] or p["candidate"] != c["candidate"]:
        raise ValueError
    _text(*(p[k] for k in ("baseline", "blind", "cache", "order", "unknown", "stop", "fixed")))
    debug, cases, groups = _names(p["debug"], True), _names(p["holdout"]), _names(p["controls"])
    if cases & debug or len(groups) < 2:
        raise ValueError
    minimum = _integer(p.get("minimum", 0))
    repeats = _integer(p.get("repeats", 1), 1)
    expected = {(x, g, i) for x in cases for g in groups for i in range(1, repeats + 1)}
    seen, contexts, unknown, contaminated = set(), set(), [], []
    for sample in samples:
        pair = sample["case"], sample["group"], _integer(sample.get("repeat", 1), 1)
        ctx = sample["context"]
        _text(ctx, sample["ref"])
        if (pair not in expected or pair in seen or ctx in contexts or sample["feedback"] is not False
                or sample["cache"] is not False or sample["fixed"] != p["fixed"]
                or sample["candidate"] != c["candidate"]):
            contaminated.append(sample["ref"])
        seen.add(pair)
        contexts.add(ctx)
        if sample["status"] not in ("pass", "fail"):
            unknown.append(sample["ref"])
    stats = dict(denominator=len(expected), observed=len(expected & seen),
                 missing=sorted(map(list, expected-seen)), unknown=unknown, contaminated=contaminated,
                 failures=[s["ref"] for s in samples if s["status"] == "fail"])
    if contaminated:
        check = _check("A17", "fail", "样本、隔离或对照条件变化，另立轮次", contaminated)
    elif unknown or seen != expected or len(seen) < minimum:
        check = _check("A17", "unknown", "样本不足或无法判定，保留原分母", unknown)
    else:
        check = _check("A17", "pass", "采样完整，失败仍计入；不推断效果")
    return check, dict(sampling=stats)


def _replay(c):
    rows = c["replay"]
    if not isinstance(rows, list) or not rows:
        raise ValueError
    results = []
    for row in rows:
        _text(row["config"], row["request"], row["ref"])
        expected, response, output = [_key(row[k]) for k in ("expected", "response", "output")]
        results.append(dict(ref=row["ref"], candidate=row["candidate"] == c["candidate"],
                            answer_generation=expected == response, generation_runtime=response == output,
                            answer_runtime=expected == output))
    ok = fingerprint(rows) == c["replay_digest"] and all(all(r.values()) for r in results)
    return _check("A19", "pass" if ok else "fail",
                  "仅固定件一致，不证明在线稳定" if ok else "原件摘要、候选、答案、生成或运行输出有差异",
                  [r["ref"] for r in results]), dict(comparisons=results)


def metrics(rows):
    """比值按分子分母求和。成本与用户先发现按任务保留，不把缺样本填成零。"""
    result = {}
    for key in ("timely", "missed", "false_block", "coverage", "handoff"):
        total = count = 0
        for row in rows:
            if key in row:
                n, d = row[key]
                if _integer(n) > _integer(d):
                    raise ValueError
                count += n
                total += d
        result[key] = count / total if total else None
        result[key + "_counts"] = [count, total]
    for key in ("cost", "user_first"):
        result[key] = [row.get(key) for row in rows]
    return result


def evaluate(context):
    checks = []
    out = dict(version=1, checks=checks, may_publish=False, ready=False, reservations=[])
    try:
        if type(context["version"]) is not int or context["version"] != 1:
            raise ValueError
        _text(context["candidate"])
    except DATA_ERRORS:
        checks.append(_check("context", "unknown", "版本或候选缺失"))
        return out
    for name, fn in (("A17", _sampling), ("A18", _budget), ("A19", _replay)):
        try:
            check, details = fn(context)
            out.update(details)
            checks.append(check)
        except DATA_ERRORS:
            checks.append(_check(name, "unknown", "输入、冻结摘要或历史不完整"))
    if "sampling" not in out or checks[0]["status"] == "fail":
        # 计划变化时只保留已记账余额，不给出可写回的新预留。
        out["reservations"] = []
        for key in ("proposed_head", "projected_remaining", "projected_objects"):
            out.pop(key, None)
    out["ready"] = all(r["status"] == "pass" for r in checks)
    return out
