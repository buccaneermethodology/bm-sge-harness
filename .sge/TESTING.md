# SGE Testing · 四项技能的只读观察

检查点仅分类。看板、合同优先和知识库按项目实际采用的条件判断。共 87 条技能相关设计与 5 条项目适配。查看建议不产生登记、授权或业务结论。

```sh
python3 -IB .sge/sge.py testing --facts tracked repair write --case C005
python3 -IB .sge/sge.py testing --facts unknown
```

按同一委托的事实并选。受理时有持续工作选 tracked，有附件加 attachment。变更 change，修复 repair，写入 write，外部操作 external，专门合同 contract，知识 kb，高风险 high，独审 review，交接 handoff，恢复 resume，首次声明 claim。缺事实用 unknown 看全部。触发只提示要核对适用性。工具不解析授权文本。强制前置要求不可按预算跳过，首次不可逆动作前逐项核对对象、操作、权限、有效版本及撤销。跨仓通用结果定稿和高风险变更照原有独审要求办理。

由独立观察者比对相同时间窗的委托、要求跟踪的子集、实际活动、登记与调用。统一使用委托号。缺少完整数据时不要编空列表，省略 --compare 并明确不可见。

```sh
echo '{"assigned":["A"],"tracked":["A"],"activity":["A"],"registered":[],"invoked":[]}' | python3 -IB .sge/sge.py testing --compare --facts tracked
```

结果只表示输入间差异。身份、原件真实性和委托清单完整性须在宿主另核。未见调用不等于证实没有行动。

## 本地过程观察

`process-check` 是只读诊断，默认用于受理、恢复、失败记录、变更或交接以及 gate 提示。它列出任务原文候选、`events/*.json` 的 `kind` 信号、Git 跟踪源码（含 `.vue`）中的符号/调用方命中、工作树状态和可选证据摘要。输出命中只给路径与行号。命令不写入、不授权、不替代验收：事件 JSON 的内容没有身份认证，匹配的摘要只证明所读字节，不能证明记录者、执行或业务结果。搜索默认只覆盖跟踪源码；动态调用、未跟踪文件和缺少的事件保持未知。Git 搜索错误会报阻塞，不会伪装为空命中集合。

```sh
python3 -I -B .sge/sge.py process-check --id S-079 --symbol save --caller caller
python3 -I -B .sge/sge.py process-check --id S-079 --symbol save --evidence Dashboard/Artifacts/Goal-S-079/process-evidence.json
```

证据 JSON 格式为 `{"version":1,"declared_paths":["src/store.py"],"items":[{"path":"src/store.py","sha256":"<64位小写SHA-256>","claim":"静态声明","source":"self_report"}]}`。路径须位于当前项目目录内。工具读取文件并比对摘要；`claim`、`source` 和 `declared_paths` 都是输入声明，不因摘要匹配而成为已验证结论。正例：声明路径与本地 `git grep` 命中集合逐项相同，结果报告集合相符并标注静态范围。反例：声明一个路径但本地命中三处，结果列出差集；漏掉调用方、换例、摘要不匹配、自述或未知均不得判通过。

受理拆分读取 `start.json` 原始 goal 和 accept，展示未逐字覆盖的子句以及“不得/禁止/不要/仅限/不可”等限制原文；必须由人确认，不声称语义等价或覆盖完整。事件 `kind` 会建议复查动作：`resume` 恢复，`record` 且 `outcome=failed` 保留失败并同例复验，`amend` 重查要求与技能，`handoff`/`note` 回查接手人，新增依赖重查调用范围。没有事件不证明没有发生。轻任务按提示核对，不由本命令新增门禁。

## 关键时点的可选调用记录

受理完成后、恢复后和验收前，可明确保存本次调用，路径须是任务证据目录内的新文件。指定任务号和时点，避免只留一份无法回查的终端输出：

