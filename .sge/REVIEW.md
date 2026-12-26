# 旧项目接续与历史签名查验

v0.5.0 起，[日常任务](JOURNAL.md)由执行者按条件和证据直接收尾。常规任务不默认前审。跨仓复用的通用成果定稿前须独立语义审查，改变已生效约定的高风险任务须联合前审，分别核实原意与实施准入，交付后另验。明确冲突只暂停受影响的放行，保留原件和可继续工作。无需签署。旧配置 `review_mode` 的 `manual`、`service` 值保留用于兼容，均不启动旧流程。无需设置签署名单或服务。原有 `prepare`、`admit`、`feedback`、`review-card` 命令已移除。

## 旧任务还在进行

先 `resume` 查原始目标、未完成项和既有差异。继续时只需一次 `continue`。

```sh
python3 .sge/sge.py resume --id S-001
python3 .sge/sge.py continue --id S-001
```

登记仍为原编号。原目录中保留开工、签署、反馈和证据原件，新增 `continuation/` 放接续记录。沿用原目标、Git 起点、可写范围、合同和验收条件，按当前项目规则选择工具。旧版的整段验收文字保留为 R1，拆分的额外检查用 `amend` 补充。建议单独提交工具升级后再接续。工具检测到开工和接续时已提交的版本不同，会单列升级提交，排除这段范围里已经提交且未再变更的工具文件、受管指令与策略。产品差异仍从旧起点核对。只登记真实新增结果。用 `record` 提供接续目录内的证据和反例，再 `finish`。保留旧目录中已有差异，仍须核对其实际归属。工具不把旧同意自动计为本次通过。

## 需要查验历史原件时

仅此入口需要支持 `-Y verify` 的 OpenSSH 和相应的旧公钥。负责人提供原先维护的仓外 allowed_signers 名单。`SGE_BUILDERS` 指向实施者名单，`SGE_REVIEWERS` 指向复核者名单。仅核开工时只需前者。无需私钥和签署服务，不采信候选仓库提供的名单。

```sh
python3 .sge/sge.py verify-history --id S-001 --phase start
python3 .sge/sge.py verify-history --id S-001 --phase pre
python3 .sge/sge.py verify-history --id S-001 --phase feedback
python3 .sge/sge.py verify-history --id S-001 --phase final
```

按实际存在的阶段查验。终审查验会比对旧任务当时绑定的证据和签署身份，并回查适用的旧前审或服务反馈。缺名单、原件或签名，身份不符或证据变化会使此次查验失败。原件已归档时使用当时的完整副本。查验结果只说明对应历史材料，不代表当前代码、授权或业务验收。旧任务的工作进度、日常检查和新任务都不依赖这一步。

## 证据与授权

工作区变更和证据通过内容摘要核对，检查可发现遗漏和意外变化。具备写权限的人仍能同时修改记录和证据，新记录没有独立签名身份保证。GitHub 分支保护、组织已有制度和实际外部权限由负责人另行管理。

外部操作前核对授权对象、允许范围、有效期、撤回情况和预算。可以在 `start` 或 `amend` 用 `--authorization` 描述授权出处和边界，`--target` 写实际对象。也可在任务目录提供 `authorization.json`，用非空字符串 `owner`、`action`、`target`、`scope`、`validity`、`source` 分别说明授权人、动作、目标、范围、有效期和来源。工具核对记录绑定，无法判断来源是否有权。不得在记录中存放凭据。
