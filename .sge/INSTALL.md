# v0.6.0 稳定版 · 项目技能使用指南

## 选一种起点

准备 Git 和 Python 3.10 或更高版本，保留隐藏目录。先审阅模板来源、脚本与[第三方许可](../THIRD_PARTY_NOTICES.md)。

| 想做什么 | 从哪里开始 | 使用的版本 |
| --- | --- | --- |
| 新建项目，取当前正式版 | 下载并解压模板，在模板根运行 `python3 create.py my-app`。省略名称可交互选择 | 建仓时联网查询七个官方仓库的 GitHub latest 正式发布。锁定提交和目录摘要。无法取到或不兼容就停止，不降级 |
| 沿用随包版本 | 克隆 GitHub **Use this template** 创建的仓库，或直接用完整 ZIP | 按实际模板提交或压缩包使用随附的固定快照。当前源码含七项，旧版 v0.2.1 ZIP 默认四项。ZIP 尚无 Git 仓时，在其他仓库之外运行 `python3 .sge/sge.py setup --offline` 初始化 |
| 接入已有项目 | 用独立、干净的模板预览 `python3 .sge/sge.py adopt --target ../product --dry-run` | 审阅模板差异、项目定制和冲突后再应用 |

创建器默认只建本地，无需 `gh`，仍需联网取七项技能。新项目在模板旁，不覆盖同名目录。成功后用 `cd ../my-app` 进入项目。流程图与恢复步骤见[中文说明](../README.zh-CN.md)或 [English guide](../README.md)。

### 同时创建 GitHub 仓库

交互选择私有或公开，或运行 `python3 create.py NAME --private` 或 `python3 create.py NAME --public`。公开前先检查敏感信息。取技能、建项目前会检查 `gh` 在 GitHub.com 的登录账号、建仓权限和 Git 协议。

- 私有需 `repo`，公开也接受 `public_repo`。权限范围不明时停止，部分细粒度令牌也会如此。
- 默认沿用 `gh` 的 `git_protocol`。HTTPS 另需 `workflow`。可加 `--ssh` 使用已有的可信 SSH，须核实为同一账号，建仓 API 权限仍不可少。
- 交互预检失败可选 `1` 只建本地、选 `2` 改用 SSH 复查，或回车退出。非交互预检失败返回非零，尚未创建项目。

通过后取七项技能、建立本地初始提交。建仓前再核对账号，只建仓一次。确认所有者、仓库名、可见性和空仓状态后才推送。再次核实仓库身份，确认远端 `main` 完整 SHA 与本地首次提交一致，才报告成功。

失败不会自动重试写入、删除项目或扩权。已有本地提交就保留。建仓结果不明或同名时先确认仓库归属，推送失败先查远端是否收到提交，回读不明时只核对、不重推。不要直接重建。

进入产品根目录运行 `python3 .sge/sge.py doctor --offline`。检查 `ready`、`git_root` 和技能清单。`signatures_required` 为假。自检不授予外部权限。

新任务和已升级的项目均按证据收尾。过去的 `review_mode` 仅用于识别旧配置，不再启用签署服务。查看[历史签名](REVIEW.md)时按需使用原公钥名单。

## 技能都放在哪里

每个项目各自保存 `.sge/skills/<name>/` 和[锁文件](skills.lock.json)。日常操作不追踪上游最新版本，不依赖用户共享缓存，不改全局安装。项目 A 的升级、回滚或移除不应影响项目 B。

