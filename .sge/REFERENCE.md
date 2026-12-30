# 命令与检查范围

[项目长期要求、实际生效范围和升级冲突处理](PROJECT.md) · 每次先运行 `python3 .sge/sge.py rules`。

以 `python3 .sge/sge.py` 调用下表的子命令。JSON 写到标准输出，阻断返回非零。参数错误使用命令行帮助和非零返回。用户只描述任务，执行者负责这些判断。各命令可加 `--help`。

| 命令 | 适用情况 |
| --- | --- |
| setup、doctor | [锁定安装及运行前检查](INSTALL.md)。doctor 只检查，不下载。 |
| route | 只读任务分类，返回风险、需要的技能及其已核验入口。不会登记、批准或执行外部动作。 |
| register、stage、cancel | [先占号、选批或取消待办](DASHBOARD.md)，均不开工。 |
| start | 已获准才执行。已有待办带 --id，未登记的独立任务内部先登记并读回。 先运行 route 的同一分类器，核对任务归属并建立执行记忆，记录开工时的 Git 身份、既有工作和规则，返回任务编号及下一步。 |
| resume、note | 读取原目标、实际变化、证据和下一步，或维护下一步。恢复不会重新认定旧结论有效。 |
| overview、strategy-check | 汇总主线、阶段、任务、决定和产物，或分开报告策略与项目声明缺口。 |
| record、amend | [逐项记录结果、补充或变更要求](JOURNAL.md)。新任务须逐项记录后才能收尾。 |
| inspect-import、handoff | [预检源码导入、从干净起点接续受控动作](JOURNAL.md)。 |
| finish | 按原件、变更清单、实际证据和候选收尾。自动判断知识源是否有变，也可传 `--kb updated` 或 `--kb unchanged` 对照。 |
| continue、verify-history | [沿用旧编号继续任务或单独查验历史签名](REVIEW.md)。 |
| render、kb-check | [重建策略或核验已采纳的知识增量合同](KNOWLEDGE.md)。 |
| check | 从工作区或指定基线反向核对登记、变更、证据和收尾结果。 |
| adopt、upgrade | [从受信模板预览接入、升级与回滚](ADOPTION.md)。 |

## 一个修复任务

下面的编号和身份仅作示例。开始前先看主线及现有任务，已有相同目标时使用 resume。正常实施由执行者主动发起，无需用户重复这些命令。

```sh
# 仅在需要预判时单独执行 route。
python3 .sge/sge.py start --work repair --goal '修复导出时漏掉最后一行的问题' \
  --builder developer --track BI-001 \
  --accept '运行导出入口，两行完整输出、空列表保持空。只改导出模块和相关测试，复测边界。'
python3 .sge/sge.py resume --id S-001
python3 .sge/sge.py note --id S-001 --next '已复现，开发者接下来修复并复测'
```

原约定允许选用 `--scope 'src/*' --scope 'tests/*'` 约束路径。涉及已采用的机器合同用 `--contract` 指向项目内合同包。每个验收项各传一次 `--accept`，高风险和外部任务须在 start 给 `--counterexample`。保留完整验收清单，避免只写实现方法。修改后将输入、命令、预期、实际输出及失败记录保存在本次任务目录，按[逐项记录](JOURNAL.md)继续。

绑定六件合同后，查看 `start` 或 `resume` 返回的 `route.agreement`。`entry` 保留包目录，`contract.entry` 是模块声明的调用入口。`compatibility`、`rollback` 和 `non_goals` 来自 `constitution.json`，模块自己的排除项与状态条件保留在 `contract` 内。`sources` 标出各字段在包中的读取位置，`binding` 保存各文件摘要。

`rollback_status` 区分未提供（`absent`）、空值（`empty`）和已声明（`declared`）。已声明只表示有原文，仍需核实办法是否可用或不适用理由是否成立。兼容对象只有空白时，`advisories` 提醒核实兼容对象和版本，原值照录。高风险合同缺少回滚说明时，提醒核对写入与状态变化。普通任务中途升级为高风险时，追加结果的 `assessment.contract_advisories` 和接手时的 `route.agreement.advisories` 按当前风险显示提示，实施准入仍待审时也显示。回滚仍为补充项，原必填校验、审查与合同变动检查继续生效。旧开工记录不追写。

## 怎样选任务

- `consult` 用于简单只读，`copy` 用于普通文案。已有追踪范围、跨文件研究或要留下成果时改用相应非平凡类型。
- `repair` 修复，`implementation` 新功能，`experiment` 多轮试验，`research` 持续研究，`knowledge` 稳定知识调整，`policy` 稳定规则变化，`release` 对外发布。可组合，例如 `--work experiment knowledge`。涉及重要语义显式加 `--high`，涉及外部影响加 `--external`。两者可以叠加。分类器还会参考目标中明确的高风险词和配置路径，不能识别所有业务语义。
- `pdi`、`evaluation` 分别在四项治理技能之外选用随附的 `pdi` 和 `llm-artifact-evaluator`。可组合使用，重复名称只计一次。无专项对象的普通修复用四项，简单咨询只用分类器。
- `--facts` 接受[完整布尔事实](schemas/facts.json)，用于宿主和已有登记提供额外事实。核实后再填，数字、缺项和不兼容事实会阻断。额外事实不能消除已触发的要求。

## 怎样解释结果

`check` 默认针对工作区。报告的 mode 为 working_tree 时，提交前的未知变更不能靠一个空工作区追溯。使用 `check --base <commit>` 对照已提交的范围。CI 模式必须明确给出可信祖先，不能用候选自己。示例从一个独立的可信工具目录核对另一目录的数据。

