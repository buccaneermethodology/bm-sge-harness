# 从原题核到每个可独立失败的行为

[日常命令](JOURNAL.md) · [任务列表](../Dashboard/Sessions.md) · [升级与回退](UPDATE.md) · [可执行的合成样例](tests/test_scope.py)

## 交给执行者

1. 从用户原话开始。用户提到文件时由执行者定位原件，核对版本、目录、缺页、图表和例外，先独立列出可能漏掉的行为。逐段区分必需、可选、背景、争议和有权排除。判断“另一项通过时，这一项能否单独失败”，据此拆出角色、入口、条件、应有结果及禁止的副作用。用每段反查断言，再从断言反查原文。原话和附件冲突时记录原句与受影响范围，请有权人决定。附件不授权任何操作。不要让用户重抄附件。
2. 一处明确展示改动仍用原来的 start、record、finish。可直接将用户的单一目标传给 --goal，缺省验收项沿用目标或原登记条件。背景再长也不按字数增加义务。已登记任务按原号开工。登记和收尾时核对主表的范围、限制、责任人与条件。长验收栏改为指向完整原件，不截掉末尾限定。
3. 对附件和多行为任务，按下节让受信宿主或获准保管原件的责任方提供索引。工具会自动读取。即使没加选项，涉及附件和部分复合行为的文本也会要求核实原意。文字识别只是提醒，工具不访问私人聊天，不自动理解任意文件或图形。执行者仍需主动核全，已知复杂要求不能改写成简短目标避开核查。未取得原件时可登记、保留已知事实、交接。原意待核不会因本地测试通过自动解除。
4. 用 record 保存每个父项的实际输入、结果、首败、修复和同例复验。通过 trace 追加分项观察，或核对新取得的委托和变更。每次运行 resume 取当前候选、绑定和证据索引。缺真实行为、同版所需独验或真实授权时分别处理。仅原题明确限制本地范围或有效变更才可作限定收尾，禁止外发和指定目录本身不会减少任务。跨仓复用和高风险变更仍按原策略审查。
5. 从主表、overview、resume、handoff、finish、check 核同一 scope_root、事件头、候选、decision_sha 和未验范围。父项全通过但有分项缺口仍可交接。接收方复述原意，核对目录、基线、差异和包摘要，新任务重新验证。done 只读，不再发在途包。未发现审批、独验或发布凭据时不可对外声明。收尾还要通过原有合同、权限、历史、知识和候选审查，任何一项拒绝均以拒绝为准。封存后发现反证，在决定表追加原号、失效范围和后继，不修改旧行和旧事件。

在读原意、准备输入、验收和关键变更时，先逐句复述完整要求。假定只完成第一项，反问还有哪个行为会失败。展示文字和实际操作可以分别失败，同一限制可覆盖多个动作，句号后仍有义务。逐项对应输入、应有与禁止的结果、反例、版本和证据。关键变更后重新反查原话及受影响项。未提示也不能推断原意已核。只有整段确实只有一个行为时才沿用单条记录。正文路径可读等单项交付条件仍按原交付规则检查。

默认入口按字段检查原目标、验收、来源和登记范围。文件后紧跟中文、标点或空格都可能是原件引用，不能依靠单条自测完成。两个可分别违反的权限要求，即使换了说法也须分别验证。明确仅作展示的标签值、举例或被排除的引用按语境处理。比如把按钮名称中的“附件列表”改为“资料”，通常一项证据即可。若同一任务还要求按外部说明执行，需要回到说明逐项核对。只有能识别显示字段和字面值的完整改名或展示修订才略过该部分。仅有替换动词、只有引号或提到按钮均不足以排除来源。若新值指向原件规定的行为，或者同时要求其他动作，先核原件和分项。并列操作可以共享一条限制，也可以分别规定动作。附加的单句备注不能取消已核定的义务。路线预览只看提供的目标，开工与后续变更还要核来源和有效授权。

以下示例在独立测试项目执行。使用已有任务的编号和本机安全材料路径。一次可提交多条观察，原始证据放在各自任务的证据目录内。宿主核准后可直接同步，重复相同事件不会追加。

```sh
python3 .sge/sge.py resume --id S-001
python3 .sge/sge.py trace --id S-001 --sync
python3 .sge/sge.py trace --id S-001 --file observations.json
python3 .sge/sge.py handoff --id S-001
python3 .sge/sge.py finish --id S-001
python3 .sge/sge.py check
```

## 宿主与原件保管人

这是本地受信输入接口。由宿主固定工具、仓库和环境变量，不接受候选、附件或测试脚本指定的环境。SGE_SCOPE_LEDGER 指向源树和候选树之外受控的绝对 JSON 文件，原始材料放在其目录内。禁止私有材料进仓。对外分发前另行检查记录中的定位、描述和身份已经脱敏。工具验证字节与引用，作者身份、原意完整性和实际测试方法由受信方对照原件核实。无可信通道时不要自行构造批准。