| 默认随附 | 用途 |
| --- | --- |
| `sge-governed-checkpoints` | 按任务事实分类 |
| `dashboard-governance` | 核对看板与任务登记 |
| `contract-first-delivery` | 检查已使用的合同包 |
| `doc-system-kb-builder` | 核验知识变化 |
| `pdi` | 复核问题并推动改进 |
| `llm-artifact-evaluator` | 评估结构化产物 |
| `review-heuristics` | 按需选用[反例与对照方法](REFERENCE.md#审查启发式) |

### 补缺与旧参数

只在缺少锁定内容且允许下载时运行 `python3 .sge/sge.py setup`。它按锁补缺，不查询新版。离线模式不会下载。已存在的内容被改写、混入额外文件或链接时，停止使用并保留现场。从可信来源恢复匹配的完整目录及权限，再离线自检，不要修改锁来迁就损坏内容。在技能目录之外保存日志和缓存。

七项全部随附。工作类型包含 `pdi` 或 `evaluation` 时选用对应专项技能。`--finding` 和 `--generated-artifact` 也会按规则加入对应类型。组合任务可以同时选用两项。检查本机项目副本和任务选择可运行以下命令。

```sh
python3 .sge/sge.py doctor --offline
python3 .sge/sge.py route --work repair
python3 .sge/sge.py route --work pdi evaluation
```

旧版的 `setup` 和 `doctor` 参数 `--extra pdi`、`--extra llm-artifact-evaluator` 继续兼容。[项目配置](project.json)中的 `optional_skills` 保留给旧配置，默认空列表也会安装并核验七项。不能通过删除目录关闭某项。已有选装目录的核对和回滚见[迁移说明](ADOPTION.md#从四项默认技能迁移到七项)。

产物评估器的实际入口可用 `python3 -E -s -B .sge/skills/llm-artifact-evaluator/scripts/evaluate_artifacts.py --help` 查看。请自行准备案例输入，发行仓示例目录不在技能快照中。保留 `-B` 可避免导入相邻模块时在受校验目录生成字节码。

## 只为这次任务使用全局技能

例如用户说“这次修复只用全局的 dashboard-governance”。Agent 从用户控制的 `AGENT_SKILLS_ROOT` 读取，未设置时默认 `~/.codex/skills`。使用受信的同名目录，核对 `SKILL.md` 声明名和所需脚本。不要从待审项目取得全局根目录。项目中的其他技能和下一任务仍按项目锁解析。

```sh
python3 .sge/sge.py route --work repair --global-skill dashboard-governance
python3 .sge/sge.py start --work repair --global-skill dashboard-governance \
  --goal '修复导出漏行' --builder developer \
  --accept '只改导出和测试，核对两行完整输出和空输入'
python3 .sge/sge.py resume --id S-001 --global-skill dashboard-governance
```

将示例身份和编号换成实际值。`route` 只预览。只指定本次分类命中的技能，项目锁定内容仍须完整。多个技能逐一重复 `--global-skill NAME`。登记保留来源类型、名称和摘要，不保存私人绝对路径、密钥或令牌。后续按以下规则执行。

- **同一任务**的 `resume`、`note`、`amend`、`record`、`continue`、`handoff`、`finish` 都由 Agent 按原先已确认的用户指示重复传入同一组参数。用户无需重新点名。记录只用于比对，不能单独授权执行本机代码。交接时无法确认原指示就先查可信来源。
- 漏传、换源、缺失、内容污染或摘要不符时阻断。核对原指示和记录，恢复受信版本后重试，不静默回退或改写旧任务。不要写进项目默认配置、宿主启动参数或下一任务。
- 单独核验知识时，如用户明确指定，可给 `kb-check` 加 `--global-skill doc-system-kb-builder`，见[核验示例](KNOWLEDGE.md)。CI 只用受信基线，不能按候选记录运行个人技能或候选检查器。宿主原生发现顺序另见[接入说明](adapters/README.md)。

## 升级和回滚

先保全本地改动。从独立、干净的新版本模板根目录预览 `python3 .sge/sge.py upgrade --target ../product --dry-run`。尚无接入基线的模板 Git 仓，可先从对应版本的干净模板用 `adopt` 核对并建立基线，再从新版升级。

把项目的 `.sge/skills/`、锁文件、来源声明、许可和对应工具放在一起审查。冲突先处理。确认预览无误后，将所选命令的 `--dry-run` 换成 `--apply`。回到产品根目录运行离线自检和实际任务预览。需要撤销最近一次接入或升级时，从独立模板运行 `python3 .sge/sge.py adopt --target ../product --rollback` 预览，核对本地备份和后续改动后才加 `--apply`。详见[接入与回滚](ADOPTION.md)。

## 核验安装目标

从受信发布记录取得目标清单文件 `.sge/template-sha256.json` 的 SHA-256，可用环境变量 `SGE_TEMPLATE_SHA256` 独立指定。没有外部摘要时只能证明与随包清单一致。先在独立干净模板运行升级。工具、技能和看板原件逐项验完才写入。已接入项目按接入历史验证工具，用户看板和指令段外仍归项目。升级回执区分技能来源变化和工具变化。相同版本号不代表工具相同。旧包仅证明实际恢复的内容。

运行 `python3 .sge/sge.py doctor --offline`，按返回的 portability.capabilities 从各技能目录查入口。治理分类查 task_classifier.py，看板查 validate_dashboard.py，合同校验查 validate_contract_package.py 和 examples/minimal-contract，知识增量查 check_kb_delta.py，交付复盘查 pdi 的 SKILL.md，结构评估查 evaluate_artifacts.py，审查启发式查 references/index.md。安装齐全仍需按任务事实选用。

运行 `python3 .sge/sge.py evaluation-example` 可读取结构评估的合同、模式与正反样本。在空临时目录按 files 键展开到 examples/minimal-evaluation 下，使用评估器的 --case examples/minimal-evaluation 和 --candidate candidates/candidate-pass.json 或 candidates/candidate-fail.json。后一例缺必需来源，应报告 EVAL-LINEAGE-MISSING。示例不包含盲测材料。
