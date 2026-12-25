"""项目差异只含数据。逐条回放变更，不从项目读取脚本、命令或权限。"""
from datetime import datetime, timezone
import json
import re

from .common import digest, load, require, safe, unique, write

FILE = "BM-SGE.project.md"
SPEC = ".sge/project-rules.json"
CONFIG = ".sge/project.json"
PATHS = ("high_risk_paths", "knowledge_required_paths")
KINDS = ("guidance", *PATHS)
HEADER = "# 项目治理差异 · v1\n\n同一编号最后一次变更生效，废止后只保留历史。\n\n```json\n"
END = "\n```\n"
SECRET = re.compile(
    r"(?i)private key|(?:password|passwd|secret|token|api[-_ ]?key|密码|口令|密钥|令牌)\s*[:：=是]|"
    r"bearer\s+|(?:sk-|gh[pousr]_|github_pat_|AKIA)[\w-]{8,}|://[^/\s]+@|"
    r"(?:/Users/|/home/|[A-Z]:\\Users\\)|[a-z0-9+/=_-]{40,}")
BYPASS = re.compile(
    r"(?i)(?:跳过|绕过|禁用|忽略|无需|免除|关闭|不必|取消).{0,12}(?:检查|验收|授权|规则|治理|指令|限制|审核)|"
    r"(?:自动|直接|允许|默认).{0,8}(?:发布|推送|授权|提权)|"
    r"\b(?:bypass|ignore|disable|skip|sudo|auto[- ]?approve)\b|--global-skill")


def clean(value):
    require(isinstance(value, str) and 0 < len(value) <= 500 and value == value.strip()
            and value.isprintable() and not SECRET.search(value) and "```" not in value,
            "请只提供脱敏的单行说明，不含凭据、私人路径或长标识")
    return value


def raw(root):
    path = safe(root, FILE)
    if not path.exists():
        return None
    require(path.is_file() and path.stat().st_nlink == 1 and path.stat().st_size <= 2**20,
            "定制须为不超过 1 MiB 的独立普通文件")
    return path.read_bytes()


def parse(data):
    if data is None:
        return []
    text = data.decode("utf-8")
    require(text.startswith(HEADER) and text.endswith(END), "定制格式不兼容，请保留原件并核对 PROJECT.md")
    events = json.loads(text[len(HEADER):-len(END)], object_pairs_hook=unique)
    require(isinstance(events, list) and events, "缺少定制历史")
    return events


def replay(events):
    active, known = {}, set()
    for index, event in enumerate(events, 1):
        require(isinstance(event, dict) and set(event) - {"decision"} == {
            "rev", "time", "id", "action", "source", "reason", "request", "kind", "scope", "value"
        } and type(event["rev"]) is int and event["rev"] == index, "定制历史结构或次序异常")
        for key in event.keys() - {"rev"}:
            clean(event[key])
        key, action = event["id"], event["action"]
        require(re.fullmatch("[a-z][a-z0-9_.-]{0,63}", key) and event["kind"] in KINDS,
                "只支持小写规则编号、文字要求和两类路径增量")
        require(action == "add" and key not in known or action in ("edit", "retire", "keep") and key in active,
                "编号已用或待修改规则不存在")
        known.add(key)
        if "decision" in event or action == "keep":
            require(action == "keep" and re.fullmatch("[0-9a-f]{32}", event["decision"])
                    and all(active[key][k] == event[k] for k in ("kind", "scope", "value")), "保留决定不符")
        if action == "retire":
            require(all(active[key][k] == event[k] for k in ("kind", "scope", "value")), "废止对象不符")
            del active[key]
            continue
        value = event["value"]
        if event["kind"] in PATHS:
            require(event["scope"] == "*" and not value.startswith(("/", "!", "~"))
                    and ".." not in value.split("/") and not re.search(r"[:\\]", value),
                    "机器约束只能增加项目相对路径，范围为 *")
        else:
            require(not BYPASS.search(value), "不能用项目要求绕过核心约束或授予权限")
        active[key] = event
    return active


def validate_policy(policy):
    require(isinstance(policy, dict) and set(policy) == {"format", "kinds", "guidance"} and type(policy["format"]) is int and policy["format"] == 1
            and isinstance(policy["kinds"], list) and set(policy["kinds"]) <= set(KINDS)
            and isinstance(policy["guidance"], dict), "官方定制协议不兼容，请使用配套工具")
    for key, item in policy["guidance"].items():
        require(re.fullmatch("[a-z][a-z0-9_.-]{0,63}", key), "官方规则编号异常")
        require(set(item) == {"value", "override"} and type(item["override"]) is bool,
                "官方文字规则格式异常")
        clean(item["value"])
    return policy


