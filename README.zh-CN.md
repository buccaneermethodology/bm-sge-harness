# BM-SGE-Harness · v0.13.0

外发结果可以直接凭任务内事实记录，无需授信服务。用户可以直接决定状态，验收只核本项，实际依赖和影响由执行 Agent 处理。[操作说明](.sge/COMPATIBILITY.md)。

[项目长期要求](.sge/PROJECT.md) · [指令共存和 Git 归属](.sge/ADOPTION.md) · [更新与回滚](.sge/UPDATE.md)

**v0.10.2 支持[分项核验和 GitHub 分支回读](.sge/JOURNAL.md)，区分历史文件与新增改动。**

**v0.10.1 修复升级后的历史缺证阻塞。** [兼容处理与口头例外](.sge/COMPATIBILITY.md)

**v0.10.0 加入复杂文字任务的独立审查判断，收尾页串起要求、首败、复验及后续选择。** [审查边界](.sge/REVIEW.md) · [过程检查](.sge/TESTING.md)

**v0.9.0 新增[只读治理测试](.sge/TESTING.md)。** 在交付前独立检查事实、证据及纠偏结果。**自 v0.8.0 起支持按原话和附件逐项验收。** 两个动作如果能分别失败，就要[分别记录结果和证据](.sge/SCOPE.md)。接手旧任务前核对[人工接续和升级依据](.sge/COMPATIBILITY.md)。无关任务可以在证据齐全时单独完成，其他未解决的失败仍会阻止全局通过。工具只提供提醒，执行者仍需读全原件、核对权限和[独立审查要求](.sge/REVIEW.md)。

本地过程排查可运行 `python3 -I -B .sge/sge.py process-check --id S-001 --symbol <符号> --caller <调用方>`。它只读跟踪源码、Git 工作树和任务事件摘要，列出覆盖差异并保留未知；不授予权限，也不代表业务验收。详情和证据 JSON 格式见[治理测试说明](.sge/TESTING.md)。

**从 v0.12.1、v0.12.0、v0.11.0、v0.10.2、v0.10.1、v0.9.0、v0.8.0、v0.7.0、v0.6.0 或 v0.5.0 升级。** 将核验过的 v0.13.0 完整包解压到项目外，进入新版目录运行 `python3 -I -B .sge/update.py --target "../我的项目" --dry-run`。默认保留原看板、项目定制和已有策略。如需同时更新两份未改动的原装策略，预览和首次应用均加 `--with-strategies`。核对差异后去掉 `--dry-run`。升级后用 `python3 .sge/sge.py rules` 和 `python3 .sge/sge.py strategy-check` 核对适用规则和策略差异。

把开发约定、任务记录和七项技能放进项目。你只需描述问题，例如“导出两行数据时少了最后一行，请修复并补测试”。Agent 应主动选用技能，留下复现步骤、改动、验证结果和下一步，方便别人接手。

[English](README.md) · [协作分工](kb/docs/strategy/Strategy_Human_AI_Development.md) · [如何验收](kb/docs/strategy/Strategy_Capability_Delivery.md) · [任务登记](Dashboard/Sessions.md)

