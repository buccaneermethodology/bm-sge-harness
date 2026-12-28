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

### 收件后的收尾与恢复

启用收件核对时，先按原回执核查整个候选。收尾后依据本号登记与事件重建主表这一行、执行页和完成原件，逐字节核对写入结果，再按写前内容核对原收件快照。写入期间只认本次内存中确定的事务原件。其他行、证据、目录、文件内容、执行权限、暂存和版本仍须一致。重复收尾返回任务已结束，使用 resume 和 check 复查。

恢复返回 archive_pending 为真时，归档仍需移交。收件任务即使已回到进行中也有这一步。保管方先按恢复摘要核实原件、提交标记和冲突，完整移交到仓外保管并复核字节，保留恢复记录。仓内新增的归档或其他文件不会自动获得豁免。重新核对原回执和实际差异，未提交的可在核对通过后原号重试，已提交的只复查完成状态。无法保全、存在外来修改或回执失效时暂停，交维护者查明。

## 正式替换怎样接回原号

用户用业务语言说明哪项要求改成什么，执行者核对原话、适用范围和作决定者的权限。例如把“按月列出数量”改为“按周列出数量”。先用原号 resume 核对 scope_change、原目标和未解决项。若只是在问上月数量，不变更条件。若纠正了上月的原始数据，保留前后版本并复算，统计周期不变。

- 普通任务仍可直接按原话开工。需要正式替换或延期时，内联原意同样须核实原委托和有权决定。即使收到明确决定，也先复用已知原件和受信通道，无需用户重抄或签署。明确暂停的工作立即停止，未办妥正式延期前仍保留原义务。现有命令不能自行读取受信会话身份。
- [原直接命令](JOURNAL.md#在任务完成前变更要求)只比对匹配的请求。缺首版、无决定依据、错动作或已撤回时不改变原项。旧事件仍按旧约定回放。已停用父项不能机械套入首版，请受信维护者先核历史、有效父项和恢复条件，不改旧事件、旧验收或版本标志。
- 未核委托时，由受信宿主或获准保管人先核原委托、附件、任务号和工作目录，提供仓外首版。不把本次替换倒填进首版。执行者执行下列两条命令，核首版及所有父项对应关系。已经同步过的，从当前版继续。
- 有权决定经核实后，由同一受信通道提供下一版完整范围，previous 取上次返回的 scope_root。保留原委托及决定来源，按上节列明更改的分项、依赖、影响和生效时间。执行者再次逐版运行下列命令。不得自行设置环境、制作核验回执或用本地决定文件替代受信来源。

```sh
python3 .sge/sge.py trace --id S-001 --sync
python3 .sge/sge.py resume --id S-001
```

逐版同步后，用 resume 的 current_scope 查看版本、当前分项、对应父项、依赖、未交付项与本版决定。以 boundary.decision_history、results 中的预期和 blockers 核对新要求、原证据失效及漏项。父项保留原登记文字，正式换版作用于其下的分项。核对待验父项、专项和新版分项，按新要求实测并另留新证。不要把“同步成功”解释为相关证据全通过。重复同步相同版本不会新增修订。

接手时先读 current_scope.waiting、pending_items、blockers 和 deferred_items，分别核分项待验、父项和专项待办、阻断及延期未交付。部分延期时，其他分项仍须履约。即使任务已收尾，延期责任人和恢复条件仍见进度及收尾页。parent_reports 和 failure_history 留存当时的报告和失败，可按事件号查原证。旧预期已改须另核决定、损失和关联影响，旧失败不能写成已通过。仅看父项 pending 为空不能判断可以收尾。

交接包只承接可继承的在途义务。若当前工作已满足，仅余正式延期项，handoff 返回 no_pending_requirements 和 handoff_note，不生成交接包。仍按原号用 resume 查延期责任、未交付内容及恢复条件，在办时可用 note 留下接手说明。恢复须有对应的有效决定，逐版同步后重新核验。其他分项尚有阻断时，按既有条件核对交接包。

旧页面按保存时的版式核验，historical_pages 为真时用本次读回核对当前要求。新开工、追加事件或完成件中的 display_version 仅标识阅读格式。接续包和独立复核清单保留原登记语义。同步前请保管方重核最新事件头、当次动作权限、暂停及撤回情况。比对不会预留下一次操作，插入交接记录后需重新确认。单独一条 note 不能使已发回执自动失效。

宿主未接入、回执撤回、原件错版或权限不明时，执行者用 note 留下原条件、待确认的新要求、责任人和恢复所需材料。可以先保留独立草稿，不能把草稿算成生效变更。真实受信通道由项目提供，模板的测试索引只用于隔离演练。


仅在全部当前义务可映射到有效父项、履约和收尾一致时使用上述流程。核对受影响的依赖和共同假设。变更项须重验，未改项须仍符合原绑定。延期需记录接手人、损失与期限或恢复条件，恢复时重新待验。全部延期不能关单。部分延期、父项已通过或有未解失败、委托前已有追加等复杂情况，先核清义务集合和映射，不能直接改父项状态。遇到并发、回执失效或中断，先核旧头和原件，按原事务恢复流程处理。生效、验收和对外许可分别核对。