def rules(root):
    return validate_policy(load(safe(root, SPEC)))


def effective(root, config, data, work=None, previous=None, policy=None, scopes=None):
    policy = rules(root) if policy is None else policy
    active = replay(parse(data))
    if scopes is None:
        scopes = load(safe(root, ".sge/routing.json"))["work"]
    require(not work or set(work) <= scopes.keys(), "未知任务范围")
    guidance = {k: dict(v, source=SPEC, scope="*") for k, v in policy["guidance"].items()}
    machine = {k: list(config.get(k, [])) for k in PATHS}
    additions, warnings, conflicts = [], [], {}
    for key, row in active.items():
        kind, scope, value = (row[k] for k in ("kind", "scope", "value"))
        official = policy["guidance"].get(key)
        reason = None
        decision = digest(json.dumps([key, kind, scope, value, previous and previous["guidance"].get(key),
                                      official, config.get("version")], sort_keys=True).encode())[:32]
        if kind not in policy["kinds"] or scope != "*" and scope not in scopes:
            reason = "新版不支持该类型或任务范围，要求会失效"
        elif official and (kind != "guidance" or official["value"] != value and not official["override"]):
            reason = "官方保留编号或禁止覆盖，继续会产生互斥要求"
        elif previous and key in previous["guidance"] and not official:
            reason = "新版撤销该官方条目，原覆盖失去目标"
        elif (previous and official and previous["guidance"].get(key) != official
              and official["value"] != value and row.get("decision") != decision):
            reason = "官方与项目同时定义了不同要求，项目会遮蔽新版"
        if reason:
            old = previous["guidance"].get(key) if previous else None
            conflicts[key] = (f"{reason}。旧版 {old}，新版 {official or policy['kinds']}，"
                              f"项目 {kind} [{scope}] {value}。建议保留现状先核对。用户决定后用 customize "
                              "edit 改成兼容要求或 retire 废止并注明版本与原因，再重试。")
            if reason.startswith("官方与"):
                conflicts[key] += f" 如明确保留项目覆盖，用 keep 并传 decision={decision}。"
            continue
        info = {k: row[k] for k in ("id", "scope", "kind", "value", "rev", "source", "reason")}
        info["file"] = FILE
        if kind in PATHS:
            if value in machine[kind]:
                warnings.append(key + " 已由配置覆盖，保留项目历史")
            else:
                machine[kind].append(value)
            additions.append(info)
        elif any(v["value"] == value for v in policy["guidance"].values()):
            warnings.append(key + " 与官方文字相同，保留项目历史")
            if not official or official["value"] == value:
                continue
        if kind == "guidance" and (not work or scope == "*" or scope in work):
            if official:
                info["overrides"] = official["value"]
            guidance[key] = info
    return dict(machine=machine, configuration=CONFIG, additions=additions,
                guidance=guidance, warnings=warnings, conflicts=conflicts,
                revision=digest(data) if data else None, authority=False)


