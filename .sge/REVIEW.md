# 一次可复查的独立验收

日常任务里，独立 Agent 核对原始要求、实际改动和测试，留下具体意见。主 Agent 负责处理意见，再对照原验收条件判断能否关单。复核不能授权发布。签署操作由谁执行，取决于项目在 [project.json](project.json) 选择的方式。

| `review_mode` | 发起任务后谁做什么 | 未满足条件时 |
| --- | --- | --- |
| [`service`](#服务模式) | 实施方登记，复核方提交独立意见。各自的受控 OpenSSH 代理自动签署，用户无需逐次操作密钥。 | 实施服务不可用时不开始登记。缺复核、复核要求补充或服务中断时不关单。 |
| [`manual`](#手工模式) 或省略 | 沿用已有 OpenSSH 手工流程。适合尚未接入两个独立服务的项目。 | 可以登记和记录进展。缺少相应签署时不能通过前审或正式关单。 |

两种方式都保留独立复核、身份校验和证据核对。升级不会替用户开启服务。项目自己的复核人、交接方式、业务反例和证据标准可以放在受管段外或自有技能中。具体账号、会话绑定和服务权限由宿主管理。

## 先建立可信来源

每个项目由负责人在仓库外分别维护实施者与复核者的两个 OpenSSH allowed_signers 文件。格式为复核身份、空格、该复核者已有公钥，例如 `reviewer@example.org ssh-ed25519 AAAA…`。设置环境变量 `SGE_BUILDERS` 和 `SGE_REVIEWERS` 分别指向实施者名单和复核者名单。CI 用同名的仓库变量保存对应公开文件内容。授权者须核实身份、避免别名或共享密钥，并限制签名者与实施者的权限。不要将私钥交给实施会话。GitHub 需保护默认分支和工作流，要求受信的检查通过后才合并。能修改 CI 规则的人也能改变检查，组织可强制独立工作流。

复核主体可以是未参与实施的另一个 Agent、会话或人。让有独立权限的复核环境核对原始目标、主线、基线、实际差异、正反例、失败记录、执行结果和授权范围，只有认可结论才给出同意。签名只能验证已配置的身份对具体字节签署过，不能自动证明思考质量或两个人之间的独立性。

## 服务模式

### 管理员首次接入

1. 在项目的 `.sge/project.json` 保留其余字段，增加 `"review_mode": "service"`。新项目可在确认初始基线时选定。已有项目把切换单列为高风险规则变更，用原受信版本和原方式完成前审、验收和提交。新模式只用于接纳后的新任务。不要批改历史记录。保留原工具、锁和公钥名单，用于在途任务和旧范围的验证。
2. 为实施、复核分别提供独立的系统账号或容器。各自保管一个专用的 OpenSSH `ssh-agent`，只加载本角色的一把 Ed25519 密钥。不要使用个人登录密钥、共享代理或跨角色转发。服务由宿主启动和续期，签署环境只运行受信工具。候选代码、测试和另一角色均不得访问代理、服务配置或可写的信任名单。使用各自受控的干净 Git 副本和数据交接，勿接收对方的 Git 配置、钩子或过滤程序。仅开两个聊天窗口不能保证权限隔离。
3. 两个环境都部署只读的受信基线 `$TRUSTED` 和待验工作区 `$APP`，两个目录互不嵌套。受信基线含项目已批准的工具、技能、锁、策略和项目配置。开工时两份 `.sge/project.json` 原始字节需一致。服务模式使用隔离的 Python 3.10+ 和项目锁定技能，不能混用全局技能覆盖。
4. 每个环境设置 `SGE_BUILDERS` 和 `SGE_REVIEWERS`，指向管理员控制的两个仓外公钥名单，禁止组或其他人写入。每行一个确切身份和公钥，如 `developer namespaces="bm-sge" ssh-ed25519 AAAA…`，也兼容省略命名空间限制的普通行。两个名单不能共用签署密钥。轮换时保留验证历史所需的旧公钥，按项目权限处置失效身份。
5. 每个服务在仓外各有一份仅本角色可读写的 JSON 文件。以复核方为例，`project` 是本环境实际工作区，`agent_socket` 是该角色代理监听的本地套接字。实施方单独设置 `role` 为 `builder`、`principal` 为实际实施身份，使用自己的路径。所有路径均用不含链接的绝对路径。配置权限设为 `0600`，套接字放在该角色拥有的 `0700` 目录。下例是占位路径，勿写入项目。

```json
{
  "role": "reviewer",
  "principal": "reviewer@example.org",
  "project": "/work/review/app",
  "agent_socket": "/run/review/agent.sock"
}
```

宿主把本方的配置路径作为 `SGE_SIGNING_CONFIG` 传给受信进程。只允许复核方调用本方的反馈入口，不能根据仓内文件或主 Agent 的消息自动同意。以下函数供各方受信启动器使用，管理员预先设置本方变量。服务使用 macOS 或 Linux 的 Unix 套接字、`ssh-add` 和支持 `-Y sign` 的 OpenSSH。代理不可用时由管理员恢复服务，日常用户无需接触私钥。

```sh
harness_task() {
  python3 -I -B "$TRUSTED/.sge/sge.py" --project "$APP" "$@"
}
harness_task doctor --offline
```

分别确认 `signing.mode` 为 `service`、`role` 符合本方身份、`identity_loaded` 为真。自检只查当前角色的代理和名单，无需签名。无服务配置的安装环境仍可自检，`identity_loaded` 为假。CI 只需两份公钥名单和已接纳的基线，执行 `check --ci --base`，禁止向 CI 注入签署代理。

### 日常由两个 Agent 协作

下面用一次普通修复说明宿主的调用顺序。示例中的编号、执行结果和摘要须替换为任务实况。任务发起人只需说明需求。

1. 主 Agent 调用 `harness_task start --work repair --builder developer --goal '导出漏行' --accept '两行顺序完整，空输入输出为空'`。实施服务签署原始约定。主 Agent 完成实施，在任务目录留存复现、证据和知识影响，再提交复核请求。

```sh
harness_task prepare --id S-001 --reviewer reviewer@example.org --kb unchanged \
  --evidence results.txt --entry 'python3 -m unittest test_export' \
  --input '两行、空列表' --expected '原顺序两行、零行' --observed '两项通过，结果见 results.txt'
```

2. 交接基线、当前改动、整个任务目录和单独保存的 `sha256`。复核方确认收到的 `final.request.json` 与首次摘要一致，回到真实差异和原始证据独立检查。用可信交接的摘要作为 `$SHA`，不能根据后来收到的文件重填。复核方只提交本人意见，例如发现漏测空输入时执行下行。

```sh
harness_task feedback --id S-001 --phase final --expected-sha256 "$SHA" \
  --decision changes_requested --reason '日志只覆盖两行，补空输入回归后再审'
```

3. `changes_requested` 表示要求修改，`insufficient` 表示证据不足。两种意见均由复核服务签署并存入 `feedback/`，不产生通过凭证。交回原件和签名，主 Agent 保留失败、处理意见、再运行 `prepare`，每次都向独立方交接新摘要和最新证据。复核方认可后，对新原件提交 `--decision accept --reason '复跑两行和空输入，输出顺序及行数均符合约定'`。服务复验内容和身份，生成 `final.json` 和 `final.json.sig`。复核方把结果原样交回，任务仍为进行中。
4. 主 Agent 阅读实际意见，核对原要求、证据和剩余风险。满足条件才调用 `harness_task finish --id S-001` 和 `harness_task check`，已提交的范围加 `--base`。原件或证据变动后不得继续沿用旧同意。已经签署的结果需重审时，先将该阶段的申请、原件和签名原样放到任务内唯一的历史目录，再准备新申请。反馈缺失、身份冲突、代理不可用或验签失败时用 `note` 保留原因，不切回手工模式关单。

**高风险或外部任务**在实施前另做一次同样的交接。先固定预期和反例，涉及外部动作时准备下文的 `authorization.json`。主 Agent 执行 `harness_task prepare --id S-001 --phase pre --reviewer reviewer@example.org`。独立方针对 `pre.request.json` 用 `feedback --phase pre` 给出意见，认可后交回 `pre.json` 与签名，主 Agent 核实并执行 `harness_task admit --id S-001` 才能开始。终审仍需单独复核。复核意见和验签均不代表执行外部动作的权限。

## 手工模式

### 绑定实施者身份

start 时使用实施者名单中的身份。项目所有者也可以为独立运行的实施服务和复核服务分别配置受限签名器。实施者核对 start.json 后对原件签名。密钥路径仅由各自受控环境提供。实施者无法确认时保持待验收。

```sh
ssh-keygen -Y sign -n bm-sge -f "$BUILDER_KEY" Dashboard/Artifacts/Goal-S-001/start.json
```

两份签名都要来自项目外的受信名单。复核者和实施者不能同名，也不能换名复用同一签名密钥。签名不是新的业务审批，项目可由宿主在每个身份核对过对应内容后自动生成。一个人掌握多把钥匙时，仍须由项目负责人保障职责分离。

### 高风险与外部动作

先写明正确预期的独立出处、状态和权限边界、关键反例，可直接放进 start 的 --accept。外部动作另记实际决策来源、授权对象、动作、预算和有效期，执行者须在动作前复核。没有授权或前审时不得执行相应操作。

以 S-001 为例，用实际复核身份和理由替换示例。以下命令均在产品根目录执行。独立复核者在自己的受控环境中回读任务及待签文件，使用自己的密钥完成第二行。签名文件和原件一起带回产品工作区。

```sh
python3 .sge/sge.py prepare --id S-001 --phase pre --reviewer reviewer@example.org --reason '已核实原目标、独立答案、前置边界和可实施性'
ssh-keygen -Y sign -n bm-sge -f "$REVIEW_KEY" Dashboard/Artifacts/Goal-S-001/pre.json
python3 .sge/sge.py admit --id S-001
```

### 实施后的实际候选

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

## 两种方式共用的证据和授权要求

签署记录绑定原约定、Git 起点、变更路径及内容、任务证据和知识判断。另一项目不应沿用相同的权限根。CI 用基线端检查器及锁读取候选，不执行候选安装或测试代码。初次导入需项目所有者独立核对模板并建立可信基线。CI 不验证认证服务、生产部署或产品运行结果。

外部动作的前审还需在任务目录保留 authorization.json。用六个非空字符串 owner、action、target、scope、validity、source 记载原授权人、具体动作、实际目标、适用范围、有效条件和可核对的原授权来源。不要把密钥放进文件。前审签名绑定此文件摘要。临时修改会使核验失败。程序不解析自然语言授权，也不能替执行者核查撤销、到期或剩余预算。请从权威来源确认，不要用项目内的文字自行授予权限。

## 对照产品与知识变化

实施和修复至少要改动 [项目配置](project.json) 中的 `product_paths`。在建立可信基线前按产品调整，模式相对仓库根，支持通配符，星号也能匹配斜线。例如文档产品可以单列 `manual/*.md`。治理区、常见测试路径和报告目录不计入。项目实际用途由独立复核者检查，文件名不能证明完成了修复。研究和比较实验按实际执行证据审查。

触及 `knowledge_required_paths` 时，在本次新增或修订的 `kb/data/` JSON 知识源中记录受影响的仓库相对路径和具体变化。例如 `{"sources":["openapi.yaml"],"impact":"导出接口切换到第二版，旧调用仍支持一个发布周期。"}`。所有命中的路径都须覆盖。单独的知识或策略任务也需相同来源和影响说明，或改动并重建模板自带的策略正文。复核者要回到实际差异核对内容，禁止使用占位说明。详见[知识核验](KNOWLEDGE.md)。
