# BM-SGE-Harness · v0.2.1 预览版

把开发约定、任务记录和四项治理技能放进项目。你只需描述问题，例如“导出两行数据时少了最后一行，请修复并补测试”。Agent 应主动选用技能，留下复现步骤、改动、验证结果和下一步，方便别人接手。

[English](README.md) · [协作分工](kb/docs/strategy/Strategy_Human_AI_Development.md) · [如何验收](kb/docs/strategy/Strategy_Capability_Delivery.md) · [任务登记](Dashboard/Sessions.md)

[下载完整 ZIP](https://github.com/buccaneermethodology/bm-sge-harness/releases/download/v0.2.1/bm-sge-harness-v0.2.1.zip) · [直接使用 GitHub 模板](https://github.com/buccaneermethodology/bm-sge-harness/generate)

**想要建仓当天的最新正式版**，下载并解压，检查文件后在 macOS 双击 `Create.command`，在 Windows 双击 `Create.cmd`。按提示输入项目名并选择本地、私有或公开。需要 Git、Python 3.10 以上版本及网络，创建 GitHub 仓库还需要已登录的 GitHub CLI。系统不允许双击时可使用下方终端入口。

**想直接在 GitHub 上开始**，点击上方模板链接。四项技能已经随仓附带，版本取自模板的最近一次更新。

## macOS 下载后打不开？

如果双击 `Create.command` 提示“Apple 无法验证”，请先确认 ZIP 来自上方官方发布页，核对下载文件的 SHA-256 并检查脚本。来源不明、文件损坏或系统提示恶意软件时请停止。确认可信后，以下两种方法任选一种。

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
    A{建在哪里？} -->|仅本地| C[获取并核验四项技能]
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

**仅本地**无需 GitHub CLI（`gh`），仍要联网取四项技能的最新正式版，核验兼容性并锁定提交和摘要。失败就停止，不降级。项目建在模板旁，不覆盖同名目录。成功后运行 `cd ../my-app`。

**选 GitHub** 时，交互和命令行都会在取技能、建项目前检查 `gh` 在 GitHub.com 的登录账号、权限和 Git 协议。用 `gh auth status` 查看账号。私有仓需要 `repo`，公开仓也可用 `public_repo`。权限范围无法确认时会停止，某些细粒度令牌也会遇到这种情况。

- 默认沿用 `gh` 的 `git_protocol`。HTTPS 上传工作流还需 `workflow`。
- 已配置可信 SSH 时，可用 `python3 create.py my-app --private --ssh`（公开用 `--public`）。必须核实 SSH 登录的是同一账号，仍需上述建仓 API 权限。
- **交互预检失败**时，按 `1` 只建本地，按 `2` 改用 SSH 重新检查，直接回车退出。非交互命令预检失败以非零状态退出，项目尚未创建。预检通过也可能被 GitHub 拒绝。

**想直接用随包版本或不能联网？** 用 GitHub 的 **Use this template** 建仓后克隆，或直接把完整 ZIP 解压到项目目录，保留隐藏的 `.sge/`。这两种方式固定使用随附的四项官方快照，不用运行创建器或安装技能。只有 ZIP 目录尚未建 Git 仓时，才在其他仓库之外执行 `python3 .sge/sge.py setup --offline` 初始化 Git。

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

- **项目各自管理技能。** 默认从 `.sge/skills/<name>/` 读取。全局安装更新不会改变项目。仅当你明确说“这次用全局的 dashboard-governance”时，Agent 才应为该任务指定它。接手时 Agent 按已确认的指示重复传参，你无需重述。记录只供核验。缺失、损坏或来源变化会阻断，不能自动换源。详见[补缺、选装和指定全局技能](.sge/INSTALL.md)。
- **已有项目或需要升级。** 从独立、干净的新模板运行 `python3 .sge/sge.py adopt --target ../product --dry-run` 预览接入。已有接入基线时用 `upgrade`。按[接入与回滚](.sge/ADOPTION.md)审阅差异和冲突，再决定是否应用。
- **复核与发布。** 自检通过只说明本地基础检查通过。关闭受治理任务前需配置[独立复核身份](.sge/REVIEW.md)并完成验收。发布、生产写入和外发数据另查授权。

## 预览版能验证什么

`python3 .sge/sge.py check` 检查工作区变化，已提交的变化用 `check --base <起始提交>`。持续集成（CI）只用受信基线的工具和技能检查候选。管理员需另行配置合并保护。各开发工具加载指令和发现技能的顺序可能不同，自动选用仍在试验中，跨宿主验证尚未完成。检查结果不能证明 Agent 遵循了全部指令或业务结果正确。

[宿主接入](.sge/adapters/README.md) · [命令说明](.sge/REFERENCE.md) · [知识维护](.sge/KNOWLEDGE.md) · [试验方法](.sge/trials/README.md) · [模板许可](LICENSE) · [第三方许可](THIRD_PARTY_NOTICES.md)
