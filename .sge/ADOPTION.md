# 把模板接入已有项目

在可信、干净的模板仓根运行命令。示例假设已有产品仓在同级目录 `../product`。两个目录须独立，不能相同或相互嵌套。使用 Python 3.10 或更高版本。用 Git 管理的项目还需要本地 Git。操作前保存工作区，避免其他程序同时写入。

## 先预览，再写入

```sh
python3 .sge/sge.py adopt --target ../product
python3 .sge/sge.py adopt --target ../product --apply
```

默认和显式 `--dry-run` 都只预览。先看 `changes` 中计划写入或移除的文件、`preserved` 中保留的本地内容和 `conflicts` 中的冲突路径。任一冲突都会使整批停止写入，原因见 `reasons`。命令行遇到冲突或错误返回非零。只有 `applied` 为真才实际改变文件或基线。重复执行相同接入不会重复添加段落或创建新备份。

接入工具不安装依赖，不提交文件，也不改变产品的 Git 暂存区。工作流文件可能在以后提交推送时触发自动化，先审阅其权限和行为。接入后按[安装说明](INSTALL.md)另行配置环境，在产品仓内核对 `python3 .sge/sge.py render --check` 和 `python3 .sge/sge.py doctor --offline`。现有看板和知识库可能需要项目维护者协调格式与规则。

## 管理哪些内容

| 范围 | 处理方式 |
| --- | --- |
| 根目录 `AGENTS.md`、`CLAUDE.md` | 只从模板取一对 `<!-- BM-SGE:BEGIN -->` 和 `<!-- BM-SGE:END -->` 之间的内容，含标记。已有指令按原字节保留，缺段时另起段落追加。指令需为 UTF-8。 |
| `.sge/` | 管理干净模板中的框架、配置、说明和测试，排除 Git 内部文件、Python 字节码和常见缓存。不会清空目标目录。 |
| `kb/data/strategy/` 与 `kb/docs/strategy/` | 只管人机协作和能力交付两份策略的 JSON 与对应阅读页。其他策略和业务知识不纳入。 |
| `.github/workflows/sge-check.yml` | 按整份文件比对，其他工作流不动。 |
| `Dashboard/*.md`、`Dashboard/dashboard_governance_contract.json`、`kb/README.md`、`kb/docs/README.md` | 首次接入只补缺失项。仅取看板顶层 Markdown，不复制历史证据。已有文件不改，升级不会把空白看板写回，也不会再补用户后来删除的页面。 |
| 产品根目录的 README、LICENSE、.gitignore 和其他产品文件 | 不复制、不覆盖。 |

标记缺失一端、重复或顺序错误会阻止合并。工具会检查段外明确的完整或严格 SGE 指令、`sge-governed-checkpoints` 引用，以及不兼容的 `.sge/project.json` 协议。发现冲突先核对原项目的授权和治理要求。文本匹配无法识别所有同义表述，预览时仍应阅读原指令。受管路径、备份路径及其子目录不允许符号链接。

## 升级和冲突

在新版干净模板仓根运行。普通接入不会替已有基线执行升级。

```sh
python3 .sge/sge.py upgrade --target ../product
python3 .sge/sge.py upgrade --target ../product --apply
```

“基线”是上次成功接入或升级时模板内容的 SHA-256 摘要。对指令只计算受管段。升级把基线、本地现状、新模板逐项对照。

- 首次遇到同名文件或受管段时，内容一致可以沿用，内容不同则报告冲突。普通本地指令没有受管段时可直接保留并追加。
- 本地仍等于基线时，可以更新到新版。双方已经改成相同内容时，只更新基线，`baseline_changed` 会显示这类变化。
- 只有本地改过整份文件且模板没变时，保留本地版本并列入 `preserved`。上游不再提供的受管文件也留在本地，不自动删除。
- 双方改出不同版本、本地删除受管文件或自行改变受管段时，先解决冲突。例子是项目和新版都改了 `.sge/project.json` 中的风险路径。先另存本地差异，审阅并确认新版与项目要求兼容，再将本地文件对齐已确认的版本，重跑预览。项目定制可在升级后单独合并和验证。工具没有强制覆盖选项。

## 回滚和备份

从独立模板仓运行，每次撤销最近一次成功的接入或升级。连续两次操作可先撤销升级，再撤销首次接入。

```sh
python3 .sge/sge.py adopt --target ../product --rollback
python3 .sge/sge.py adopt --target ../product --rollback --apply
```

返回的 `backup` 相对于产品仓根。每次变更前在 `.sge-adoption/<清单摘要>/before/` 按原相对路径保存被替换文件的原始字节。同层 `manifest.json` 保存原权限、前后摘要、基线和上一条记录。新增文件没有旧副本。成功后才更新 `.sge-adoption/HEAD`。回滚校验清单和旧副本，恢复旧内容并移除本次新增且未改动的文件。用户后来在受管段之外添加的指令和调整的已有文件权限会保留。若新增看板已写入工作记录，或其他待撤销内容有变化，整批回滚停止，先另存并人工核对。空目录和历史备份可能保留。

备份可能含有产品的私有指令。目录权限为 `0700`，副本为 `0600`。目录内独立的 `.gitignore` 使用 `*`，普通 Git 暂存和模板的产品差异检查会忽略整目录。Git 对已跟踪文件不执行忽略规则，工具发现索引包含备份时会停止。不要强制暂存、公开或随发行包分发该目录。新克隆不会带来本地历史，升级和回滚需要相应工作区的可信备份。

单文件用临时文件替换，已有文件保留 POSIX 权限位。工具未承诺保留所有者、扩展属性或访问控制列表。写入中遇到普通错误会尝试恢复已改的文件。多文件操作不保证断电时整体恢复。若有残留的 `.sge-adoption/lock`，先确认没有正在写入的进程，核对清单、工作区与备份后再处理。摘要能检查意外损坏，不能证明本地历史来源可信。

## 在 Python 中调用

以模板的 `.sge` 为导入路径，从 `tools.adoption` 导入 `adopt`。接口为 `adopt(source: Path, target: Path, *, apply=False, upgrade=False, rollback=False) -> dict`。返回可序列化为 JSON 的字典，始终包含 `conflicts` 列表。升级和回滚互斥。非法参数、不安全路径、缺失基线、备份损坏或读写失败会抛出 `ValueError`。

运行本地专项测试可使用 `python3 -B -m unittest discover -s .sge/tests -p 'test_adoption.py'`。测试在临时项目中执行，不需要网络。
