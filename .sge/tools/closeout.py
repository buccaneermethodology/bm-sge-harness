"""只投影已记录的观察和决定。不得从文件名、角色或关单状态推断通过。"""
from . import board
from .common import digest, encoded

WORK = dict(research="研究", experiment="实验", implementation="实现", repair="修复",
            knowledge="知识维护", policy="规则调整", release="发布工作", snapshot="快照核对",
            evaluation="评价", import_tree="导入", copy="文案调整", diagnosis="诊断")
PHASE = dict(semantic="原意与定稿", admission="实施准入", acceptance="独立验收")
ROLE = dict(review="审查", recheck="复核", waiver="免审决定", reply="答复")
VERDICT = {"pass":"同意", "pending":"待定", "block":"要求修改", "suggestion":"建议"}


def text(value):
    result = board.cell(value) if isinstance(value, str) and value.strip() else "未知"
    for char in "[]`*_":
        result = result.replace(char, f"&#{ord(char)};")
    return result


def ref(number):
    return f"[第 {number} 条](events/{number:06d}.json)"


def opening(record, state, final):
    work = record["route"].get("work", [])
    kinds = "、".join(WORK.get(k, text(k)) for k in work) or "类型未知"
    records = [(n, e) for n, e in enumerate(state["events"], 1) if e["kind"] == "record"]
    lines = ["## 收尾结论", "",
             f"**{text(record['goal'])}** 已按{kinds}任务的登记条件关单。可以引用下列版本和输入下的记录，"
             "产品能否使用、业务是否批准以及是否已发布须另看对应证据。", ""]
    if records:
        number, e = records[-1]
        lines += [f"最近一条执行报告涉及 {text(e['item'])}。{text(e['observed'])} "
                  f"（{ref(number)}，仅代表该项）。", ""]
    candidate = final.get("candidate", {})
    paths = sorted(candidate) if isinstance(candidate, dict) else []
    lines += [f"收尾差异覆盖 {len(paths)} 个路径" + ("，包括 " + "、".join(map(text, paths[:4])) if paths else "") +
              "。完整差异索引见[收尾原件](completion.json)。未观察到的行为是否改变仍未知。", "",
              "## 执行数据与转折", ""]
    return lines


def turns(events, timeline, final):
    lines = []
    failed = set()
    version = digest(encoded(final["candidate"]))
    omitted = 0
    for n, e in enumerate(events, 1):
        if e["kind"] == "record":
            key = e["item"], e["entry"], e["input"]
            retry = key in failed
            if e["outcome"] == "passed" and not retry:
                omitted += 1
                continue
            if e["outcome"] != "passed":
                failed.add(key)
            else:
                failed.discard(key)
            label = "同项同输入复验" if retry else "未通过"
            label += " · " + ("与收尾差异一致" if e.get("candidate") == version else "版本不同或未知")
            lines.append(timeline[n-1] + " · " + label)
        else:
            lines.append(timeline[n-1])
        decision = (e.get("revision") or {}).get("decision") or {}
        if decision:
            lines.append("  - " + " · ".join(label + text(decision.get(k)) for k, label in
                         (("id", "决定 "), ("owner", "责任人 "), ("reason", "理由 "), ("loss", "影响 "))))
    if omitted:
        lines += ["", f"另有 {omitted} 次普通通过报告，逐项见下表，原顺序见[逐次记录](Execution.md)。"]
    return lines


def coverage(record, state, link, outcomes, levels):
    start = "accession.json" if record.get("origin_kind") == "manual" else "start.json"
    lines = [f"[登记原件]({start}) · {text(record['accept'])}。登记项和可独立失败的分项分别计数。"
             "没有原件映射时，登记数量能否覆盖全部原意未知。未经批准的删减仍属欠交。", "",
             "| 登记项与来源 | 要求及反例 | 责任人与结果 | 实查及依据 |", "|---|---|---|---|"]
    events = state["events"]
    for key, item in state["items"].items():
        reports = []
        for n, e in enumerate(events, 1):
            if e.get("item") == key and e["kind"] == "record":
                reports.append(f"{ref(n)} {text(e['owner'])} 在 {text(e['entry'])} 输入 {text(e['input'])}，"
                               f"{text(e['observed'])}（{outcomes[e['outcome']]}） {link(e['evidence'])}")
            if e["kind"] == "amend" and key in (e.get("defer"), e.get("replaces")):
                reports.append(f"{ref(n)} {text(e['owner'])} 登记变更，{text(e['because'])}，决定见 {link(e['decision'])}")
        original = " · 原话 " + text(item.get("original")) if item.get("original") else ""
        lines.append(f"| {text(key)} · {text(item.get('source'))}{original} "
                     f"| {text(item['expected'])} · 反例 {text(item.get('counterexample'))} "
                     f"| {text(item['owner'])} · {outcomes[item['status']]} · 仅限{levels[item['level']]} "
                     f"| {'<br>'.join(reports) or '实查未知'} |")
    lines += ["", "表内通过仅表示相应报告的判断。设计例子说明约定，测试代码说明检查方法，实际表现要看对应运行回执。"]
    b = state.get("boundary", {})
    if b.get("bindings"):
        doc = next((e["revision"] for e in reversed(events) if "revision" in e), record["intent"])
        lines += ["", "### 分项来源与观察", "", "以下包含历史观察。是否仍有效以当前分项判断为准。", ""]
        roles = dict(required="本次承诺", optional="可选", context="背景", unresolved="待核", excluded="范围外")
        for seg in doc["segments"]:
            lines.append("- " + " · ".join([text(seg["source_id"]), text(seg["locator"]),
                                             roles.get(seg["disposition"], "未知"), text(seg["reason"])])
                         + (" · 决定 " + text(seg["decision_id"]) if seg.get("decision_id") else ""))
            for key in seg["assertion_ids"]:
                observations = [link(v[1]) + " " + text(v[2]) + " · " + text(v[3])
                                for v in b["evidence_index"].values() if isinstance(v, list) and v[0] == key]
                row = b["results"].get(key, {})
                lines.append(f"  - {text(key)} · {text(row.get('expected'))} · 当前 {text(row.get('status'))} · "
                             + ("、".join(observations) or "观察未知"))
    return lines