[v0.13.0 下载完整 ZIP，含七项技能](https://github.com/buccaneermethodology/bm-sge-harness/releases/download/v0.13.0/bm-sge-harness-v0.13.0.zip) · [直接使用 GitHub 模板](https://github.com/buccaneermethodology/bm-sge-harness/generate)

**接手时先看还有什么没做。** 从[看板](Dashboard/README.md)进入任务。普通任务一页读完，多轮或高风险任务自动分成目标、执行和收尾三页。收尾页逐项列原要求的结果，并展示专项触发条件与检查理由；原件没有说明触发依据时会保留为未知。新增条件与旧证据分开保留。源码导入可以预检遗漏，正式暂存、提交和远端分别核对。新任务在收尾前需逐项 `record`，详见[日常用法](.sge/JOURNAL.md)。升级旧项目如需同步未修改的策略，请先读[升级选项](.sge/UPDATE.md)。

**新项目和升级项目都无需签名。** 按[长期方向与批次](.sge/DASHBOARD.md)用 `register` 登记待办，读回后获准才 `start --id` 开工，`record` 留证，`finish` 收尾。高风险工作先明确反例，对外动作仍要核实授权。旧任务用 `continue` 接续，[历史签名](.sge/REVIEW.md)按需查验。

## 产品源码放在哪里？

先确定**哪个 Git 仓库负责记录产品代码的改动**。从零开发时，直接在新项目里按惯例建 `src/` 等目录。已有产品仓库时，通常可以跳过建仓，直接接入 Harness。

| 你的情况 | 源码放法 | 对开发和验收的影响 |
| --- | --- | --- |
| 先用 Harness 建了试验仓，准备导入一份源码 | **同仓子目录**。把选定版本的源码放在新项目的普通目录 `my-app/product/` 下。 | 代码、测试和任务证据能一起追踪。保留上游原仓，单独安排后续同步。 |
| 产品已有仓库、提交历史和构建流程 | **原仓接入**。源码留在原处，从独立模板目录[预览接入](.sge/ADOPTION.md#先预览再写入)。 | 保留原有历史和构建入口。先核对开发指令和自动检查配置有无冲突。 |
| 产品和治理记录需要分别维护版本 | **独立双仓**。将 `product/` 与 `governance/` 并列放置。 | 治理仓看不到另一仓的源码差异。验收时要关联两边的版本、改动和测试证据。 |

**别把完整的 Git 仓库直接克隆进试验仓。** 嵌套仓库可能使任务登记或恢复中断。忽略整个目录又会漏掉其中的源码变化。详见[目录示例、导入核对和双仓验收](.sge/ADOPTION.md#产品源码放在哪里)。

## 新建或升级项目

**升级当前 APP 里的 Harness**，请在 macOS 双击该 APP 根目录的 `Update.command`。它会检查官方稳定版，有新版时列出差异、备份、升级并自检。无新版不写，遇冲突停下。旧预览包没有启动器，首次从独立新版包运行 `python3 -I -B .sge/update.py --target "../我的 APP"`。详见[首次迁移与保护范围](.sge/UPDATE.md)。

**想要建仓当天的最新正式版**，请使用包含七项技能的当前源码或相应完整包。检查文件后在 macOS 双击 `Create.command`，在 Windows 双击 `Create.cmd`。按提示输入项目名并选择本地、私有或公开。需要 Git、Python 3.10 以上版本及网络，创建 GitHub 仓库还需要已登录的 GitHub CLI。系统不允许双击时可使用下方终端入口。

**想直接在 GitHub 上开始**，点击上方模板链接。技能数量和版本取决于 GitHub 当前模板提交。需要七项时，请确认其中包含 `pdi`、`llm-artifact-evaluator` 和 `review-heuristics`。

## macOS 下载后打不开？

如果双击 `Create.command` 或 `Update.command` 提示“Apple 无法验证”，请先确认 ZIP 来自上方官方发布页，核对下载文件的 SHA-256 并检查脚本。来源不明、文件损坏或系统提示恶意软件时请停止。确认可信后，请按用途选择入口。

**升级已有 APP**，请进入该 APP 根目录，运行 `python3 -I -B .sge/update.py`。旧预览版请按[首次迁移](.sge/UPDATE.md#旧预览版第一次迁移)操作。

**新建项目**，使用下面任一方法启动 `Create.command`。

- **继续双击打开。** 关闭提示，进入“系统设置 → 隐私与安全性”，在“安全性”中找到刚被拦截的 `Create.command`，点“仍要打开”并确认。找不到按钮时，重新双击一次后立即查看。[Apple 操作说明](https://support.apple.com/zh-cn/guide/mac-help/mh40616/mac)
- **用终端启动。** 如果把完整发布包解压到了“下载”目录，打开“终端”，复制这一行并按回车。它会询问项目名和可见性，直接回车默认只建本地项目。

```sh
cd "$HOME/Downloads/bm-sge-harness" && /bin/sh ./Create.command
```

目录名不同（如 `bm-sge-harness-main`）时，替换命令中的目录名。新项目会出现在模板旁边。如需放在其他位置，先移动整个模板。无需关闭系统安全保护。如果已经看到“已创建本地项目”，请跳过创建步骤，推送问题见下文。

## 第一次建项目

准备 Git、Python 3.10 或更高版本和网络。进入解压后的模板目录，把 `my-app` 换成新项目名，**只选一条**。公开仓库的内容对所有人可见。

```sh
python3 create.py                      # 交互选择
python3 create.py my-app               # 默认只建本地
python3 create.py my-app --private     # 私有
python3 create.py my-app --public      # 公开
```

```mermaid
flowchart TD
    A{建在哪里？} -->|仅本地| C[获取并核验七项技能]
    A -->|私有或公开| B{账号、权限、协议通过？}
    B -->|通过| C
    B -->|未通过| X[尚未创建，见下方选项]
    C -->|成功| D[建立本地初始提交]
    C -->|失败| Z[停止，检查提示]
    D -->|仅本地| L[本地完成]
    D -->|需要远端| E{账号、协议仍一致？}
    E -->|是| F[建仓一次]
    F -->|已创建| G{所有者、仓库名、可见性、空仓均正确？}
    G -->|是| H[推送 main 一次]
    H -->|命令成功| I{仓库和完整提交号匹配？}
    I -->|是| J[上传确认成功]
    E -->|否| K[保留本地，按阶段核查]
    F -->|失败或不明| K
    G -->|否或不明| K
    H -->|报错| K
    I -->|否或不明| K
```

**仅本地**无需 GitHub CLI（`gh`），仍要联网取七项技能的最新正式版，核验兼容性并锁定提交和摘要。失败就停止，不降级。项目建在模板旁，不覆盖同名目录。成功后运行 `cd ../my-app`。

**选 GitHub** 时，交互和命令行都会在取技能、建项目前检查 `gh` 在 GitHub.com 的登录账号、权限和 Git 协议。用 `gh auth status` 查看账号。私有仓需要 `repo`，公开仓也可用 `public_repo`。权限范围无法确认时会停止，某些细粒度令牌也会遇到这种情况。

- 默认沿用 `gh` 的 `git_protocol`。HTTPS 上传工作流还需 `workflow`。
- 已配置可信 SSH 时，可用 `python3 create.py my-app --private --ssh`（公开用 `--public`）。必须核实 SSH 登录的是同一账号，仍需上述建仓 API 权限。
- **交互预检失败**时，按 `1` 只建本地，按 `2` 改用 SSH 重新检查，直接回车退出。非交互命令预检失败以非零状态退出，项目尚未创建。预检通过也可能被 GitHub 拒绝。

**想直接用随包版本或不能联网？** 用 GitHub 的 **Use this template** 建仓后克隆，或直接把完整 ZIP 解压到项目目录，保留隐藏的 `.sge/`。这两种方式都使用各自随附的固定快照。v0.13.0 ZIP 默认包含七项技能。无需运行创建器或安装技能。只有 ZIP 目录尚未建 Git 仓时，才在其他仓库之外执行 `python3 .sge/sge.py setup --offline` 初始化 Git。

## 创建或上传中断怎么办？

创建器不会自动重试写入、删除项目或扩大授权。先看停在哪一步。

| 停在这里 | 接下来怎么做 |
| --- | --- |
| 预检未通过，已退出 | 尚未建项目。修正登录、权限或协议后再运行，或只建本地。 |
| 本地已建，复查未通过 | 远端尚未创建。保留本地提交，检查账号和协议，不要重跑创建器。 |
| 已有本地提交，建仓结果不明或同名 | 保留本地项目。到 GitHub 查所有者、仓库名、可见性和提交记录。远端可能已建好，也可能是旧仓库。不要重建或向同名仓库推送。 |
| 推送报错 | 先按下方方法查提交。只有确认目标是本次新建的空仓，且地址、可见性和凭据都正确，才考虑手动推送。 |
| 推送后无法确认结果 | 可能已经上传。稍后只读核对仓库和提交号。若不同或查不到，先停下，不要重推。 |

**怎样核对 main？** 在新项目运行 `git remote get-url origin` 和 `git remote get-url --push origin` 核对读写地址，缺失或不符就停下。用 `git rev-parse main` 查看本地完整提交号（SHA）。在 GitHub 打开预期所有者名下的仓库，确认可见性，选 `main`，点击最新提交的短编号，在提交页复制完整 SHA。仓库正确且远端与本地首次提交的完整 SHA 一致，才算上传成功。若本地已有新提交，请对照创建器报错时打印的首次提交号。

**HTTPS 缺少 `workflow`**（如旧版提示 ``without `workflow` scope``）时，如果使用 GitHub CLI OAuth 且同意增加工作流写入权限，可手动运行以下命令并在浏览器确认。授权会影响该凭据能访问的其他仓库。只建本地无需授权。

```sh
gh auth refresh -h github.com -s workflow
```

环境令牌或其他凭据管理器需单独核查。不要分享令牌。**仅在推送失败且满足表中空仓条件时**，确认 Git 使用已更新的凭据，检查 `git log -1 main` 是原始提交，再在新项目中运行 `git push -u origin main`，随后核对完整 SHA。保留工作流，不要强推。

## 在新项目里开始工作

进入新项目根目录，运行以下命令。第一条检查本地环境，第二条预览一次修复任务会用哪些技能，不登记任务。

```sh
python3 .sge/sge.py doctor --offline
python3 .sge/sge.py route --work repair
```

确认 `ready` 和 `git_root` 均为真。审阅来源、许可和产品配置，确认已有可信的初始提交（直接使用 ZIP 时需自行建立），再开展需要比较变更的工作。用开发工具打开项目，确认它已读取 [AGENTS.md](AGENTS.md)，然后提出上面的导出问题。到[看板](Dashboard/README.md)找到任务编号和证据，接手时可以说“继续上次的导出修复”。

- **项目各自管理技能。** 默认从 `.sge/skills/<name>/` 读取。全局安装更新不会改变项目。仅当你明确说“这次用全局的 dashboard-governance”时，Agent 才应为该任务指定它。接手时 Agent 按已确认的指示重复传参，你无需重述。记录只供核验。缺失、损坏或来源变化会阻断，不能自动换源。详见[补缺、旧参数和指定全局技能](.sge/INSTALL.md)。
- **已有项目或需要升级。** 从独立、干净的新模板运行 `python3 .sge/sge.py adopt --target ../product --dry-run` 预览接入。已有接入基线时用 `upgrade`。按[接入与回滚](.sge/ADOPTION.md)审阅差异和冲突，再决定是否应用。
- **完成和发布分别判断。** 项目工具核对要求、差异和证据。发布、生产写入和外发数据另查授权。

## 检查范围与限制

`python3 .sge/sge.py check` 检查工作区变化，已提交的变化用 `check --base <起始提交>`。持续集成（CI）只用受信基线的工具和技能检查候选。管理员需另行配置合并保护。各开发工具加载指令和发现技能的顺序可能不同，自动选用仍在试验中，跨宿主验证尚未完成。检查结果不能证明 Agent 遵循了全部指令或业务结果正确。

[宿主接入](.sge/adapters/README.md) · [命令说明](.sge/REFERENCE.md) · [知识维护](.sge/KNOWLEDGE.md) · [试验方法](.sge/trials/README.md) · [模板许可](LICENSE) · [第三方许可](THIRD_PARTY_NOTICES.md)

## 维护者如何检查和同步技能

当前源码随附七项技能，其中审查启发式按[审查启发式](.sge/REFERENCE.md#审查启发式)选用。旧版 v0.2.1 ZIP 默认四项，GitHub 模板以远端实际提交为准。问题改进任务用 `--work pdi`，产物评估用 `--work evaluation`，无专项审查对象的普通修复仍选用四项治理技能。见[原选装项目迁移办法](.sge/ADOPTION.md#从四项默认技能迁移到七项)。

在独立的 Harness 模板仓库根目录运行 [sync_skills.py](sync_skills.py)。需要 Python 3.10 以上、Git 和访问 GitHub 公共接口的网络。默认不使用账号或令牌。

```sh
# 查询七项的锁定版、最新正式版与提交。追加 --json 可保留完整结果。
python3 -I -B sync_skills.py

# 预览一项或多项。使用 --all 可选择全部。
python3 -I -B sync_skills.py --skill pdi --skill llm-artifact-evaluator

# 将已审预览摘要保存为 PREVIEW。前后两次命令可用 --skill 名称 --version 正式标签 精确选择单项。
python3 -I -B sync_skills.py --skill pdi --skill llm-artifact-evaluator --apply --expect "$PREVIEW"
```

- 查版只请求版本和提交，不下载技能。某项失败时仍报告其他项。返回码 0 表示操作成功，发现新版也可成功。查询或校验失败返回非零。
- 预览和应用需要干净的模板 Git 仓库、空任务表和完整的模板清单。只处理选中且有新版的技能。预览在临时副本验证归档、名称、许可和目录摘要，列出变更文件，不运行下载的脚本。新标签必须高于锁定版本，同标签更换提交会被拒绝。
- 应用先核对起点提交、所选版本和全目录字节及模式与预览一致，然后在临时副本运行候选技能的离线自检和四种任务分类。临时目录不提供操作系统隔离，请只在可信环境中执行。知识检查器及配套四份合同的内容变化会阻断刷新，须先按[知识检查器合同](.sge/KNOWLEDGE.md)核对适配情况。许可变化也需单独审查。
- 通过后整批替换所选完整目录，更新锁、来源声明、受信锁摘要和模板的两份清单。写入前复查本地状态。可捕获的写入失败会尝试恢复旧内容。中断或恢复失败时若留有 `.git/bm-sge-sync`，请保全其中的原件与当前改动，逐项对照 Git 基线恢复，确认无误后移走备份。不要并发编辑或再次同步。
- 用 `git status --short` 和 `git diff` 复核改动及新增文件。运行下方回归，测试并提交模板变更后再用 `create.py`。工具不提交、不发布、不改全局安装或既有项目。已有项目单独从干净模板预览 `upgrade`。

### 安全运行模板回归

在已核实的新版分发仓运行 `python3 -I -B .sge/offline_checks.py`。[默认工作流](.github/workflows/template-tests.yml) 先检查离线技能和修复路由，再逐项执行清单、只读历史回放、授权与意图检查。回放模拟验证器的响应。测试进程拒绝网络和子进程调用。不要在旧版本上运行测试发现或触发旧工作流，部分旧脚本会建钥和签署。真实历史另按[查验说明](.sge/REVIEW.md)核实。其他集成和升级验证单独执行。