```sh
python3 -I -B .sge/sge.py --project ../candidate check --ci --base "$BASE_COMMIT"
```

检查会读取新建、删除、重命名两端、暂存、未暂存及非忽略的未跟踪路径。仅对已有 README 或 docs 下 Markdown 的小改动开放免登记，增删合计不超过 8 行和 1024 字节，无代码围栏且没有触发配置中的强约束。新报告不能靠 Markdown 后缀跳过登记。不要把业务规则或验收条件只藏在普通文案中。二进制按字节计算，Git 子模块变更须另行独立核对。忽略文件和仓外变化不在可见范围。没有初始提交时可以查看指令和分类，不能出具基线通过结论。

同一提交范围内不同任务可以分别负责不同路径。涉及同一文件的连续变更分开检查并合并，冲突会报错。每个任务在干净、独立的工作区进行，避免把用户待提交工作一并认领。已有工作写入起点，不会自动成为任务产出。预先存在的业务规则改动不能用补登记隐藏。

工具核对文件、输入、来源和关联，不能证明授权真伪或业务期望是否正确。只有 `verify-history` 使用旧公钥。项目仍可使用自己的 Git 保护规则。

## 审查启发式

遇到用户行为、状态变化或结果有效性问题，可以在 `route` 或 `start` 使用 `--review-target behavior`、`state` 或 `result`。工具也会识别部分明确表达。返回 `ready` 表示项目锁和工具入口可用。按入口选择反例和对照，无需另派审核者或交接任务卡。只有明确传 `--heuristics required` 才将该方法列入必须留证的专项动作。

首次可选时若整包缺失，返回 `optional_unavailable`，恢复时不自动补选。选中后入口或来源漂移、目录残缺或锁冲突会阻断相关操作。安装、离线自检和创建仍检查全部七项技能。不得以全局副本替换项目中的审查启发式。

## 审查与接续

常规任务不默认前审。跨仓复用的通用成果定稿前须独立语义审查，改变已生效约定的高风险任务须联合前审，分别核实原意与实施准入，交付后另验。明确冲突只暂停受影响的放行，保留原件和可继续工作。无需签署。默认采用风险分级。项目明确配置冲突时核对来源，勿覆盖已有项目决定。保留策略的升级路径须另对照旧文字。用 `observe --id S-001 --evidence 事实.json` 追加带来源的事实。用 `gate --id S-001 --phase semantic` 核对定稿条件，实施与验收分别用 admission、acceptance。历史证据不足不补造。

仅显式抽取任务在 route 或 start 加 `--domain extract`。维护者先核实项目范围及阶段，在仓库外的受信目录 SGE_CONTROL_ROOT 提供 extraction.json，例如 `{"version":1,"goal":"提取字段","stages":["提取","核对"],"exclusions":["发布"]}`。目标须与 --goal 相同，阶段和排除项不能交叉。恢复和收尾重核首次合同，变动后暂停该任务。其他任务不读这份合同。阶段映射不代表任何批准。结构评估正反例见 [安装说明](INSTALL.md)。

## 后继版本的独立复核

运行 `python3 .sge/sge.py successor --base 起点提交 --id 本次高风险核验任务 --distribution 独立目录`。独立目录是当前提交的干净导出或克隆。结果包含分发差异和本地保留材料的路径与摘要。缺少本次复核意见时返回 pending_independent_review，不能据此报告已复核。其他任务的缺口留在 sessions 和 history，执行者核实实际影响。旧内容找不到对应起点时显示 missing_prior_snapshot。

独立复核者从实际项目和受验提交核对清单、开放任务及证据。意见文件可直接保存在本项目录的 `successor-review.json`，或使用已有的项目和分发目录外的普通文件。对同一命令追加 `--receipt 意见文件路径`。本项专用意见文件不递归计入自身的受验清单，意见另存摘要。无需登记授信记录。

意见 JSON 包含 version 为 1、task、base、head、binding、actor、origin、evidence、limitations、verdict 为 verified。distribution 和 local 分别填写排序后的全部变化路径，open 沿用清单的开放任务。内容变化后重新核对。工具比对受验范围、提交和参与者名称，无法认证人员身份。执行者另核实际独立性。通过仅说明意见与该候选相符，不关闭任务，不授予发布权限。

## 兼容入口

[人工接续与升级核验](COMPATIBILITY.md)说明如何从本地原件预览、接续和恢复，以及如何分开理解单项、区间与全局报告。

[按原题逐项核验、追溯变更和恢复事务](SCOPE.md) · 新计划版本 2，旧记录分项未知。原定本地、业务验收与发布分别核对。

### 收尾后如何读工作区差异

单项 `finish` 从开工时的文件状态算起。已有未跟踪文件内容和执行权限都未改变时，不计入该项的交付差异。即使交付差异为零，仍应核对该项执行证据。是否提交、是否全局通过及能否发布分别判断。

全局 `check` 在 `layers` 中分列已提交、已暂存、未暂存和未跟踪路径。对于基线中已登记的旧版结项，若普通未跟踪文件与同路径唯一已核旧值或开工摘要能连续串起的末次回执一致，`historical_untracked` 列出路径、摘要及相关任务号。这只解释文件为何仍在工作区，不认领本次变更，也不证明旧任务已经按新规则重验。内容改变、恢复为早期旧值、执行权限变化、受保护文件、链接、暂存或提交均不能据此放行。区间内的提交用 `check --base 起始提交` 另查。其他未解释的工作和未解决失败仍见 `blockers`。
