# BM-SGE-Harness

> 公开试用版。自动选择技能仍在实验中，跨宿主验证尚未完成。可以先开发，受治理任务关闭前需配置独立签署身份。

一套可放到软件项目根目录的人机协作模板。开发者说出要解决的问题，Agent 根据任务风险选择治理能力。用项目里的知识和证据接续工作，让下一位开发者能找到原目标、关键反例和还没解决的事。

[English](README.md) · [协作策略](kb/docs/strategy/Strategy_Human_AI_Development.md) · [看板](Dashboard/README.md) · [交付策略](kb/docs/strategy/Strategy_Capability_Delivery.md)

## 新项目快速入门

1. 用仓库模板或下载解压到独立目录。若通过 Git 克隆，先把产品仓远端指向自己的仓库，切勿推到模板源。请先阅读脚本，并确认可以下载已锁定的公开依赖。
2. 准备 Git 和 Python 3.10 以上版本。运行下方命令。ZIP 在没有上级 Git 仓时会初始化一个空仓库，不会自动提交或推送。
3. 把产品源码、构建与测试配置放在根目录。已有 AGENTS.md、CLAUDE.md、Dashboard 或 kb 的产品请使用[无覆盖接入](.sge/ADOPTION.md)。确认原始产品、目录和许可，建立初始 Git 提交作为可信比较起点。模板许可只适用于模板组件。

```sh
python3 .sge/sge.py setup
python3 .sge/sge.py doctor --offline
```

打开支持项目指令的开发工具。例如问「导出工具总是少最后一行，请修复并补测试」。随后检查[任务登记](Dashboard/Sessions.md)能否追溯实现、失败例、测试与复核。接手时直接说「接着昨天的导出修复继续」。一般咨询不必建任务。

## 项目如何工作

```mermaid
flowchart TD
  Human[用户提出目标] --> Entry[项目指令与宿主适配]
  Entry --> Route[识别任务和风险]
  Route -->|简单咨询| Answer[直接回答]
  Route -->|持续交付| Track[看板定位或登记]
  Track --> Contract[约定行为、反例和权限]
  Contract --> Risk{高风险或外部影响}
  Risk -->|是| Pre[独立前审，核对外部授权]
  Risk -->|否| Build[实施与真实验证]
  Pre --> Build
  Build --> Evidence[完整项目证据与知识影响]
  Evidence --> Review[独立复核实际差异和原目标]
  Review -->|未通过| Build
  Review -->|通过| Finish[更新看板并核对实际变更]
  Finish --> KB[可回查的项目知识与执行记忆]
  KB --> Route
```

- [AGENTS.md](AGENTS.md) 是共同工作入口。[CLAUDE.md](CLAUDE.md) 导入它。[其他宿主](.sge/adapters/README.md)也可使用相同命令行。实际自动加载和写前拦截能力取决于宿主。
- [项目配置](.sge/project.json) 声明高风险及必须更新知识的路径。路径使用通配模式，从项目根匹配。规则不依赖模型名称。事实不完整先补查，无法确认时保留未知。
- [治理核心与专业技能](.sge/INSTALL.md)按项目锁定版本，共用用户缓存。默认仅使用公开可单独执行的能力。已有严格协议仍使用原准入、委派和结束约束，设置 protocol 为 strict 时本工具阻止降级。
- [知识库](kb/README.md)放稳定事实。[看板](Dashboard/README.md)放主线、任务和决策。可复演的完整证据随产品保留，敏感原件按授权隔离。
- 上线、生产改动和外发数据先核实授权。本工具不执行发布。首次独立复核前由负责人配置[信任来源](.sge/REVIEW.md)。没有独立复核时保持进行中并交接。
- [已有项目接入、升级和回滚](.sge/ADOPTION.md)默认只预览。模板创建的项目也可用同版本干净模板先 adopt 建立升级基线，冲突先处理。
- [检查范围和命令](.sge/REFERENCE.md) · [知识变化检查](.sge/KNOWLEDGE.md) · [验证设计](.sge/trials/README.md)

## 本地检查

```sh
python3 .sge/sge.py check
python3 .sge/sge.py check --base main
python3 -B -m unittest discover -s .sge/tests -v
```

从当前 HEAD 检查未提交变化，或明确指定合并前的比较基线。CI 使用基线工具与锁文件，检查候选实际差异。受保护的合并检查须由项目管理员在宿主配置。检查发现不了没有留下可观察痕迹的对话，也不能替人判断业务承诺是否正确。

开发模板自身的回归测试应在干净模板副本中运行。它们会生成临时测试仓和临时签名密钥，不使用项目的私钥。部分真实依赖测试需要显式启用。