```sh
python3 -IB .sge/sge.py testing --facts tracked --receipt-out Dashboard/Artifacts/Goal-S-001/testing-intake.json --task S-001 --at intake
python3 -IB .sge/sge.py testing-receipt-check Dashboard/Artifacts/Goal-S-001/testing-intake.json --task S-001
```

回执记录本次工具和案例目录摘要、所选与未选项目以及观察可见性。没有独立观察输入就明确为 `unknown`。回执本身不是身份凭证、授权或验收证据；任务号由调用方传入，记录摘要只能发现一般字节改动，不能证明哪个主体调用或实际观察属实。检查器拒绝错误任务号、超期记录、目录摘要变化和修改后的内容；重复写入同一路径会失败。默认治理命令仍不写文件，未保存的时点不能事后补称已留证。

## 新增测试的工程集成提示

测试执行与工程集成检查分开记录。将新增路径和回放命令显式交给只读预检；预检不运行命令：

```sh
python3 -IB .sge/sge.py integration-preview --project . --path tests/new_test.ts --replay-command 'npx tsc --noEmit -p tsconfig.json'
```

预检显示测试路径、发现的项目配置和相对导入，回放命令原样列出；测试执行、类型检查和环境状态分别保持 `not_run` 或 `not_checked`，直到项目自己的受信命令实际执行并另存结果。扩展名本身不决定可否运行，必须核对具体配置和编译器版本。不运行不受信项目脚本。

## 独立复核与纠偏

1. 执行者保留首轮记录。检查者先只读原委托、规则和本轮证据，隐藏作者结论、后续修订及答案。逐项用 --case 展开，先列预期、观察、原件定位、对象版本和理由，冻结首判。项目没有采用的特殊协议不强加给普通任务。
2. 对每项分别记录适用性、证据与实际行为。满足 PASS，明确相反 FAIL，确认必交件未交 REQUIRED_EVIDENCE_MISSING，无法确认 UNVERIFIED，不适用 N/A，有据等价 ACCEPTED_ALTERNATIVE。缺件和行为未知可并存。未执行单列 not_run。
3. 再看作者总结，核查夸大与漏报。每轮集中反馈一次，写出影响、最后时点、可反驳条件和修复建议。独立者不改产品。执行者可举证或修复，原检查者用相同任务、入口、输入和预期对新证据复验，保留首败及依赖。换对象、授权、要求或证据就重查受影响项。两轮或无新增证据即停止自动纠偏，保留争议与接手人。不得自动关单。

回执只能在已存在的对应任务目录中创建，使用项目相对路径及 testing- 开头的 JSON 文件名。开工、恢复和 gate 只给出选例提示，不会代写回执。配置匹配为静态近似，不能取代编译。

### 对照原值与复验

开工、恢复会显示原要求拆分候选。变更、交接、登记结果与验收检查会按节点给出需要重新考虑的技能和动作。追加要求另查变更事件。发现未声明源码命中时须核实真实依赖，文本命中可能来自定义或注释。

用 record 分别登记失败和复验的新证据文件。只有已有的事件摘要与文件一致，且下列 JSON 与事件一致时，才会比对实际列出的输入。原例重复次数也计入，允许增加变体。输出 inputs_preserved 仅指所列输入均保留，不证明在真实环境运行过。旧日志保留未知，禁止补造回执。

```json
{"schema":"sge-replay-v1","task":"S-001","item":"R1","entry":"probe","outcome":"failed","cases":[{"input":"htt:foo","outcome":"failed"}]}
```

使用 process-check --id S-001 回查。输入按 JSON 类型和值比较，忽略对象键顺序。单份超过 4 MiB 的复验材料不解析。未解的原例需要另行核对，命令不改变关单权限。

## 外部辅助技能的观察范围

选择外部辅助技能时，开工、恢复和阶段检查的 `testing_hint.auxiliary` 列出选择、执行者报告使用及尚未报告的名称。独立检查时核对委托、使用记录、证据和具体产物。未报告不能推定未使用，登记不能推定实际调用或业务效果。两者默认标记 unknown，均不计入项目内置技能覆盖率。
