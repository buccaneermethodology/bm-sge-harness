# 知识库维护与增量核验

- [人和 AI 怎样一起开发](../kb/docs/strategy/Strategy_Human_AI_Development.md)讲清谁负责决定、实施、授权与收尾。[编辑策略及 Mermaid 组织图](../kb/data/strategy/strategy_human_ai_development.json)
- [怎样交付一项可验证的能力](../kb/docs/strategy/Strategy_Capability_Delivery.md)用导出文件举例，说明风险、正反例和结论边界。[编辑交付策略](../kb/data/strategy/strategy_capability_delivery.json)

## 每项任务先看实际影响

对照原要求、真实差异和运行结果，写明有哪些稳定说法受影响，分别指向来源、使用入口和证据。代码或测试改动也要看。比较时把“批准的目标”“实际行为”“知识库说法”分开。比如导出工具开始拒绝覆盖旧文件，需要检查命令说明、失败提示、示例以及调用方的处理方式。只多跑了一次原用例，则记录查证位置和无需更新的理由。

| 情形 | 如何核验 |
| --- | --- |
| 新仓还没有真实 Git 基线 | 先审初版来源、授权与适用范围，重建阅读页并核对证据边界。增量核验尚不可用。不能造提交、填占位摘要、拿候选当旧版或代写批准、复核来取通过。 |
| 沿用轻量约定 | 在原任务中写明范围、差异、影响判断、正反例、授权与残留问题。执行者核对原件并留下结论。使用已有的任务入口，无需为了这一条改用整套机器合同。 |
| 已采用完整机器合同 | 按项目合同核验实际基线和候选，使用指定的受信输入与独立复核。下方命令可单独核对知识增量。若项目另有签名、范围或收尾检查，继续履行。 |
| 高风险规则变化 | 必须核验知识影响。先确认规则负责人、变更授权和禁止行为，再对照新旧规则核对允许、拒绝和兼容路径。由执行者按项目已采用的方式核验。缺少必需基线、权限或证据时保留待处理，不得在机器检查失败后改走轻量路径。 |

任务里的 `updated` / `unchanged` 用来说明知识源是否有改动。独立检查器的 `complete` / `no_update` 表达另一件事，即已申报的变化是否有证据支持相应处置。两者不能互填。任务登记、产品验收和发布授权各自按原约定执行。

## 重建策略阅读页

使用 Python 3.10 以上版本，从项目根运行。修改 JSON 中的正文、责任人、来源范围、修订标记和版本。`template` 表示供项目采纳的模板，不能凭渲染成功直接改成已批准。`roles` 章节的 `mermaid` 每个元素对应图里的一行。

```sh
python3 -B .sge/sge.py render
python3 -B .sge/sge.py render --check
```

`render(root: Path, *, check=False) -> dict` 管理上面两对固定文件。新版交付策略的 `work_routes` 正文从 `.sge/routing.json` 重建，修改规则后执行 `render` 会同步此段及阅读页；只读检查拒绝漂移。旧格式缺节时仍能渲染，`strategy-check` 另报[采纳缺口](JOURNAL.md)。按源文件顺序输出 UTF-8 和 LF，返回 `status`、`check`、`files`、`changed`。只读检查发现缺页或任一字节不一致会抛出 `ValueError`，不改文件。先核对手工改动是否应移入 JSON，再生成。项目自有知识和其他索引仍用原有工具检查。这里不解析 Mermaid 语法，也不判断业务主张是否成立。

## 独立调用知识增量检查器

本节仅适用于项目另行采用的 KB Builder v1 机器合同。日常任务和知识变更使用 `record`、`finish` 和 `check`，无需提供下述复核原件，也无需签名。

本节仅说明另行采用外部知识增量合同的项目。`kb-check` 不属于日常任务必经步骤，`finish` 不调用它。

