# Math Modeling Agent 0.1.0

这是 Agent 的首个独立版本。两个 Skills 继承自 [Lupynow/math-modeling-skills 的 83d0ac0](https://github.com/Lupynow/math-modeling-skills/tree/83d0ac0b804054b562ab041606626c34ece45cac)，保留原目录和授权。Agent 另行维护自己的包版本、提交和发行材料。

## 本版内容

- 用 Python CLI 处理月度预测、监督分类、管网最小费用与最大流、TOPSIS 综合评价。
- 组合任务从预测数值直接推导需求。支持检查点、调价复用、受限工具调用和独立计算核验。
- 本地规则和可选模型规划共用执行器。保留逐次工具记录、报告、SVG 图表与 Paper 写作草稿。
- 容量诊断先于固定费程序。程序需逐次人工审阅，隔离不可用时仅保存草稿。

## 复现清单

| 检查项 | 范围和证据 |
| --- | --- |
| 原始模板 | [四项回归日志](template-baseline.txt)，单装 Solver、单装 Paper 与双装分别验证 |
| 本机环境 | Windows、Python 3.12.16，[实测依赖约束](constraints-win-py312.txt) |
| 自动测试 | Windows 本机 89 项通过，另有 3 项 Docker 测试跳过，`src/mm_agent` 语句覆盖率 91.97%。其中包含公开样例复核及从逐次记录重建两份评测表 |
| 包安装 | 先构建源码包，再由源码包构建 wheel。在仓库外使用全新环境检查五个示例、核验、调价与费用篡改拒绝 |
| 模型 | [本机 Qwen 试验](model-runs/README.md)，含未成功的早期记录 |
| 对照 | [离线](../evals/results/REPORT.md)与[本机推理](../evals/model-results/REPORT.md)各 216 次，同一组 24 道题 |
| CI 和 Docker | [Linux、Windows 与容器测试定义](../.github/workflows/ci.yml)。真实容器集成检查单独运行，详见 [GitHub Actions](https://github.com/Lupynow/math-modeling-agent/actions/workflows/ci.yml) 中对应提交的 container 作业 |
| 未覆盖 | 外部付费服务、人工 Skills 对照耗时、未知题型的泛化表现和多租户部署 |

## 安装与核验

从[发行页](https://github.com/Lupynow/math-modeling-agent/releases/tag/v0.1.0)下载 wheel 和 `SHA256SUMS.txt`。在 Linux 下运行 `sha256sum math_modeling_agent-0.1.0-py3-none-any.whl`，在 PowerShell 下运行 `Get-FileHash math_modeling_agent-0.1.0-py3-none-any.whl -Algorithm SHA256`，核对清单中的对应摘要后，在新虚拟环境中安装。科学计算依赖仍需本地缓存或可用的软件源。

```sh
python -m pip install math_modeling_agent-0.1.0-py3-none-any.whl
python -m pip check
mm-agent demo chain
mm-agent verify RUN_ID
```

从源代码复现依赖时，Windows Python 3.12 可使用 `python -m pip install -c docs/constraints-win-py312.txt ".[dev,model]"`。其他平台请按项目依赖范围安装，不要照搬平台专用包。测试入口见[贡献说明](../CONTRIBUTING.md)。

## 回退

Agent 单独安装在虚拟环境中。退出该环境即可停止使用。也可在对应环境里执行 `python -m pip uninstall math-modeling-agent`。原有 Skills 目录与用户的历史运行记录不会因卸载自动删除。只需原版 Skills 时可以继续使用[原项目](https://github.com/Lupynow/math-modeling-skills)。后续升级请为旧记录保留产生它的版本，避免跨版本强制恢复检查点。
