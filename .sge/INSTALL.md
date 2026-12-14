# 安装与复用技能

在受信任的模板仓库根目录运行以下命令。安装模块只依赖 Python 3.10 及以上版本的标准库。命令行自检还需要 Git。首次下载需要通过 HTTPS 访问 `codeload.github.com`，无需令牌或账号。

```sh
python3 --version
python3 -B .sge/sge.py setup
python3 -B .sge/sge.py doctor --offline
```

默认使用当前用户的 `~/.cache/bm-sge`。可在安装前设置环境变量 `SGE_HOME`，指向自己独占写权限的绝对目录。多个仓库使用同一个目录即可复用。安装器不会修改全局技能、安装 Python 包或自动启用完整治理协议。模板只按任务使用可独立调用的能力。自检返回 `ready` 说明本地基础检查通过，评审身份、业务验收和外部操作授权仍需单独确认。

## 选择技能

[锁文件](skills.lock.json)记录公开仓库、标签、精确提交、技能子目录及完整目录树的 SHA-256 摘要。

| 技能 | 版本 | 默认用途 |
| --- | --- | --- |
| sge-governed-checkpoints | v1.3.0 | 核心，任务分类 |
| dashboard-governance | v0.5.0 | 核心，看板检查 |
| contract-first-delivery | v2.1.0 | 核心，合同包结构检查 |
| doc-system-kb-builder | v1.1.0 | 核心，知识变更检查 |
| pdi | v0.1.0 | 选装，问题改进指南 |
| llm-artifact-evaluator | v1.1.0 | 选装，结构化产物评估 |

```sh
python3 -B .sge/sge.py setup --extra pdi --extra llm-artifact-evaluator
python3 -B .sge/sge.py doctor --offline --extra pdi --extra llm-artifact-evaluator
```

`--extra` 只对本次命令生效。要让项目后续命令也加载选装技能，在 [project.json](project.json) 的 `optional_skills` 数组中列出相应全名，再运行 `setup`。选装包已缓存时，未选用它的项目仍默认只解析四个核心。

## 离线、异常和回滚

- 联网机器先运行 `setup`，选装项按需加入。离线机器可复制整个 `SGE_HOME/skills` 子树并保留文件内容、目录结构和可执行位，再运行 `setup --offline`。禁止通过软链接或硬链接共享。离线缺包会报告缺少的技能，绝不会回退联网。
- 每次解析都重新核验所选技能，新增文件、删除、改写、可执行位改变、额外空目录、链接和特殊文件都会导致拒绝。发生污染时保留现场，切换到新的空 `SGE_HOME` 重新安装或导入干净缓存。安装器不会自动覆盖污染。不要在缓存里生成日志和字节码。
- 缓存路径是 `SGE_HOME/skills/<commit>-<tree_sha256>/<技能名>`。同一版本复用，其他版本并存。每个技能先在同级临时目录校验，再通过重命名放入缓存。若下载中断，已验证成功的技能可继续复用。
- 回滚时从可信版本恢复项目的 `.sge/skills.lock.json`，再运行 `setup --offline`。本机缺旧包时允许联网后运行 `setup`。旧锁必须在当前安装器的信任清单中，且仍含四个核心。首次发布只信任随附锁。若安装器跨版本不兼容，恢复配套的受信模板版本。不要手工改写缓存或用新锁冒充旧版本。

## 供调用者使用

[安装模块](tools/skills.py) 的 `resolve(root, *, install=False, offline=False, extras=())` 接收模板仓库根路径，返回技能全名到实际目录的字典。只有 `install=True` 且 `offline=False` 才会下载缺包。默认只读，失败抛出 `ValueError`。只有解析成功后才可以使用返回路径。

四个核心的上述独立入口均只需要标准库。选装评估器还会导入包内的同目录模块，运行时使用 `-E -s -B`，保留脚本目录的导入能力并禁写字节码。使用 `-I` 会隐藏该目录。以下示例在仓库根目录运行，仅读取帮助。

```sh
python3 -B - <<'PY'
from pathlib import Path
import subprocess
import sys
sys.path.insert(0, str(Path.cwd() / ".sge" / "tools"))
from skills import resolve, script_path

name = "llm-artifact-evaluator"
paths = resolve(Path.cwd(), offline=True, extras=[name])
entry = script_path(paths, name, "evaluate_artifacts.py")
subprocess.run([sys.executable, "-E", "-s", "-B", str(entry), "--help"], check=True)
PY
```

扩展调用时先用 `script_path(paths, 技能全名, 脚本文件名)` 检查目标。治理包中只有 `stop_gate.py` 和 `workflow_delivery.py` 需要额外检查 `jsonschema==4.26.0`。模板默认不调用它们。若另行接入，须在实际执行的解释器环境中满足依赖并单独确认适用的协议和权限。PDI 仅提供阅读材料。

## 维护者核验

1. 通过 GitHub 的公开提交接口 `/repos/<所属组织>/<仓库>/commits/<标签>` 核实完整提交号。按该提交获取归档，核对根目录与提交标记，只选取锁中的技能目录。安装时不再查浮动标签。压缩体上限 16 MiB，展开后整个源归档上限 64 MiB。
2. 树摘要包含技能目录下所有相对路径，使用正斜杠，按路径排序。目录记为 `[路径,"d"]`，普通文件记为 `[路径,"f",原始字节的SHA256十六进制值]`，可执行文件将 `"f"` 换成 `"x"`。列表用 UTF-8 紧凑 JSON 序列化，保留非 ASCII 字符，再计算 SHA-256。排除技能根目录自身，不排除隐藏文件。
3. 独立核对新锁及依赖变化后，用相同 JSON 编码并递归排序对象键，计算整个锁的 SHA-256，追加到安装模块的 `_TRUSTED_LOCKS`。保留兼容旧锁摘要。未知摘要、重复键和核心缺失一律拒绝。可信边界是经审核的安装器及锁文件，若二者同时被替换，须从受信来源重新获取模板。
4. 运行离线测试和显式联网测试。离线测试用两份模拟锁验证并存和回滚。联网测试用独立临时缓存下载真实六包，检查五个脚本入口并离线重验，结束后清理该临时缓存。

```sh
python3 -B .sge/tests/test_skills.py -v
BM_SGE_TEST_NETWORK=1 python3 -B .sge/tests/test_skills.py -v
```
