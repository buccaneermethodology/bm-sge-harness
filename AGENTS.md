<!-- BM-SGE:BEGIN -->
# 项目开发约定

跟随用户的语言。主动按任务选择技能，无需用户点名。以下命令在项目根运行。简单只读问题直接回答，普通错字做机械检查。持续研究、实验、修复、交付和已有任务都要跟踪，即使只产生报告。

## 先找任务，再选入口

1. 查[任务登记](Dashboard/Sessions.md)和[知识入口](kb/README.md)。目标已登记就运行 `python3 .sge/sge.py resume --id S-001`，换成实际编号。核对原目标、未解决项、来源和差异。多项待选可先运行 `resume`。
2. 新任务用下例替换为真实目标、执行者和验收条件。末尾按需追加参数。`start` 自带分类和登记回读。只预判才用 `python3 .sge/sge.py route --work repair`，预判不保存选择。

```sh
python3 .sge/sge.py start --work repair --builder developer \
  --goal '修复导出遗漏末行的问题' \
  --accept '命令行导出两行应完整，空输入不得多出数据。只改导出和测试，运行回归并独立复核。'
```

- 修复用 `repair`，新增能力用 `implementation`，实验、研究、知识、规则、发布依次用 `experiment`、`research`、`knowledge`、`policy`、`release`。按需组合，问题改进和产物评估见[命令说明](.sge/REFERENCE.md)。金额、权限、身份、状态转换、稳定规则或验收变化加 `--high`，外部影响加 `--external`，已有机器合同加 `--contract 相对目录`。事实变化重新判断，保留原约定和失败记录。
- **默认用项目版。** 核读返回的 `entries` 中适用指令并落实。以工具核验的 `.sge/skills/<name>/` 为准，不凭宿主同名技能的显示顺序换源。默认只用治理核心的分类能力，已有严格协议继续执行。
- **仅用户明确指定本任务用全局版时**，在 `route` 或 `start` 加 `--global-skill 名称`，多个名称逐项重复。若先预判，登记时再次传入。只读用户信任的 `AGENT_SKILLS_ROOT`，未设置时用 `~/.codex/skills`，核对声明名及所需脚本。其余技能和新任务仍用项目版。禁止写成项目默认，禁止从候选配置取得信任根。
- 保留来源类型、名称和摘要，不把私人路径、令牌或密钥写入任务或公开材料。同一任务的 `resume`、`note`、`admit`、`prepare`、`finish` 均由 Agent 按已确认的用户指示重复传入原有全部 `--global-skill NAME`，用户无需重复点名。任务记录仅供比对，不得单独作为授权。明确指定全局知识技能时，`kb-check` 加 `--global-skill doc-system-kb-builder`。缺失、污染、名称不符或摘要变化就停止相关操作并报告，禁止自动回退、重写记录或绕过检查。CI 只用受信基线的工具、锁和技能，不执行候选或个人提供的检查器。

- 如设计、独立语义审查或验证涉及用户行为、状态变化、结果有效性，分别按需加入 `--review-target behavior`、`state`、`result`。明确必用时加 `--heuristics required`。按[审查任务卡](.sge/REFERENCE.md#审查任务卡)向对应角色交接首次摘要，优先交给独立语义审查者。接收和交回时执行 `review-card`，恢复时用原选择复验。仅在 `ready` 时读取所选项目入口，禁止绕过项目锁或改用全局审查启发式。

## 实施与交付

高风险或外部任务先固定正确预期和反例，按[复核说明](.sge/REVIEW.md)完成独立前审和 `admit` 再改。外部动作另核实具体授权。授权内持续实施和测试，修复先复现再用同一案例回归。保留真实入口、输入、预期、实际结果和可执行测试。

在返回的任务目录保存证据、失败与修复、知识影响和下一步。由未参与实施的复核者核对原目标和实际差异，按说明完成 `prepare` 和独立签署。不得自签。缺少最终复核时完成可做的本地工作，用 `python3 .sge/sge.py note --id S-001 --next "原因、接手人及下一步"` 交接，保持待验收。复核通过后运行 `finish` 和 `python3 .sge/sge.py check`，已提交的范围加 `--base 起始提交`。检查失败保留原始结果，不能声称通过。

[人机协作](kb/docs/strategy/Strategy_Human_AI_Development.md) · [交付策略](kb/docs/strategy/Strategy_Capability_Delivery.md) · [看板规则](Dashboard/Rules.md) · [技能来源](.sge/INSTALL.md)
<!-- BM-SGE:END -->