`verify_delta(root: Path, skill: Path, request: Path) -> dict` 位于 [knowledge.py](tools/knowledge.py)。`root` 是实际项目的 Git 根。`skill` 默认指向已核验的 `.sge/skills/doc-system-kb-builder`，独立核验可由受信基线提供该技能目录，含 `scripts/check_kb_delta.py` 和四份 v1 合同。`request` 是项目内普通 JSON 文件，可给绝对路径或相对于根的路径。不要将不可信分支提供的脚本或证据当作受信输入。

### 1. 确定真实候选

任务维护者确认完整任务身份、已批准的范围、真实基线和受影响位置。基线是完整 Git 提交编号。已提交候选须为当前 HEAD，按技能要求检查工作区。未提交候选使用技能的只读捕获入口。以下示例假定已从受信配置取得技能目录和基线，示例范围要替换成实际范围，并包含候选证据、授权来源、代码和全部受影响入口。

```sh
python3 -I -B "$KB_SKILL/scripts/check_kb_delta.py" \
  --repo . --snapshot --baseline "$BASELINE" \
  --workspace-path kb --workspace-path src --workspace-path decisions \
  --workspace-path tests --workspace-path README.md
```

保留输出中的 `candidate`、`paths`、`changed_paths`。核对改名两端、删除、新增以及范围外排除理由。提交模式的 `workspace_paths` 留空，工作区模式照录 `paths`。`kb_roots` 至少包含 `kb`。将请求放在候选范围外的项目内本地控制目录，避免把快照标识写回被计算的文件。不要把实际变化藏在被排除的目录。

### 2. 取得三份外部受信原件

按技能的 `references/KB-DELTA.md` 和 `references/contracts/kb-delta-{intake,record,review}-v1.schema.json` 准备。由维护者在项目外设置专用的 `SGE_KB_EVIDENCE` 绝对目录。它只应存放经过核实的交接文件，候选作者不能自行改写受信原件。不要把项目目录、个人主目录或整个临时目录设为信任范围。

| 原件 | 提供者与核对要点 |
| --- | --- |
| `intake` | 任务维护者列全变动、授权、影响位置、可写范围和证据定位。 |
| `record` | 知识维护者绑定范围摘要，逐项列出目标、行为、知识主张前后变化及处置。 |
| `review` | 独立复核者回读批准来源、正反例、原文行和读者入口，绑定前两份文件的实际字节摘要并逐项判断。 |

### 3. 写请求并核验

请求严格包含以下八个字符串字段。尖括号内容必须由可信交接替换。三个文件名均相对于 `SGE_KB_EVIDENCE`，可以包含子目录。两个摘要由任务负责人、独立复核者分别通过受信渠道提供。仅凭请求自己填的值无法证明身份，运行者还要核实任务、候选、批准和交接来源。

```json
{
  "task_key": "<完整任务身份>",
  "baseline": "<40 或 64 位小写十六进制提交编号>",
  "candidate": "<完整提交编号或 worktree: 后接 64 位摘要>",
  "intake": "intake.json",
  "record": "record.json",
  "review": "review.json",
  "intake_sha256": "<受信范围原件的 64 位小写 SHA-256>",
  "review_sha256": "<独立复核原件的 64 位小写 SHA-256>"
}
```

以下三种核验方式按场景选一种。`EVIDENCE_DIR` 由受信环境提供。第一种在受信项目中使用项目锁定版。第二种仅在用户明确指定本次使用全局知识技能时使用，按[全局来源规则](INSTALL.md)核验，仍须满足检查器和合同摘要要求。第三种从独立受信基线调用，`KB_SKILL` 指向基线的已审核技能。

```sh
export SGE_KB_EVIDENCE="$EVIDENCE_DIR"
# 1. 项目默认
python3 -B .sge/sge.py kb-check --request .local/kb-request.json

# 2. 本机明确指定全局来源
python3 -B .sge/sge.py kb-check --request .local/kb-request.json --global-skill doc-system-kb-builder

# 3. 在候选根目录，用独立基线的适配器和技能
python3 -I -B ../trusted/.sge/tools/knowledge.py verify-delta \
  --skill "$KB_SKILL" --request .local/kb-request.json
```

