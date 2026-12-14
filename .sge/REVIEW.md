# 一次可复查的独立验收

## 先建立可信来源

每个项目由负责人在仓库外分别维护实施者与复核者的两个 OpenSSH allowed_signers 文件。格式为复核身份、空格、该复核者已有公钥，例如 `reviewer@example.org ssh-ed25519 AAAA…`。设置环境变量 `SGE_BUILDERS` 和 `SGE_REVIEWERS` 分别指向实施者名单和复核者名单。CI 用同名的仓库变量保存对应公开文件内容。授权者须核实身份、避免别名或共享密钥，并限制签名者与实施者的权限。不要将私钥交给实施会话。GitHub 需保护默认分支和工作流，要求受信的检查通过后才合并。能修改 CI 规则的人也能改变检查，组织可强制独立工作流。

复核主体可以是未参与实施的另一个 Agent、会话或人。让有独立权限的复核环境核对原始目标、主线、基线、实际差异、正反例、失败记录、执行结果和授权范围，只有认可结论才签署。缺少可信复核时可以做常规开发并报告待验收。签名只能验证已配置的身份对具体字节签署过，不能自动证明思考质量或两个人之间的独立性。

## 绑定实施者身份

start 时使用实施者名单中的身份。项目所有者也可以为独立运行的实施服务和复核服务分别配置受限签名器。实施者核对 start.json 后对原件签名。密钥路径仅由各自受控环境提供。实施者无法确认时保持待验收。

```sh
ssh-keygen -Y sign -n bm-sge -f "$BUILDER_KEY" Dashboard/Artifacts/Goal-S-001/start.json
```

两份签名都要来自项目外的受信名单。复核者和实施者不能同名，也不能换名复用同一签名密钥。签名不是新的业务审批，项目可由宿主在每个身份核对过对应内容后自动生成。一个人掌握多把钥匙时，仍须由项目负责人保障职责分离。

## 高风险与外部动作

先写明正确预期的独立出处、状态和权限边界、关键反例，可直接放进 start 的 --accept。外部动作另记实际决策来源、授权对象、动作、预算和有效期，执行者须在动作前复核。没有授权或前审时不得执行相应操作。

以 S-001 为例，用实际复核身份和理由替换示例。以下命令均在产品根目录执行。独立复核者在自己的受控环境中回读任务及待签文件，使用自己的密钥完成第二行。签名文件和原件一起带回产品工作区。

```sh
python3 .sge/sge.py prepare --id S-001 --phase pre --reviewer reviewer@example.org --reason '已核实原目标、独立答案、前置边界和可实施性'
ssh-keygen -Y sign -n bm-sge -f "$REVIEW_KEY" Dashboard/Artifacts/Goal-S-001/pre.json
python3 .sge/sge.py admit --id S-001
```

## 实施后的实际候选

在任务目录中补全 README.md，放入真实证据，如 results.txt。保留失败与修复及未完成事项。知识真源改变时先运行 render，选择 updated。有依据确认未变时选择 unchanged 并说明理由。未决定时保留 doing。已有机器合同或专门知识增量流程按原规则完成，不能用轻量检查替代。

```sh
python3 .sge/sge.py prepare --id S-001 --reviewer reviewer@example.org --reason '两行及空输入均复测，兼容范围和知识表述未变' --kb unchanged --evidence results.txt \
  --entry 'python3 -m unittest test_export' --input '两行、重复行、空列表' \
  --expected '按原顺序完整导出' --observed '三项实测结果及失败前后对照见 results.txt'
ssh-keygen -Y sign -n bm-sge -f "$REVIEW_KEY" Dashboard/Artifacts/Goal-S-001/final.json
python3 .sge/sge.py finish --id S-001
python3 .sge/sge.py check
```

修改已签候选后请保留旧签署文件及证据。在尚未完成的任务中可把旧 final.json 和 final.json.sig 移入批次内唯一的历史子目录，再对新候选复核。已完成的任务另开后继。复核变更以实际内容为准，不要改旧结论。正式提交后使用 check --base 加上变更前提交号，确保核对已提交的范围。新任务尽量从干净基线开始，任务之间分开提交。

签署记录绑定原约定、Git 起点、变更路径及内容、任务证据和知识判断。另一项目不应沿用相同的权限根。CI 用基线端检查器及锁读取候选，不执行候选安装或测试代码；初次导入需项目所有者独立核对模板并建立可信基线。CI 不验证认证服务、生产部署或产品运行结果。

外部动作的前审还需在任务目录保留 authorization.json。用六个非空字符串 owner、action、target、scope、validity、source 记载原授权人、具体动作、实际目标、适用范围、有效条件和可核对的原授权来源。不要把密钥放进文件。前审签名绑定此文件摘要。临时修改会使核验失败。程序不解析自然语言授权，也不能替执行者核查撤销、到期或剩余预算。请从权威来源确认，不要用项目内的文字自行授予权限。

## 对照产品与知识变化

实施和修复至少要改动 [项目配置](project.json) 中的 `product_paths`。在建立可信基线前按产品调整，模式相对仓库根，支持通配符，星号也能匹配斜线。例如文档产品可以单列 `manual/*.md`。治理区、常见测试路径和报告目录不计入。项目实际用途由独立复核者检查，文件名不能证明完成了修复。研究和比较实验按实际执行证据审查。

触及 `knowledge_required_paths` 时，在本次新增或修订的 `kb/data/` JSON 知识源中记录受影响的仓库相对路径和具体变化。例如 `{"sources":["openapi.yaml"],"impact":"导出接口切换到第二版，旧调用仍支持一个发布周期。"}`。所有命中的路径都须覆盖。单独的知识或策略任务也需相同来源和影响说明，或改动并重建模板自带的策略正文。复核者要回到实际差异核对内容，禁止使用占位说明。详见[知识核验](KNOWLEDGE.md)。
