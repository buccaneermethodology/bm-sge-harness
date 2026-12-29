# 旧版已结项记录与本次例外

已知正式版 v0.5.0 至 v0.10.0 的旧任务保留当时的结项事实。原件核对通过、未发现交付路径重叠和明确依赖时，新任务可以关单，未按新版复验的旧成果不计入新版验证。仅在自己的看板目录起草、未声明依赖且没有产品差异时，旧版另一任务的一般未解决失败仍在全局保留。该任务本身不因此关单。

用户已明确口头或书面接受某个历史缺证风险时，由执行者在原本的 finish 命令追加 `--history-exception S-001 "用户同意仅本次草案不受旧记录缺证影响"`，替换为实际旧号及原意。当前任务由 --id 指定。无需用户操作、重复授权、独立证明或外部登记。说明随收尾保存，不能作为新授权复用。不要把文档示例或模型推测当作同意。

旧原件破损、同一交付文件被修改、当前任务自身缺证与外发权限另核。已有受信历史仍按原绑定核对。旧工具无此开关。尚未升级的 v0.10.0 在途任务可先从新版包用 --project 指向原项目处理，须保持开工时工具和规则一致。先预览再升级。以下为需要正面证明历史、接续变更和独立验证时的专门流程。

# 人工接续与升级核验

[看板](DASHBOARD.md) · [命令](REFERENCE.md) · [升级](UPDATE.md) · [受信来源与绑定](tools/verification.py)

## 使用边界

受信宿主是独立掌握原始登记、发行来源、权限和参与者身份的调用方。它负责在仓外受控目录维护只读 JSON 台账。工具通过 SGE_COMPAT_LEDGER 接收宿主选中的绝对路径。不得让候选设置这个变量、生成批准或修改台账。跨仓检查只从可信版本运行工具和技能，用 --project 指向待查副本。树外文件位置和摘要只能限制误用，不能区分同一系统账号下的不同人员。无法独立核实来源时，不提供批准。无需创建密钥或连接服务。

台账 version 为 1，repo 为原仓固定标识，anchor 为受信祖先提交全值，tree 是 verification.tree_id 对准入副本的结果。generation 由宿主分配，每次换基线、规则、批准、权限或候选并使旧结论失效时换代，不可复用。为同一代追加对应预览的批准无需换代。宿主另查原仓与副本的对应关系。文件应为普通文件，不允许链接和重复 JSON 键。下文的 pin 为 verification.pin，采用 common.encoded 的规范字节。epoch 还绑定实际工具、规则、技能、策略和安装代次。独立意见均含 actor、origin、independent=true，不允许参与者自行复核。台账按操作增加以下字段。测试只使用虚构回执。

## 人工在办

先 resume 核主线、原目标、原交付路径、完整验收、历史进展和未解失败。以下为已有人工在办的调用格式。实际任务号、执行人、摘要和输入由宿主确定。

```sh
python3 .sge/sge.py continue --id S-001 --manual --actor worker --preview
python3 .sge/sge.py continue --id S-001 --manual --actor worker --apply "$PREVIEW_ID"
python3 .sge/sge.py resume --id S-001
```

1. 由原保管方和独立方分别取得首次登记及接手前已有的交接版本。manual 按任务号索引，包含独立意见、repo、task、goal、criteria 数组、counterexample、handoff、subject 和 versions。每版给出八列 row、独立来源文件的相对路径 source、该文件的 sha256，路径与摘要须逐对匹配。最后一版与当前行一致，前后进展分别列示。references 将获准的看板原件路径映射到字节摘要，files 是原任务目录的 verification.inventory，均从受信存档取得。checks 与 failures 必须分别列出所有必验分项与历史未解决样本，确无此类义务才给空数组。每项包含原条件 parent、预期 expected、引用 references 的 source、入口 entry、输入 input。宿主对完整性负责，不能只截取已通过项。
2. --preview 不写任务，展示原版本、现行行、拟追加条件、已有差异和 preview_id。缺资料时先按错误核查原件。核实后由宿主在 approvals 的该摘要下给出独立意见、operation=continue、receiver 和 approved=true。应用时重新核对全部输入。主表沿用已有编号，manual/accession.json 标识当下接续。原来开工时间未知仍为空，旧贡献不归新执行者。
3. 证据放在本项 manual 子目录，逐项 record。原条件 R、额外分项 M、历史失败 F 均要满足。原失败按同入口、同输入复跑，写 --before。新失败保留独立证据。原目标不得用延期、替换或旧通过事件消除。接续只支持核验既有交付，不得借此接管新产品改动。resume 的 continuation.review_id 绑定接续、事件链和受验对象。宿主在 acceptance 的该键下给独立意见、verified=true、subject、完整且排序的 items、空 unresolved 和 evidence 来源，再按原号 finish。历史凭据及复核来源须保留供复查。
4. 出现 registry_busy 或 manual_recovery_required 先停写。维护者确认无存活写者，备份现场及 Dashboard/.manual-transaction，核实原锁归属后由维护者处理遗留锁，禁止超时抢锁。核 intent.json 的 pin 和逐文件前后像，宿主在 recover 按该摘要指定恢复者。用 continue --id S-001 --manual --actor worker --recover "$TRANSACTION"。未提交仅还原本次已知变化，已提交只核读，第三种内容拒绝覆盖。残缺意图或不可核原件须在备份副本人工恢复。在办接续的恢复档案留在 manual 下，逐次核对并随收尾封存，不得冒充验收证据。若还没有接续或已经封存，archive_pending 为真，维护者另核 Dashboard 下的恢复原件并保全转存，未处置前不得据此宣布全局通过。

