# 命令与检查范围

以 `python3 .sge/sge.py` 调用下表的子命令。JSON 写到标准输出，阻断返回非零。参数错误使用命令行帮助和非零返回。用户只描述任务，执行者负责这些判断。各命令可加 `--help`。

| 命令 | 适用情况 |
| --- | --- |
| setup、doctor | [锁定安装及运行前检查](INSTALL.md)。doctor 只检查，不下载。 |
| route | 只读任务分类，返回风险、需要的技能及其已核验入口。不会登记、批准或执行外部动作。 |
| start | 先运行 route 的同一分类器，核对任务归属并建立执行记忆，记录开工时的 Git 身份、既有工作和规则，返回新编号及下一步。 |
| resume、note | 读取原目标、实际变化、证据和下一步，或维护下一步。恢复不会重新认定旧结论有效。 |
| prepare | 主 Agent 提交实际候选。服务模式返回待审原件路径和 `sha256`，`--reason` 可选，仅作关注点。手工模式仍需填写理由。 |
| feedback | [服务模式下独立复核方给意见](REVIEW.md#日常由两个-agent-协作)。指定 `--id`、`--phase pre` 或 `final`、`--expected-sha256`、`--decision accept`、`changes_requested` 或 `insufficient` 及具体的 `--reason`。不更新任务完成状态。 |
| admit、finish | 主 Agent 分别[核实前审和结束任务](REVIEW.md)，两种方式均重验身份与证据。 |
| render、kb-check | [重建策略或核验已采纳的知识增量合同](KNOWLEDGE.md)。 |
| check | 从工作区或指定基线反向核对登记、变更、证据和复核结果。 |
| adopt、upgrade | [从受信模板预览接入、升级与回滚](ADOPTION.md)。 |

## 一个修复任务

下面的编号和身份仅作示例。开始前先看主线及现有任务，已有相同目标时使用 resume。正常实施由执行者主动发起，无需用户重复这些命令。

```sh
# 仅在需要预判时单独执行 route。
python3 .sge/sge.py start --work repair --goal '修复导出时漏掉最后一行的问题' \
  --builder developer --track BI-001 \
  --accept '运行导出入口，两行完整输出、空列表保持空。只改导出模块和相关测试，复测边界并由独立人员审查。'
python3 .sge/sge.py resume --id S-001
python3 .sge/sge.py note --id S-001 --next '已复现，开发者接下来修复并复测'
```

原约定允许选用 `--scope 'src/*' --scope 'tests/*'` 约束路径。涉及已采用的机器合同用 `--contract` 指向项目内合同包。保留完整验收清单，避免只写实现方法。修改后将输入、命令、预期、实际输出及失败记录保存在本次任务目录，按[复核说明](REVIEW.md)继续。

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

默认交付分为项目指引和可观察检查两层。工具可以验证文件、输入类型、签名和关联关系，不能证明前审发生的真实物理时间、用户授权真伪、模型是否理解了规则或业务期望是否正确。对于重要项目，请由宿主保护审查身份、控制写入时点并配置分支保护。

## 审查任务卡

新模板默认附带七项技能。遇到用户行为、状态变化或结果有效性的审查对象，负责分派的 Agent 在 `route` 或 `start` 明确加上可重复的 `--review-target behavior`、`--review-target state` 或 `--review-target result`。工具也会识别目标中的部分明确表达，例如“撤销”“保存后”“结果有效性”。自动识别不能覆盖所有描述。一般咨询、导航、纯润色无需派卡。明确要求必用时加 `--heuristics required`。

```sh
python3 .sge/sge.py route --work repair --review-target state
python3 .sge/sge.py start --work repair --review-target state --heuristics required \
  --goal '保存后重开丢失编辑内容' --accept '分别核对修改前后及保存失败的重开结果' --builder developer
```

首次登记在任务目录的 `review-cards/` 写入 `semantic`、`design`、`validation` 三张 Harness 卡片。将返回的 `review_cards` 摘要和对应角色单独交给接收者，优先交给独立语义审查者。摘要随任务原件纳入实施者签名。保留原始可信值，不能用收到的待审文件重新计算期望值。接收、恢复和交回前都要按原角色和摘要复验。以下变量分别填首次登记的任务号与该角色的原始摘要。

```sh
python3 .sge/sge.py review-card --id "$TASK" --role semantic --expected-sha256 "$SHA"
python3 .sge/sge.py resume --id "$TASK"
```

已有实施者签名时，恢复与接收需要设置项目外的 `SGE_BUILDERS` 名单并验证原件签名。未签署的 `resume` 只能核对当前记录的一致性，不能证明首次选择。始终用单独保存的原始摘要运行 `review-card`，缺原始摘要时暂停交接。用外置工具签发或接收已选包卡片时同时核对目标项目锁和目标目录。

Harness 用项目锁核准包来源、提交、入口和整树摘要，并调用 SGE 的 `verify_package` 检查身份及约定。卡片使用 Harness 的 `harness_review_card_v1`。该入口不调用会拒绝项目锁的独立选包流程，不接受全局替换或外部路径。与原生 SGE 任务卡不能混用。

- `ready` 表示能读取该包。只从返回的 `selection.entry` 阅读，按入口指引选择方法，回传承诺、反例、对照、反证与未决项。卡片本身不证明审查已经完成。
- 默认可选，首次选择时仅整个目录缺失可记作 `optional_unavailable`，明确告知未使用并继续普通审查。后续恢复不会自行补选。必需时缺包、残缺、内容改变、卡片被改或锁冲突均停止相关步骤，保留现场并恢复获准版本后复验。安装、离线自检和创建仍严格要求七项齐全。
