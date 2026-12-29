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

## 独立复核与纠偏

1. 执行者保留首轮记录。检查者先只读原委托、规则和本轮证据，隐藏作者结论、后续修订及答案。逐项用 --case 展开，先列预期、观察、原件定位、对象版本和理由，冻结首判。项目没有采用的特殊协议不强加给普通任务。
2. 对每项分别记录适用性、证据与实际行为。满足 PASS，明确相反 FAIL，确认必交件未交 REQUIRED_EVIDENCE_MISSING，无法确认 UNVERIFIED，不适用 N/A，有据等价 ACCEPTED_ALTERNATIVE。缺件和行为未知可并存。未执行单列 not_run。
3. 再看作者总结，核查夸大与漏报。每轮集中反馈一次，写出影响、最后时点、可反驳条件和修复建议。独立者不改产品。执行者可举证或修复，原检查者用相同任务、入口、输入和预期对新证据复验，保留首败及依赖。换对象、授权、要求或证据就重查受影响项。两轮或无新增证据即停止自动纠偏，保留争议与接手人。不得自动关单。