def reviews(record, state, final, link):
    lines = ["", "## 专项与复核", "", f"实施登记人为 {text(record['builder'])}。"
             "规则未要求某项检查时，分类是否合理仍须依据原目标核对。未登记的分工理由、替代措施及残余风险未知。", ""]
    current = final.get("assessment", {}).get("candidate")
    for n, e in enumerate(state["events"], 1):
        if e["kind"] != "observe" or e["payload"]["kind"] == "facts":
            continue
        p = e["payload"]
        identity = "已核来源" if e.get("verified") is True else "来源未独立核实"
        same = "同一候选" if current and p.get("candidate") == current else "对象不同或未知"
        detail = " · ".join(label + text(p[k]) for k, label in
                          (("issue","问题 "), ("opinion","意见 "), ("change","处理 "), ("basis","依据 "), ("response","复查依据 "))
                          if k in p)
        lines.append(f"- {ref(n)} {text(p.get('actor'))} · {PHASE.get(p.get('phase'),'阶段未知')} · "
                     f"{ROLE.get(p['kind'],'动作未知')} · {VERDICT.get(p.get('verdict'),'结论未知')} · "
                     f"{identity} · {same} · {detail or '处置未知'} · {link(e['evidence'])}")
    if len(lines) == 4:
        lines.append("未见单列的审查意见事件，独立核查范围须另查专项或分项原件。")
    lines += ["", "意见只反映当时所见，答复后是否已获认可要查复核记录。后补证据不能证明早期决策已用到它。"]
    return lines


def handover(state, final):
    items = state["items"]
    pending = [text(k) for k, v in items.items() if v["status"] in ("failed", "pending", "blocked")]
    delayed = [text(k) for k, v in items.items() if v["status"] == "deferred"]
    delayed.extend(text(k) for k in state.get("boundary", {}).get("deferred_ids", []) if k not in items)
    note = next(((n,e) for n,e in reversed(list(enumerate(state["events"],1))) if e["kind"] == "note"), None)
    kb = {"updated":"知识源有差异，长期适用范围须核对知识原件",
          "unchanged":"差异中未见知识源改动，未更新的具体理由未知"}.get(final["kb"], "知识处理未知")
    return ["", "## 证据、知识与权限", "", kb + "。看板和本页整理同一批记录，不能重复算作独立证据。"
            "本次执行事实不能自动成为长期规则。外部授权须向有权方另核。", "",
            "## 未知与下一步", "",
            f"- 登记中仍欠交的项目为 {'、'.join(pending) or '未见'}。已批准延期且仍未交付的项目为 {'、'.join(delayed) or '未见'}。"
            "原本不在范围的内容以原始范围核对为准。新增候选是否立项未知，两类均不能自动计入欠交或已交。",
            "- 可以沿用什么？保留原版本、输入、观察及其证据，原因归属和其他场景的表现须另证。",
            "- 何时重查？若要复用或推广，先重核适用条件与分工。版本、范围或输入改变后，按原例和反例重新验证。",
            "- 优先做什么？" + (f"先确认最近交接是否仍有效。{ref(note[0])} {text(note[1]['owner'])} 登记了 {text(note[1]['next'])}。"
                                  if note else "先核对延期决定和恢复条件。" if delayed else
                                  "先回查拟引用结论的原始依据，避免把报告通过当成实际可用。下一位接手人未知。")
            + "后续实施或发布须另核授权，本页建议不启动工作。"]
