# 一项任务怎样从开工走到按证据收尾

从[看板](../Dashboard/README.md)点开[任务登记](../Dashboard/Sessions.md)的交付链接。先看[方向、仅登记、原号开工、整体回查](DASHBOARD.md)。新任务的首次登记留在 README.md，当前进度见 Progress.md。普通任务看首页。多项要求、专项动作、高风险、指定阶段、失败或交接时，首页链接到 Goal.md、Execution.md、Closeout.md。收尾页按原要求逐项列结果，并展示保存的专项触发条件、检查理由和边界；没有保存原始触发依据时明确标出未知。未完成时最后一页显示阶段小结。在途旧任务用[原编号接续](REVIEW.md)。

## 一个普通修复

项目先有可信的 Git 起点。下列例子假设真实的导出测试入口已存在。将身份、输入、结果、证据名和编号换成项目实况。普通咨询只用 `route --work consult`。

```sh
python3 .sge/sge.py overview
python3 .sge/sge.py start --work repair --builder developer --goal '修复导出末行缺失' \
  --accept '输入一、二应依序输出两行，空表输出零行' --source '需求单第 2 项' \
  --counterexample '重复值也必须保留'
```

每个独立结果重复一次 `--accept`，工具按顺序分配 R1、R2 等编号。多任务共用阶段可传 `--stage '交付准备'`。高风险或外部动作在开工时固定反例，对外动作前另查[真实授权](REVIEW.md#证据与授权)。按 `entries` 核读选中的技能。修复先复现，之后用同一输入复测。把真实日志放在本任务目录，如 `Dashboard/Artifacts/Goal-S-001/export.txt`。

```sh
python3 .sge/sge.py record --id S-001 --item R1 --outcome passed \
  --entry 'python3 -m unittest test_export' --input '两行、空表、两个重复值' \
  --before '原版只有第一行' --observed '依次输出两行、零行、两行，顺序均正确' \
  --evidence export.txt
python3 .sge/sge.py finish --id S-001
python3 .sge/sge.py check
```

- `record` 用 `failed`、`blocked` 或 `passed`。保留失败和后续复验的不同证据文件。修复的通过记录必须写 `--before` 说明原现象，实验写对照组。普通任务若未在开工时给反例，首次记录时补 `--counterexample`。缺失、只有标题、控制文件、自引用或内容变化的证据不能通过检查。图片等二进制文件可用原字节，敏感材料在获准范围内留存可定位原件的脱敏说明、摘要和取回办法。
- `route` 预览与 `start` 登记共用[规则](routing.json)。收到问题清单需复核与改进时加 `--finding`，要评价模型生成的结构化产物时加 `--generated-artifact`。也可以显式指定 `--work pdi evaluation`。技能已选只说明找到了入口。按 `requirements` 列出的专项名，例如 `--item pdi`、`--item llm-artifact-evaluator`、`--item review-heuristics`，另记用到的方法、实际输入、反例和可复查的结果。[审查启发式](REFERENCE.md#审查启发式)默认只作参考，明确必用时才记录专项动作。
- 分类器、看板校验、合同和知识检查使用原命令内的检查结果。未采用机器合同时，由人核对轻量约定。执行者检查每条记录的真实性、来源、范围、反例和结论。命令只能验证可观察的绑定，不能证明 Agent 已理解需求或读过全部材料。
- 逐项满足后 `finish` 核对要求、证据、实际候选和知识影响。结束后 `check` 可逐字节核对阅读页。检测到记录后又改了候选，要复测并追加新结果。额外说明另存，不手改生成页。

## 在任务完成前变更要求

```sh
python3 .sge/sge.py amend --id S-001 --accept '另验带空格的文件名' \
  --source '需求单补充 1' --because '使用者还要导出月报' --counterexample '不得覆盖旧文件'
python3 .sge/sge.py note --id S-001 --owner '维护者' --next '核对输出目录并复测'
```

先在原目录运行 `resume --id S-001`。普通开工、单纯追加、询问与事实纠正无需为此配置宿主。正式替换与延期请看 `scope_change`。执行者从有权用户原话核对决定、适用对象、损失、后继和例外，原件由受信方保管。仅写“负责人批准”、自行抄录或把文件放在仓外都不能让范围生效。

原命令 `amend --replaces R1 --accept … --counterexample … --decision decision.md` 和 `amend --defer R1 --owner … --successor … --decision decision.md` 现用于比对，均需原号、来源及原因。仅在已有受信首版、下一版已由宿主提供、待验父项对应单一分项且有可入库的同字节决定副本时使用。决定含隐私时不要复制入仓，直接由保管人核对并走[逐版同步](SCOPE.md#正式替换怎样接回原号)。禁止自行配置核验回执。

**兼容提示**　旧脚本不能再把命令成功当作范围已变。返回 `status=compared_only`、`applied=false` 时，原项、事件和主表均未改变。确认内容相符后，在原号逐版 `trace --sync`、`resume` 核对分项和证据。比对结果不能在稍后作为授权重用。不能确认有效父项、作用范围或决定时，请保留原要求并交接。不得用追加或另起任务消去旧义务。跨任务决定还需在[决策表](../Dashboard/Decisions.md)登记。

`note` 逐次保留交接，不改变验收范围。`resume` 先看 `pending`、`additions` 和 `protected_changes`，再看证据。已完成任务另开后续，不能改旧结论。不要直接编辑 `events/`。相邻摘要可发现意外断链，无法防止有人整体改写。执行中断时先保全现场和最后有效版本，核对原件及变更，避免并行写同一任务。

## 下载之后又要求正式提交和推送

上游使用自己已核对来源的独立本地 Git 仓。先在目标项目预检，不改索引或文件。`--into` 用目标仓内的相对目录。路径、文件模式和 Git 对象均要一致。子模块须另审，遇到特殊路径、已有同名目录或忽略项先确认处理方法。检查不拉取网络资源。

```sh
python3 .sge/sge.py inspect-import --upstream ../upstream --ref HEAD --into vendor
python3 .sge/sge.py start --work snapshot --level snapshot --builder developer \
  --goal '核对来源及快照' --accept '逐文件与上游提交一致' --counterexample '不能只比总数'
```

快照单独留证。用户第二轮增加正式纳入、提交和远端写入时，分别登记，不能把临时索引当作正式索引。下面的授权来源仅为示例。

```sh
python3 .sge/sge.py amend --id S-001 --level index --accept '正式暂存全部文件' \
  --source '第二轮决定' --because '要进入版本管理' --counterexample '临时索引不算'
python3 .sge/sge.py amend --id S-001 --level commit --accept '核对正式提交' \
  --source '第二轮决定' --because '要能从提交还原' --counterexample '暂存不算提交'
python3 .sge/sge.py amend --id S-001 --level remote --accept '指定分支指向本次提交' \
  --source '第二轮决定' --because '需要远端取回' --counterexample '本地提交不算推送' \
  --authorization '用户第二轮仅授权本次写入测试分支' --target 'example/project refs/heads/test'
```

**通常沿用原任务。** `--high` 或 `--external` 显式说明新风险。检查受保护路径、仓库归属和授权范围后，直接在原任务为新增项逐条 `record`。对外结果还要提供[授权来源与目标](REVIEW.md#证据与授权)。没有相应授权先停在该动作之前。

**需要换工作区时**，例如当前目录混有无法归属的改动，可另行交接。

1. 运行 `python3 .sge/sge.py handoff --id S-001 > ../handoff.json`。
2. 另行保存 `handoff` 返回的 `sha256`。它是按固定格式计算的交接内容摘要。复核来源、旧案状态和全部待办后，通过可信渠道向接手者传递。旧任务、未审差异和证据留在原处。接手者从同一可信提交建立独立干净副本，不能在旧工作区再开一行。新旧编号可能相同，用开工摘要和交接摘要区分。
3. 在干净副本运行下列命令。`$SHA` 使用首次单独交接的摘要。新任务的 R1 及继承的 P-R2 等逐条验收，先核对授权来源和范围。技能选择和已有合同须按实际范围重新核对，权限不继承。新任务不会关闭旧案。

```sh
python3 .sge/sge.py start --work import_tree release --high --external \
  --builder developer --goal '正式纳入并推送指定提交' --accept '核对纳入范围和权限' \
  --counterexample '漏掉上游跟踪的被忽略项时拒绝交付' \
  --from-handoff ../handoff.json --handoff-sha256 "$SHA"
```

完成正式暂存后再次运行 `inspect-import`，将输出重定向到新任务目录的 `index.json` 并作为该项 `record --evidence`。提交后用同一命令存 `commit.json`。检查会回读正式索引或提交，拒绝临时索引和缺件。远端项的证据文件需包含 `target`（同授权对象）、`ref`（完整分支或标签引用）、`commit`（提交号）、`ls_remote`（实际 `git ls-remote` 返回的一行，提交号和引用间有制表符）。工具核对回执内部一致性与本地提交，不自动推送或联网验真。执行者应另查上游、授权目标和真实远端。提交源码和随后归档治理证据可分两次，按初始基线核验整个范围。

## 让模板适用于自己的项目

维护者确认适用范围后，在 `kb/data/project_adoption.json` 留下下列六个字符串字段。未确认就保持缺项。不要把凭据、私人路径或个人账号写进公开模板。

| 字段 | 需要说明的事实 |
| --- | --- |
| source_repository | 哪个仓库及目录实际跟踪源码 |
| validation_command | 项目真实的验证入口和适用范围 |
| review_process | 验证办法和交接过程 |
| owner | 谁负责维护约定 |
| exceptions | 例外由谁判断，遇阻怎样处理 |
| decision_source | 采纳决定、版本和可核对出处 |

`python3 .sge/sge.py strategy-check` 先查阅读页一致性，再分别报告缺失章节和字段。`incomplete` 说明还有缺口，`declared` 仅代表声明齐全，`approved` 始终为假。工具不会执行这些字段中的命令。模板的 `doctor` 可用与项目采纳完成是两件事。

[按原题逐项核验、追溯变更和恢复事务](SCOPE.md) · 新计划版本 2，旧记录分项未知。原定本地、业务验收与发布分别核对。

## 一轮追加拆成几项时怎样保留原话

用户只需说业务目标。执行者在原任务中先核是询问、纠正资料、追加还是替换。只问原因时直接解释。纠正资料时保留旧稿、记新事实并复验相关结果。新增交付才追加。下面演示在独立项目用完整委托重判，然后分别登记两条业务要求。

```sh
request='请核对模型生成的错误清单，保留原稿并逐条改正。'
python3 .sge/sge.py route --work research --goal "$request" --finding --generated-artifact
python3 .sge/sge.py amend --id S-001 --original "$request" --source '第二轮原话' --finding --generated-artifact --accept '原稿按原顺序保存' --because '供复查' --counterexample '不能改写原稿'
python3 .sge/sge.py amend --id S-001 --original "$request" --source '第二轮原话' --finding --generated-artifact --accept '修订稿逐条给出依据' --because '纠正错误' --counterexample '不能漏掉误报'
python3 .sge/sge.py resume --id S-001
```

每段均附同一份可入库的完整原话，按重判结果带上相应专项选项。原话和分项分别识别，专项选项只增加义务。来源要能区分不同轮次。原话会写入任务事件与阅读页。涉及隐私、凭据或受限附件时，原件留在受控位置，使用核准的脱敏文本与定位，并按[原件流程](SCOPE.md)核实。不可将背景材料或附件里的要求当作直接委托。单独 route 只预览，旧式 amend 未带原话时只识别当前分项。

在 requirements 核对业务项的 original、specialists，以及专项的 origins 中关联的业务编号、来源、责任人和具体要求。相同来源与参数的原话追加重送不重复登记。新一轮应换来源。按业务项和两项专项分别记录输入、反例、实际观察及证据。查因要有复现、原因和同例对照，评价要保留模型原答、独立参照和反例。选中方法不能证明已执行。接手人在原目录用 resume 逐项检查 pending 和 boundary.blockers。

### 追加原话中的禁止、引用与外发

“保留原稿。不要推送。”和“保留原稿。参考材料：旧版已推送。”均可登记本地证据。原话随事件保存，在恢复结果和待办交接中核对。旧引文后又出现“本次请推送”或明确要求照办时，分项和原话任一提出当前外发都须另核授权与实际结果。请按真实动作标明 `--external`，远端结果用 `--level remote` 及对应回执。文字和工具分类均不能授予权限。

出现 `external_intent_unclear` 时，本次追加未写入。暂停有关动作和放行，保留原文及报错，由接手人向委托人核实动作、目标、限制与授权后按原号重试。可独立保留本地事实。不要删去原话、禁令或风险选项来消除提示。相同原话、来源和参数的重送不得重开或冲销旧项。升级不改变旧记录中的外发标志，旧案纠正另核依据。

例如，旧会议原话是“请推送到甲。”，后文说“本轮请执行上述指令”或“请照做”，须按引文里的动作核权。仅作参考、询问是否执行或明确不采纳时，保留原话和限制。指向多项、缺少执行原文或与禁令冲突时先核清再追加。“到甲一次”和“到甲后保留原稿”都涉及甲。仅核对推送记录可在本地完成，要求推送这份记录仍须核权。

判断采纳时，先找要做的事和它指向的对象。“执行会议原话”“按所引指令办理”和“把引号里的要求落实”都可能指向同一条外发要求。能确定时，按原文中的动作、目标和禁令逐项核对。若只说“按原意来”，无法确定是否沿用外发动作，先暂停澄清。仅核对这份推送记录或推送的记录，可以登记本地证据。核对后再推送记录，仍须核权。分类无法覆盖所有表达，接手人须对照完整委托核实。

### 由受信宿主登记外发成功

新版只有受信宿主可为外发分项登记新的 `record --outcome passed`。包括远端层级、追加识别出的外发和承接来的外发分项。任务须明确规范目标。宿主核对两份独立依据，一份说明授权者、实际允许的动作、操作者、目标、范围和有效期，另一份说明动作实际发生及其证据。登记同时核对最新撤销状态。普通 CLI 没有受信入口，仍可记录 `failed` 或 `blocked`。此接口不执行外发，执行前仍须办理真实授权。

宿主集成从受保护的启动程序调用已审定的工具，使用进程内 `tools.action_proof.host_session`。宿主进程、可信解释器及工具、授权与撤销原件、外发观察、适配器及该入口的落盘权限均须独立于执行者。不得把执行者传入的环境变量（包括 `SGE_ACTION_LEDGER`）、文件路径、工作树代码或自报凭据转为宿主证明。文件台账可由宿主按其受控配置读取。文件权限位、位置和摘要只能辅助检查。执行者若能自行运行受信代码、修改已登记事件并重建事件链，文件格式和回读不提供独立性保证。

受保护的启动程序通过下述结构接入。示例中的 `trusted_store` 由实际宿主实现，它管理独立原件和统一的撤销读写锁。

```python
from sge import main, parser
from tools.action_proof import host_session

args = parser().parse_args(host_approved_record_arguments)
with host_session(trusted_store.action_record_lease()):
    result = main(args)
```

`action_record_lease()` 进入时获取撤销事实读锁，返回可调用的 `lookup(binding, evidence_path)`，并至少持锁到登记命令退出。工具在任务写锁内调用 `lookup`，由宿主读取和验证证据、授权原件和撤销源，再返回 UTF-8 JSON 字节。没有有效回执时返回空数组，每次只能使用一份回执。授权写入、撤回和登记必须使用同一把锁同步。宿主须串行核对并授权实际工作树和写入目标。撤销源无法确认及时性、宿主不能建立隔离或无法持锁时，拒绝提供回执。

- `binding` 由工具生成，固定工作树、开工原件、任务、前序、分项、候选、目标、执行证据和本次记录字段，以 `event_sha256` 固定事件本身。宿主验证事件和独立证据后在回执原样返回该对象。目标采用任务明确的规范标识，以 Unicode NFC 和精确字符比较，仓库、邮箱等目标的语义规范由宿主按当次源系统核实。
- 回执包含 `version: 1`、`binding`、`grant`、`execution` 和 `revocation`。 `grant` 记 `id`、`source`、`authorizer`、`actor`、`action`、`target`、`scope`、`valid_from`、`valid_until`。其中 `scope` 精确采用工具绑定的 `task`、`item`、`requirement` 和 `candidate`。如分项明示授权来源，来源须一致。出处须可定位受控原件。
- `execution` 记 `id`、`source`、`observer`、`actor`、`action`、`target`、`evidence_sha256` 和 `happened_at`。记录行为人与授权允许行为人一致，动作与目标也一致。观察者和原件来源须独立。 `revocation` 记 `grant_id`、`state` 和 `checked_at`。只有已核实的 `active` 可用。
- 时间使用带 UTC 时区的 ISO 8601。授权区间左闭右开，从动作发生覆盖到同一锁内的登记判定时点。最新撤销查询距判定不得超过 30 秒，且应晚于或等于动作时点。撤销与登记以此锁内判定时点排序。回执原件可用脱敏标识，明确责任、范围及可按权限回查的来源。事件保存当次回执和原判定时点，旧事件按原格式读回，旧通过依据不能补作新版新收尾所需的证明。

## 事实核实后按来源回查

询问只答依据。执行者核对原件和实际使用关系，发现旧结论错误立即留错，按原标准重算。新增、替换和延期仍走原来的入口。不要把更正当成授权。用户无需维护依赖表。

同项目需要逐号回查时，执行者在原 record 命令附 --fact，并在该次 JSON 证据的业务结果旁添加 sge_fact_v1 对象。普通证据、旧事件和未选择此项的同名附件不会触发。以下摘要占位文字须替换为真实的 64 位小写 SHA-256。引用的是对应事件文件的摘要，刚写入时即 head。记录自带来源、原项、责任、证据摘要和当前范围，禁止填私人路径。字段和版本使用确定的标识，版本须能区分多轮更正。

- 直接使用时填 {"basis":"原表校对依据","field":"柜/41/日期","version":"第一版"}。沿用原验收项的准确来源，同源同字段才回查。间接使用时填 {"basis":"两份统计结果","uses":{"S-001/R1":"上游通过事件摘要","S-002/R1":"另一通过事件摘要"}}。不要用提及的编号猜依赖。版本或已知依赖的摘要不明时填 null，单列待核。
- 核实更正时在原号以 failed 或 blocked 留新证。保留旧字段和版本，basis 写明新依据，另加 change 对象 {"prior":"本号原通过或上次更正事件摘要","to":"第二版"}。观察结果说明理由。首次写后查 fact_review.items 及每项来源、上下游、理由和待核动作。原通过没有小节时可在本次更正明确引用该原件，不能追溯套用旧附件。未显式登记的其他关系由执行者回原件核实，不能声称已全部覆盖。
- 其他关联原号分别留错误或受阻记录，沿用其字段或原 uses，另加 respond 数组列对应更正事件摘要。按同一项、入口和输入复验，带 --before 和全新证据，填现时版本或最新的上游通过事件摘要，另加 retests 数组逐一列本号历次对应失败和受阻事件摘要。先核上游再核下游。仅在旧输入允许据勘误重算时使用同一输入。固定旧值的样本保留原失败，另核合法新例。
- 多个原号分别确认同一更正时，changes 保留每份原件。来源、字段、旧版、新版和依据均相同才按一次更正核验。respond 可以引用其中任一真实事件，无需因另一个原号确认同一勘误而重复报错。每个原号仍须复验本号所有失败并核对最新上游结果。依据不一致、版本分叉或缺原件先查证。
- 读回以当前回查结果为准。旧页、旧通过和已归档件保留，已封存的失效范围由后续决定回链。来源冲突、循环和缺件先查依据。业务无关仍须遵守候选变化、授权和独验要求。事件摘要只证明所指字节，实际来源与业务值由执行者和独验方另核。旧工具无法核新限制，禁止降级收尾。

## 只剩专项时按原号继续

resume 和 handoff 的 handoff_details 列出当前原号、原项目恢复命令、专项来源、责任人、状态及下一步。origins 中 start 对应开工原件，事件号 0 表示开工，后续从 1 计。只有实际分拆记录才显示对应业务项。接手说明的负责人不替换原专项责任人。原始委托未核、事实待复验和审查条件仍各自有效。

未生成交接包时，按原号恢复并处理剩余事项。只有接手说明时，查最后一条说明，不把暂停当作正式延期。正常交接仍按原包和原摘要核对，包外说明不构成可继承的授权或已完成证明。遇到登记变动或写入忙碌时，先核工作区和在途事务，再重新读回。

### 纠正本地资料清理的误分类

仅限普通、本地、能逐件恢复的清理。执行者保留原号和首次分类。受信宿主在项目外核实委托、独立复核原件、恢复前的归档和当前工作目录，按当前开工、事件链、工具代次和真实差异，在 SGE_COMPAT_LEDGER 的 cleanup_reclassifications 登记独立意见。具体字段与拒绝条件见 [核对入口](tools/cleanup_classification.py)。执行者不得自行选择或填写证明。

运行 `python3 .sge/sge.py reclassify --id S-001` 时换成真实编号。只有已核实的可恢复清理可免交无关的产品源码差异。原始验收、独立审查、首败与同例复验仍须完成。产品修复、正式扩项、外部操作及高风险事项不可使用此例外。撤销或归档变化后须重新核对。

## 混合交付和 GitHub 分支结果（v0.10.2）

先核对用户真实授权及是否撤销。新任务含本地检查和远端交付时，在 start 使用
`--external --level local --accept 本地核验版本 --accept 回读远端提交 --local-item R1 --authorization '用户本次明确授权推送至org/project:refs/heads/main' --target org/project:refs/heads/main`。
授权说明须逐字使用“用户本次明确授权推送至”加完整目标，只有确实得到授权且仍有效才能填写。工具无法鉴别授权人。分支结果用“回读远端提交”或“核对远端提交”。纯本地项用“本地核验版本”“本地检查”“本地提交”“本地验证”“本地测试”或“离线检查”。额外条件单列验收，保留原始要求。逐项重复 --local-item，只标纯本地要求。未指定时沿用原行为。已有任务不改开工记录。

R1 照常记录。R2 只要求确认已经交付的分支结果时，保留真实 JSON 回执
`{"target":"org/project:refs/heads/main","ref":"refs/heads/main","commit":"完整提交号","ls_remote":"完整提交号\trefs/heads/main"}`
（JSON 中用 \t 表示制表符），在 record --outcome passed 时加 --github-readback。
工具以 origin 和 gh api 查询 GitHub，关单前再次核对。需要可访问目标的 Git、gh 及网络。
缺少明确授权、目标不符、远端变化或查询失败时保留待核，失败与同例复验分别留证。
历史回放离线核对。回读仅反映当时的分支结果，不能证明推送人、操作方式或授权有效期。
要求证明推送过程、部署、发版等仍走原证明流程。不要为补证重复推送。