CI 只使用受信基线中的工具、锁和技能。候选以及任务记录不能指定检查器或授权使用全局来源。

适配器固定检查器和 `render --check` 命令，拒绝请求中附加的命令。审核技能升级时，同时确认模板锁与 `_CHECKER_SHA`。后者按检查器、四份合同文件名升序排列，依次拼接五个文件的 SHA-256 二进制摘要后再计算 SHA-256。

- 成功返回技能原始 v1 结果，含任务、快照、三份摘要和渲染检查。`complete` 表示已知知识变化均有处置，其中可能包含已获授权的延期。`no_update` 表示有真实差异和证据支持无需更新。
- 受阻时 API 抛出 `ValueError`，命令以非零退出。查看 `blocked` 后的发现，核对原件摘要、实际差异、权限、目标与复核，修正后对相应候选重验。读取文件失败也要停止该项检查。
- 机器检查只覆盖声明的范围与能定位的证据。它无法确认范围够不够、授权人是否有权、复核者是否真正独立。项目若还有其他生成器，另保留其只读检查结果。调用此命令不会关闭任务或批准发布。

## 本地回归

```sh
SGE_KB_TEST_SKILL="$KB_SKILL" python3 -B .sge/tests/test_knowledge.py -v
```

未设置该变量时跳过真实技能拒绝用例。模拟返回只验证适配器的结果处理。要取得项目级通过证据，必须使用上面的真实原件与候选。

## 核对外层源和现行阅读入口

采用 reader-v1 的项目可以让受信宿主在开工时，把下面两项放进项目外合同的 `modules.reader`。原来的 `directory` 指向现行目录，例如 `kb/docs/阅读 演练`，`requirements` 仍指定版本和有序场景。两个字段可独立选用。执行者从 `resume` 的 `assessment.checks` 查看 reader 的核对范围和逐项差异。单独调用 `reader_checks.evaluate` 核对外层绑定时还需传入 `project=项目根` 和 `root=现行目录`。

```json
{
  "source_paths": {"规则 一": "kb/data/domain/规则 一.json"},
  "current_entry": {"path": "kb/README.md", "label": "查看当前节选"}
}
```

- 外层源按每个登记名称各指定一份独立 JSON。路径相对项目根，不允许越界或链接。与阅读目录中 `源/名称.json` 逐字节核对。外层的 `body_path` 如有声明，须指向同一目录的 `名称.html`。源不同先向维护者核对差异，再同步副本、重建正文和目录并复查。工具只读，不替维护者选择来源、写入或执行生成命令。
- 入口文件采用 UTF-8 Markdown。约定现行链接独占一行、标签唯一、使用相对路径，中文和空格按 UTF-8 百分号编码，目标是已登记目录下的 `index.html`。例如 `[查看当前节选](docs/%E9%98%85%E8%AF%BB%20%E6%BC%94%E7%BB%83/index.html)`。历史入口用其他标签，历史目录另核。代码示例、注释和原始 HTML 块里的文字不能充当现行链接，标签与目标之间也不能插入注释。建议用空行分隔说明段与链接，避免跨行代码等复杂语境。不支持依赖 Markdown 扩展、引用式链接或跳转脚本来认定现行地址。
- 未绑定的外层项会标明未核。旧合同仍仅核阅读目录内部，不能据此断言外层同步。单独核对策略页也不能代替产品阅读核对。
- 阅读页标题与已登记节的状态一起检查。例如节内已枚举未运行时，标题不能声称本地全部已覆盖。“不能声称已覆盖”是否定引用。“仅清单已覆盖”限定了范围，“本地实测已覆盖清单中的全部测试场景”仍须有场景依据。按唯一节名限定的结论另核。中文句式只作有限检查，实际结果仍按每节的同版回执、证据行和人工阅读核实。页面通过不代表业务验收、浏览器实测或发布授权。
