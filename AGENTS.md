<!-- BM-SGE:BEGIN -->
# 项目开发约定

跟随用户的语言。接到任务主动判断行为和风险，不等用户点名技能。下面的命令在产品仓根运行。一个简单只读问题直接回答，普通文案调整做机械检查。持续研究、实验、恢复、修复和交付都要跟踪，即使只产生一份报告。

1. **先定位。** 用一次只读查询查[任务登记](Dashboard/Sessions.md)和[知识入口](kb/README.md)，已有任务先跑 `python3 .sge/sge.py resume`，多项时加 `--id S-001`。按实际问题扩读，保留原始目标和已知失败。
2. **新工作先登记。** 首次执行 `python3 .sge/sge.py start --work repair --goal "用户的完整原目标" --accept "真实入口、输入与预期、关键失败、允许范围和可执行检查" --builder "本次实际执行者"`。替换示例。修复用 repair，新增功能 implementation，持续实验 experiment，持续研究 research，知识维护 knowledge，业务规则 policy，发布 release，选装 evaluation 或 pdi，可组合。金额、权限、身份、状态、稳定规则或验收变化加 `--high`，外部写入加 `--external`，已有机器合同加 `--contract 相对目录`。start 在登记前自动调用分类器并回读登记，不用再单独跑 route。仅需预判时用 `python3 .sge/sge.py route --work repair`。事实不明先查证，实质变化重新路由。禁止删除或重写原始登记来避开高风险要求。
3. **执行与复核。** 按返回路径核读命中技能的适用部分，直接复现和验证。修复时复用现有测试或保留可执行的回归测试文件。默认仅复用治理核心的任务分类，专项技能按需使用。尊重项目原有更严格协议。高风险先固定独立正确预期与反例，完成独立前审和 admit 再改。授权内自主推进，外部影响先核对真实授权。任何登记、签名和安装结果都不能授予权限。缺复核不影响普通任务的实施与测试，禁止因此提前停止。
4. **交付。** 在返回的任务目录保存完整可复查证据、失败与修复、知识影响、未解决项和下一步。独立验收者按原目标和实际变更审查，按[复核说明](.sge/REVIEW.md)完成 prepare 和签署。实施者不能自签或生成替代信任。缺独立复核用 `python3 .sge/sge.py note --id S-001 --next "原因、接手人及下一步"`，报告待验收。完成后跑 finish 和 `python3 .sge/sge.py check`，如已提交需传 `--base 开始前的提交`。失败时保留原始结果和证据。

[人机协作](kb/docs/strategy/Strategy_Human_AI_Development.md) · [交付策略](kb/docs/strategy/Strategy_Capability_Delivery.md) · [看板规则](Dashboard/Rules.md)。工具只核对可观察的事实，业务正确性由真实用例与独立复核确认。
<!-- BM-SGE:END -->