[接续正反例](tests/test_manual_continuation.py) · [事务和组合样例](tests/test_compatibility_flow.py)

## 升级与后继

- 升级前从可信旧版逐项核验，冻结原仓、提交、索引、工作树、未跟踪文件、变更归属和证据。history 按编号存独立意见、repo、snapshot、candidate、原开工 base 和 index、旧工具指纹 tool、version、rules、configuration、verified 与 evidence。snapshot 由 history.snapshot 在独立保管的升级前版本取原行、目录、执行位和内容，configuration 对应原路由、项目配置、技能锁三个文件的字节摘要。旧版原件缺失不得从当前目录倒推。
- install 记录独立意见、participants、repo、epoch、operation、transaction、before_version、after_version、before_tool、after_tool、verified、evidence 和 changes。每条 changes 按获准升级文件列出更新前后标识，工具指纹用 verification.policy。回退须明确 rollback_authorized。先核版本来源和实际事务，不能只填版本字符串。原规则不同且无可信升级记录时拒绝。当前只核单步升级，历史版本及旧工具必须精确匹配升级起点，跨多次安装须分段核对，不能用最后一次升级代替整条链。升级中断时由受信工具查备份和升级锁，不能运行半升级的目标工具。
- current 按原号存独立意见、task、epoch、archive 和 candidate 两个 pin、clear、missing 和权限 permissions、合同 contracts、风险 risk、验收 acceptance、依赖 dependencies 的核实依据。新风险只按当前要求解除。旧在办另由 reassessment 绑定原记录、事件头、当前差异、操作及 epoch 的联合 pin，含独立意见、task、operation、verified、missing、evidence。每个需放行的动作重核，不能继承旧批准。
- successors 按旧任务号与路径绑定 owner、before、after、epoch、evidence 和独立意见。核实新任务实际起点和新交付，完成后追加 completion 原件的 pin。多方争抢、缺交接和旧起点不符均拒绝，复杂链须逐段证明，不得直接跳过中间变化。
- isolation 按本任务号或 range 再按旧任务号索引。只有宿主完整核查双方候选、当前适用规则、读写和共享依赖后才可给出独立意见、participants、task、other、epoch、evidence、候选 pin、local、remote、local_dependencies、remote_dependencies、complete 和 shared_base_verified。候选摘要字段名为 candidate。缺清单、共享对象或无法证明无关时不放行。此记录仅限定当次局部判断。

[历史与现时检查实现](tools/history.py) · [升级前像及回执样例](tests/test_history_verification.py)

## 调用方判断

|命令|可用结果|不能据此推断|
|---|---|---|
|resume、overview|readback_only，查看原件与错误，无法核实所查对象时非零|验收通过|
|finish|done，单项完成，global_verified=false|全局通过或发布许可|
|check|全量通过时为 verified 且 global_verified=true|正式发行或业务批准|
|check --base REF|区间通过为 range_verified，global_verified=false，检查 global_blockers|全局通过|
|check --ci --base REF 或 CI=true|要求受信祖先基线与当前提交不同，全局与区间均通过才为 verified|外部操作授权|

自动放行须同时核实预期入口、提交和代次、退出码 0、正确作用域、verified 和 global_verified=true。未知状态、缺字段、阻断或未覆盖不得自动放行。历史完成清单、局部结果和退出码单项都不能取代上述判据。

### 恢复档案的连续核对

新接续创建独立的 manual/recovery.json，逐次固定本号应有的恢复事务和各自原提交状态。读回、继续记录、独立复核和关单按清单核对整个目录、意图原字节和应有的提交标记。移走目录、清单或原有标记均阻断。未提交的回退不会凭空增加提交标记。恢复后重新取得 review_id，不沿用恢复前的验收意见。清单和事务档案都不能作为验收证据。旧试验接续若没有清单，须由保管方核对独立留存原件，禁止从残存目录生成空清单。

写入已提交后，清理期间另保留 Dashboard/.manual-transaction.committed，直到事务目录已移除。发现该文件或事务目录时按同一授权恢复流程处理。受信回执、来源、当前文件后像或见证有冲突即停止，禁止手动删去标记继续。恢复成功后按返回的 archive 和 archive_pending 核对存档位置。程序无法替代仓外保管方证明整棵工作树未被回滚。

### 旧记录缺少工具身份时

新开工及新接续同时固定 policy（项目实际安装、策略与代次）和 verifier（调用方工具实现）。缺少任一项，或当前值不一致时，不能仅凭版本号与三文件摘要认作当前任务。已完成项须核受信历史和当前意见。历史安装指纹不同时还需核实升级事务。同源证明可以直接核对旧快照中的工具指纹与当前安装，不需伪造一次升级。在办任务重新核准动作时，缺字段的旧原件还要在 reassessment 中给出 previous_tool，与真实升级前或同源指纹匹配。原开工和原凭据保持不变。

新证据事件记录 executable，新的完成凭据另存 evidence_executable，覆盖事件及附属证据。旧格式原件继续按旧字节核对，执行位以独立历史快照为准。获得补丁不代表旧任务已获得这些新字段。

### 在办失败及隔离核验

全量和持续集成逐次重放在办任务。failed、blocked 或仍有未解样本均列入 global_blockers，不能通过提交或追加空提交消除。无失败、未发生变化的普通在办项不因此阻断。准确的空区间可以单列区间结果。对有变更的区间和其他任务的局部放行，除原 isolation 字段外还需 other_head 指向未解事件链头，以及 failed_candidates 按各失败事件 candidate 摘要绑定当时的完整路径及标识字典。候选、依赖或独立性不能证明无关时仍拒绝。补证按原入口、原输入和新的独立证据复验。
