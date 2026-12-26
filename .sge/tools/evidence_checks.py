"""只读核验已由宿主取证的事实。规则和决定来自受信侧，候选不能提供。"""
import json
import hashlib


def _key(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def oracle_digest(oracle):
    """仅定位修订和冲突分类可变。摘要须从首次批准记录读取。"""
    material = {k: v for k, v in oracle.items() if k not in ("locator", "conflict")}
    return hashlib.sha256(_key(material).encode("utf-8")).hexdigest()


def _text(*values):
    if not all(isinstance(x, str) and x.strip() for x in values):
        raise ValueError


def _names(values, empty=False):
    if not isinstance(values, list) or not (values or empty):
        raise ValueError
    _text(*values)
    if len(values) != len(set(values)):
        raise ValueError
    return set(values)


def _check(name, status, reason, refs=()):
    ok = status == "pass"
    return dict(id=name, status=status, reason=reason, evidence=list(refs),
                blocks=[] if ok else [name], next="保留原件" if ok else "按原因补证并同例复核")


def _same(mode, left, right):
    if mode == "exact":
        return _key(left) == _key(right)
    if mode == "set" and isinstance(left, list) and isinstance(right, list):
        # 只放宽顺序。重复、守卫和嵌套关系仍须保留。
        return sorted(map(_key, left)) == sorted(map(_key, right))
    raise ValueError


def _claim(c, name):
    rule = c["rules"][name]
    case, oracle = rule["case"], rule["oracle"]
    refs = []
    def result(status, reason):
        return _check(name, status, reason, refs)

    _text(*(case[k] for k in ("entry", "environment", "role", "substitute", "layer")),
          oracle["source"], rule["stage"])
    if case["input"] is None or case["input"] == "":
        return result("unknown", "未固定输入")
    if oracle["origin"] not in ("contract", "business", "approved_sample"):
        return result("fail", "预期来源不独立，改名不能消除派生关系")
    refs.append(oracle["source"])
    if oracle["conflict"] not in ("none", "fixture_locator", "implementation"):
        return result("unknown", "业务预期变化须先由有权者重新冻结")
    if rule["oracle_digest"] != oracle_digest(oracle):
        return result("fail", "首次冻结的答案、来源或反例已变")
    if case["layer"] in ("runtime", "integration", "production") and case["substitute"] != "none":
        return result("unknown", "替代环境不能证明真实运行")
    expected = oracle["expected"]
    mode = oracle["mode"]
    if not _same(mode, expected, oracle["good"]) or _same(mode, expected, oracle["bad"]):
        return result("fail", "验证器未区分已知好坏例")
    rows = [e for e in c["evidence"] if e["id"] == name]
    if len(rows) != 1:
        return result("unknown", "缺少唯一当前观察")
    row = rows[0]
    _text(row["ref"])
    refs.append(row["ref"])
    if (row["digest"] != c["candidate"]["digest"] or _key(row["case"]) != _key(case)
            or row["reached"] is not True or row["stage"] != rule["stage"]):
        return result("unknown", "未到达同版本、同身份、同层次的指定入口")
    times = [oracle["frozen"], row["at"]]
    if "repair" in rule:
        repair = rule["repair"]
        history = [e for e in c["history"] if e["id"] == name]
        first = min(history, key=lambda e: e["at"])
        if len({e["at"] for e in history}) != len(history):
            return result("unknown", "尝试序号重复，无法确认首败")
        _text(first["ref"], repair["before"])
        refs.append(first["ref"])
        if (first["reached"] is not True or _key(first["case"]) != _key(case)
                or first["digest"] != repair["before"] or first["digest"] == row["digest"]
                or _key(first["actual"]) != _key(repair["failure"])
                or _same(mode, expected, first["actual"])
                or first["ref"] == row["ref"]):
            return result("fail", "首败与约定现象不符或未区分修复前后")
        times[1:1] = [first["at"], c["facts"]["fix"]]
    if not all(type(t) is int for t in times) or not all(a < b for a, b in zip(times, times[1:])):
        return result("unknown", "预期、首败、修复、复验顺序不成立")
    if not _same(mode, expected, row["actual"]):
        return result("fail", "实际结果与独立预期不符")
    required = _names(rule["required"])
    reports = row["reports"]
    if "fail" in reports.values():
        return result("fail", "存在失败检查")
    missing = sorted(k for k in required if reports.get(k) != "pass")
    if missing:
        return result("unknown", "必做项未通过 " + "、".join(missing))
    _text(*row["advice"].values())
    for key, status in reports.items():
        if status != "pass" and (status != "warning" or key not in row["advice"]):
            return result("unknown", "报告含未处置的提示或未知结果")
    return result("pass", "仅支持指定层次 " + case["layer"])


def _coverage(s, digest):
    def pairs(table):
        if not table:
            raise ValueError
        _text(*table.keys())
        return {(p, child) for p, children in table.items() for child in _names(children)}
    parents = s["parents"]
    expected, listed = pairs(parents), pairs(s["catalog"])
    executed, seen = set(), set()
    valid = s["digest"] == digest
    for run in s["runs"]:
        p = run["parent"]
        _text(run["ref"])
        if (not valid or p not in parents or run["validator"] != p
                or run["passed"] is not True or p in seen):
            valid = False
            continue
        seen.add(p)
        executed.update((p, child) for child in _names(run["markers"], empty=True))
    counts = dict(parents=[len(seen), len(parents)], children=[len(executed & expected), len(expected)],
                  missing=sorted(map(list, expected - listed)), extra=sorted(map(list, listed - expected)),
                  unobserved=sorted(map(list, expected - executed)),
                  unexpected=sorted(map(list, executed - expected)))
    ok = valid and expected == listed == executed
    return counts, _check("A15-16", "pass" if ok else "fail",
                          "父子判定一致" if ok else "检查父判定、目录和子例标记")


def _manual(m):
    _text(*(m[k] for k in ("command", "documented", "version", "policy", "example", "scope")))
    tested = _names(m["tested"])
    ok = (isinstance(m["args"], str) and {m["command"], m["documented"]} <= tested
          and m["documented"] in (m["command"], m.get("alias")))
    spec = {k: m[k] for k in ("args", "version", "policy", "example", "scope")}
    for command in (m["command"], m["documented"]):
        if _key(m["observed"].get(command)) != _key(spec):
            ok = False
    return _check("A14", "pass" if ok else "fail", "已验证说明入口" if ok else "说明或别名未验证")


def _decision(c, ready):
    target, d = c["target"], c.get("decision")
    _text(target["name"], target["scope"])
    if not d:
        return _check("A21", "unknown", "缺正式目标决定")
    _text(d["actor"], d["ref"])
    ok = (ready and d["verified"] is True and d["blocks"] == []
          and _key(d["target"]) == _key(target) and _key(d["candidate"]) == _key(c["candidate"]))
    return _check("A21", "pass" if ok else "fail",
                  "决定与证据匹配，操作另核授权" if ok else "版本、目标、决定或前置检查不符", [d["ref"]])


DATA_ERRORS = (TypeError, KeyError, ValueError, AttributeError, RecursionError, IndexError)


def evaluate(context):
    """ready 仅指所选检查齐备。调用方必须从冻结合同选择检查。"""
    checks = []
    out = dict(version=1, checks=checks, may_publish=False, ready=False)
    try:
        c = context
        if type(c["version"]) is not int or c["version"] != 1:
            raise ValueError
        _text(*(c["candidate"][k] for k in ("base", "tree", "path", "digest")))
        if _names(c["requirements"]) != set(c["rules"]):
            raise ValueError
        for name in c["requirements"]:
            try:
                checks.append(_claim(c, name))
            except DATA_ERRORS:
                checks.append(_check(name, "unknown", "缺少可核实的输入、原件或判定依据"))
        for section in sorted(_names(c["sections"], True)):
            if section not in ("scenarios", "manual", "target") or section not in c:
                checks.append(_check(section, "unknown", "缺必选专项检查"))
        if "scenarios" in c:
            out["coverage"], check = _coverage(c["scenarios"], c["candidate"]["digest"])
            checks.append(check)
        if "manual" in c:
            checks.append(_manual(c["manual"]))
        if "target" in c:
            checks.append(_decision(c, all(x["status"] == "pass" for x in checks)))
        out["ready"] = all(x["status"] == "pass" for x in checks)
    except DATA_ERRORS:
        checks.append(_check("context", "unknown", "版本、要求集合或专项输入不完整"))
    return out
