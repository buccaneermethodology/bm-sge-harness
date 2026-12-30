# 人工接续与升级核验

[看板](DASHBOARD.md) · [命令](REFERENCE.md) · [升级](UPDATE.md) · [本地文件核对](tools/verification.py)

## 先区分状态和验收

用户明确决定暂停、取消、关闭或恢复某项任务时，执行者用 `status --id S-001 --state closed --source "用户本轮决定" --reason "实际原因"` 记录对应状态，按实际任务替换参数。无需补授信记录、独立证明或其他任务的结项意见。原失败、未验项和已有结项原件保留。该决定不能证明产品已经通过测试，也不会批准推送、发布或其他外部操作。

按原条件验收时使用 `finish`。另一任务仍在办、失败、已取消，甚至旧版材料不足，都不能单独决定本项能否完成。执行者负责查实际依赖和影响。例如清理任务改到了升级要保留的文件，执行者应核对本次升级的保全条件、比对文件和复验。在没有证据时保留未知，不能由两项任务的编号、重叠路径或状态推断文件已经损坏或没有影响。

## 人工在办

先用 `resume` 对照原目标、登记行、同号 README、交接材料和未解失败。下列命令适用于已有人工在办且没有机器开工原件的任务。换成真实任务号和执行人，第二步使用第一步返回的 preview_id。

```sh
python3 .sge/sge.py continue --id S-001 --manual --actor worker --preview
python3 .sge/sge.py continue --id S-001 --manual --actor worker --apply "$PREVIEW_ID"
python3 .sge/sge.py resume --id S-001
```

1. 工具核对原登记和本地原件，展示当前可见的要求及已有差异。若主表截短了目标或条件，执行者应从原件补全，在同号任务目录的 `handoff.json` 中写入完整 goal 和 criteria 数组。可以同时给出 counterexample。原始登记摘要必须与补全内容相符。可直接核清的简短单项无需另写文件。
2. 有额外检查或历史失败时，按原件在同一交接文件的 checks 和 failures 数组中逐项列出。每项包括原条件 parent、预期 expected、入口 entry、输入 input、原件相对项目根的路径 source。来源必须是该任务原件。执行者要回查原文，工具不从一行摘要猜测历史隐含的未验项。范围版本另见[逐项核验](SCOPE.md)。
3. 应用前重核预览绑定的原件、规则、索引和工作区。原登记号继续使用，接续文件为 `manual/accession.json`。原始开工时间、原执行人未知时仍保留未知。旧改动不归新执行者。预览摘要只用于确认输入一致。
4. 在本项 manual 子目录保存证据，用 `record` 分别核实原条件 R、额外检查 M 和历史失败 F。失败复验沿用入口及输入，写明 `--before` 并提供新证据。核完后按原号 `finish`。返回的 continuation.review_id 只标识本次接续、事件链和对象，不能据此宣称独立验收通过。

### 中断恢复

发现 registry_busy 或 manual_recovery_required 时先停写。备份主表、任务目录和 `Dashboard/.manual-transaction`，如有 `Dashboard/.manual-transaction.committed` 一并保留。核对写入进程和锁归属，禁止超时抢锁。逐项核实 intent.json 以及文件写入前后的字节。将规范 JSON 的 verification.pin 作为 TRANSACTION，运行 `continue --id S-001 --manual --actor worker --recover "$TRANSACTION"`。

未提交的事务只回退已知变化。已提交的事务复核末态。发现第三种内容时停止，保留现场。缺少原件时在备份副本核查，不从残存文件补造完成标记。已接续在办任务的恢复目录与 `manual/recovery.json` 一起核验。其余恢复档案按返回的 archive 和 archive_pending 交接保全。恢复记录不能作为验收证据。

[人工接续测试](tests/test_manual_continuation.py) · [本地原件与恢复测试](tests/test_local_continuation.py)

## 升级与后继

升级前保留提交、索引、工作区、未跟踪文件和原始任务证据。按[升级说明](UPDATE.md)核对发行来源、预览、冲突、备份、实际安装结果和回退条件。升级中断时核实备份和升级锁，不运行半升级的目标工具。

旧版结项原件保留当时的结果。工具或规则指纹有变化时明确标明未按新版复验，旧交付不能自动认作本次成果。历史缺口如实列入报告，不要求另建仓外台账，不能靠新版本号补齐旧证。原执行位缺少记录时保留未知。执行者核对同路径前后内容和实际使用方，必要时按原条件复验。

`successor` 适用于独立比对本次分发和本地保留材料。旧任务原件不可重放、旧内容缺少对应基线时，清单保留缺口。执行者核实影响。本项原件损坏、分发目录不一致或意见与受验提交不符时，本次核验仍无法通过。复核意见按[命令说明](REFERENCE.md#后继版本的独立复核)直接核对，不要求额外授信。

## 检查结果能说明什么

|命令|核对对象|不能据此推断|
|---|---|---|
|resume、overview|当前要求、事实、缺口和状态|业务验收通过|
|status|用户决定和原始记录|技术结果变成通过|
|finish|本项结项事实|全局已检查或获准发布|
|check|全局问题和未复验历史|他项问题会自动阻断本项|
|check --base REF、check --ci --base REF|本区间的变化和全局提示，持续集成还须核实不同于当前提交的祖先基线|本区间等于整个项目|
|successor|分发范围及复核意见与候选是否相符|独立人员身份、旧任务通过或对外权限|

查看全局结果时核对 global_verified、global_status、global_blockers 和实际检查范围。未运行、未覆盖和未知各自保留。自动化不得只凭退出码或已完成任务数量宣告全局通过。