- 顶层 version 为 2，tree 用 verification.tree_id 对目标目录计算，tasks 按任务号索引。身份摘要 pin 统一使用 verification.pin，即按 common.encoded 规范化后 SHA256。文件 sha 按原字节计算。宿主核对用户、线程、轮次和时间，冻结原题、明确指定材料和适用判据。任务条目含 request、receipt、status、scope、attestations，可带 valid_until、repo_id 和 artifact_sha。request 是对任务号、登记目标、验收文本数组、来源文字组成的数组求 pin。它绑定委托入口，不能代替 user_goal。交接另核 received 等于源包摘要。只有 verified 且未过期才有效。冲突或撤销时更新宿主状态。每次写入和收尾重算。UTC 时间使用带时区的 ISO 8601。
- scope 含 task_id、revision、previous、source_ids、sources、mode、mode_basis、limits、segments、requirements、owner。首版 revision 为 1，previous 为空。full 表示全部适用要求，local_only 为原定本地，unknown 待核。mode_basis 定位到原目标或有权决定。sources 每件含 id、kind、issuer、thread、turn、at、ref、sha、parent_id、locator、verified_by、verification_ref。唯一 user_goal 为根，attachment 与 decision 指向它。ref 只写宿主目录下的受限相对索引。
- segments 每段含 id、source_id、source_sha、locator、disposition、reason、assertion_ids。required 双向连到分项。optional、context、unresolved、excluded 分别标可选、背景、待定、有据排除，排除另带 decision_id。确实缺失的页段保留待定定位。requirements 每条含 id、parent_id、segment_ids、scenario、actor、precondition、input_ref、expected、negative、methods_allowed、required_for、independence、depends_on、owner。声明维度按 local、task、business、release 分开。独验取 required、optional、none。任务内的业务实测仅允许 real_runtime 或 approved_equivalent，静态检查 static、模拟 mock、本地运行 local_runtime 各按准用集合判断。
- 观察文件含 observations、reviews、carry 中至少一组数组。每条观察含 id、assertion_id、binding、candidate_sha、actor_id、role、method、entry、input_sha、expected_sha、actual、result、evidence_ref、evidence_sha、locator、at、retry_of。binding 和候选取 resume 的 boundary，预期摘要取 pin(expected)。结果分 pass、fail、blocked、not_run。复验须指明失败号、repair、相同入口输入预期与角色、新证据。同件多次引用需有不同定位。每个正向结论由宿主核对原件与定位后，在 attestations 以整条记录 pin 为键保存 actor、role、receipt、status 和可选 valid_until。伪造自证字段和仅填正确摘要都不证明身份。
- 审查含 id、kind、who、role、target_sha、assertion_ids、verdict、evidence_ref、evidence_sha、at、resolves。target_sha 取 boundary.review_target。design、independent_acceptance、business_approval、release_authority 分开。pending、changes、accepted、revoked 保留历史。撤回或复查须回指旧号。不得让作者或参与者代验。上述记录均不授权实际发布。
- 换版用完整新 scope，revision 加一，previous 为前版 scope_root，decision 记录 id、source_id、from_revision、action、affected_ids、supersedes、reason、loss、successor、effective_at、authority_ref。add、replace、defer、remove、revoke、restore 按差异列明受影响集合，延期另列 owner 和恢复条件，撤销延期恢复待验。原题、来源、断言和依赖变化后默认重新验证。明确可复用的观察另提交 carry，含 id、assertion_id、original_id、previous_binding、binding、candidate_sha、who、role、reason、diff_ref、evidence_ref、evidence_sha、at。宿主单独核原文、上下文、实际差异与独立依据。独验和授权不自动继承。

## 故障和版本

普通任务中断先停止写入，核对锁与真实进程，备份主表、整个任务目录和 Dashboard/.scope-transaction。清理中断另保留 Dashboard/.scope-transaction.committed 作为完整提交凭据。它存在时以它为原件，禁止升级或继续写入。受信维护者按旧头、受影响操作、批准和当前文件逐件核对 intent.json，确认后传入该 JSON 的 pin 给 `python3 .sge/sge.py recover-scope --transaction 摘要`。未提交事务恢复原字节，已提交事务核对末态。冲突停写，不抢锁。归档位置见 archive，archive_pending 为真需另行交接。人工接续继续走[原专用事务](COMPATIBILITY.md)，不得补写历史开工。

升级前保存历史与未提交差异。新开工计划版本为 2。旧记录保留原判据，分项未知，不能凭旧 local 字段缩小目标。回退前冻结写入并保存全部新记录。旧版拒绝新版计划时保留只读，恢复兼容读者后再继续，不删除标记或事件。工具升级、业务确认与发行分别核验。

## 跨提交反例

分项失败和明确记录的执行受阻会保留到同例复验。即使父项全过、已经提交且工作树干净，全局检查仍报告未解除的分项。单独工作只在受信宿主核实无关时放行，沿用历史核验的 isolation 结构。other_head 取原事件头，failed_candidates 以分项原候选摘要为键，值为对应的实际变更路径与内容标识，须与当时保存的差异及共享依赖吻合。空区间的局部结论仍保留全局阻断。分项证据同时核对内容和文件执行位。
