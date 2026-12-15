# BM-SGE-Harness · v0.2.0 预览版

把开发约定、任务记录和四项治理技能放进项目。你只需描述问题，例如“导出两行数据时少了最后一行，请修复并补测试”。Agent 应主动选用技能，留下复现步骤、改动、验证结果和下一步，方便别人接手。

[English](README.md) · [协作分工](kb/docs/strategy/Strategy_Human_AI_Development.md) · [如何验收](kb/docs/strategy/Strategy_Capability_Delivery.md) · [任务登记](Dashboard/Sessions.md)

[下载完整 ZIP](https://github.com/buccaneermethodology/bm-sge-harness/releases/download/v0.2.0/bm-sge-harness-v0.2.0.zip) · [直接使用 GitHub 模板](https://github.com/buccaneermethodology/bm-sge-harness/generate)

**想要建仓当天的最新正式版**，下载并解压，检查文件后在 macOS 双击 `Create.command`，在 Windows 双击 `Create.cmd`。按提示输入项目名并选择本地、私有或公开。需要 Git、Python 3.10 以上版本及网络，创建 GitHub 仓库还需要已登录的 GitHub CLI。系统不允许双击时可使用下方终端入口。

**想直接在 GitHub 上开始**，点击上方模板链接。四项技能已经随仓附带，版本取自模板的最近一次更新。

## 第一次建项目

准备 Python 3.10 或更高版本和 Git。下载可信的模板 ZIP，解压到独立目录，打开终端进入含 `create.py` 的目录。检查脚本后任选一种方式运行。

```sh
python3 create.py my-app
```

把 `my-app` 换成新项目名。默认在模板旁新建本地 Git 仓并建立初始提交，已有同名目录不会被覆盖。成功后用 `cd ../my-app` 进入项目。也可运行 **`python3 create.py`**，按提示输入名称、选择本地或 GitHub。

即使只建本地项目，创建器也需要联网。它当场查询四个官方源在 GitHub 标为 latest 的正式发布，核对兼容性，锁定提交和文件摘要。查询、下载或核验失败就停止，不会悄悄换用旧版。

需要远端时，先确认有建仓和上传权限，检查 GitHub CLI 的 `gh auth status`。以下两种方式只选一种，`--public` 会让仓库内容公开。

```sh
python3 create.py my-app --private
python3 create.py my-app --public
```

**想直接用随包版本或不能联网？** 用 GitHub 的 **Use this template** 建仓后克隆，或直接把完整 ZIP 解压到项目目录，保留隐藏的 `.sge/`。这两种方式固定使用随附的四项官方快照，不用运行创建器或安装技能。只有 ZIP 目录尚未建 Git 仓时，才在其他仓库之外执行 `python3 .sge/sge.py setup --offline` 初始化 Git。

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