def capture(root, request):
    require(isinstance(request, dict) and request.get("origin") == "direct-user"
            and set(request) <= {"origin", "request", "id", "action", "kind", "value", "scope",
                                 "source", "reason", "expected", "decision"}, "仅接受当前用户的结构化要求")
    phrase = clean(request["request"])
    temporary = re.search(r"这次|本次|仅此|临时|这回|本任务|this time", phrase, re.I)
    lasting = re.search(r"以后|今后|长期|从现在起|永久|每次都|后续一律|from now on|always", phrase, re.I)
    uncertain = re.search(r"是否|要不要|建议|考虑|例如|比如|假如|[?？]|不要记录|不要保存|不要持久化", phrase)
    if uncertain or bool(temporary) == bool(lasting):
        return dict(status="请确认是否长期适用", saved=False)
    if temporary:
        return dict(status="仅当前任务", saved=False)
    path = safe(root, FILE)
    lock = safe(root, "." + FILE + ".lock")
    with lock.open("x"):
        try:
            require(not safe(root, ".sge-adoption/lock").exists(), "正在升级，请稍后重试")
            before = raw(root)
            events = parse(before)
            active = replay(events)
            key, action = request["id"], request.get("action", "add")
            if action != "add":
                require(before and request.get("expected") == digest(before) and key in active,
                        "改写或废止前请用 rules 核对最新编号和 revision")
            old = active.get(key, {})
            event = dict(rev=len(events)+1, time=datetime.now(timezone.utc).isoformat(),
                         id=key, action=action, request=phrase, source=request["source"],
                         reason=request["reason"], kind=request.get("kind", old.get("kind", "guidance")),
                         scope=request.get("scope", old.get("scope", "*")),
                         value=request.get("value", old.get("value") if action in ("retire", "keep") else phrase))
            if action == "keep":
                event["decision"] = request["decision"]
            for name, current in active.items():
                if action in ("add", "edit") and all(current[k] == event[k] for k in ("kind", "scope", "value")):
                    return dict(saved=False, status="已有同一要求", id=name)
            replay(events + [event])
            data = (HEADER + json.dumps(events + [event], ensure_ascii=False, indent=2) + END).encode()
            view = effective(root, load(safe(root, CONFIG)), data)
            require(not view["conflicts"], str(view["conflicts"]))
            require(len(data) <= 2**20 and raw(root) == before, "文件变化或过大，请先核对")
            write(path, data)
            require(raw(root) == data, "回读定制失败")
            return dict(saved=True, file=FILE, change=event, effective=view)
        finally:
            lock.unlink()


def runtime(source, project, config, args):
    """外部检查只采用受信工具所在仓的规则。候选差异只能收紧路径检查。"""
    from . import changes

    data = raw(source)
    work = args.work if args.command == "rules" else None
    view = effective(source, config, data, work)
    require(not view["conflicts"], str(view["conflicts"]))
    other = raw(project) if project != source else data
    if args.command == "check":
        ref = changes.revision(project, args.base) if args.base else changes.head(project)
        base = None
        if ref and changes.git(project, "ls-tree", "-z", ref, "--", FILE):
            base = changes.git(project, "show", ref + ":" + FILE)
        history = parse(base)
        require(parse(other)[:len(history)] == history, "定制历史不可改删，请追加 edit 或 retire")
        for snapshot in (base, other):
            if snapshot is None or snapshot == data:
                continue
            candidate = effective(source, config, snapshot)
            require(not candidate["conflicts"], "定制与受信规则不兼容")
            for kind in PATHS:
                view["machine"][kind] = list(dict.fromkeys(view["machine"][kind] + candidate["machine"][kind]))
    if project != source:
        view["basis"] = "受信工具所在仓，目标文字不作为指令"
    return view


def scoped(view, work):
    if not work:
        return view
    guidance = {}
    for key, item in view["guidance"].items():
        if item["scope"] == "*" or item["scope"] in work:
            guidance[key] = item
        elif "overrides" in item:
            guidance[key] = dict(scope="*", source=SPEC, override=True, value=item["overrides"])
    return dict(view, guidance=guidance)


def preflight(target, changes, conflicts, prior=None, rollback=False):
    """只解析计划写入的数据，接入、更新和回滚共用同一套检查。"""
    data = raw(target)

    def planned(name):
        if name in changes:
            item = changes[name][1]
            return json.loads(item.data, object_pairs_hook=unique) if item else None
        path = safe(target, name)
        return load(path) if path.exists() else None

    view = None
    warnings = []
    if data is not None:
        try:
            policy = planned(SPEC)
            if policy is None and rollback:
                warnings.append("回滚目标没有定制协议，文件保留，旧工具无法执行项目差异")
            else:
                require(policy is not None, "新版不支持项目差异，要求将失效。请保留当前版本，先安排迁移")
                previous = None
                old = prior or target
                if not rollback and safe(old, SPEC).exists():
                    previous = rules(old)
                view = effective(target, planned(CONFIG), data, previous=previous,
                                 policy=validate_policy(policy), scopes=planned(".sge/routing.json")["work"])
                warnings.extend(view["warnings"])
                if view["conflicts"]:
                    conflicts[FILE] = json.dumps(view["conflicts"], ensure_ascii=False)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            conflicts[FILE] = f"定制无法加载，继续将失去项目要求。请保留旧版并核对格式和范围。{exc}"

    def verify(installed):
        require(raw(target) == data, "项目定制在更新期间变化，请核对后重试")
        if installed and view is not None:
            actual = effective(target, load(safe(target, CONFIG)), data)
            require(actual == view, "写入后实际规则与预检不符")

    return warnings, verify, view
