# 一项任务怎样从开工走到按证据收尾

从[看板](../Dashboard/README.md)点开[任务登记](../Dashboard/Sessions.md)的交付链接。先看[方向、仅登记、原号开工、整体回查](DASHBOARD.md)。新任务的首次登记留在 README.md，当前进度见 Progress.md。普通任务看首页。多项要求、专项动作、高风险、指定阶段、失败或交接时，首页链接到 Goal.md、Execution.md、Closeout.md。未完成时最后一页显示阶段小结。在途旧任务用[原编号接续](REVIEW.md)。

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

附 `--replaces R1 --decision decision.md` 替换原项。延期用 `--defer R1 --decision decision.md` 代替 `--accept`，同样附 `--source` 和 `--because`。决定文件在本任务内，注明有权人、依据、有效范围、影响、接手人和恢复条件。程序保留原项与决定，不能验证授权真伪。延期项始终明示未实现，全部延期不得关单。跨任务决定还需在[决策表](../Dashboard/Decisions.md)登记。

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
