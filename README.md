# Math Modeling Agent

[![Linux 和 Windows 测试](https://github.com/Lupynow/math-modeling-agent/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Lupynow/math-modeling-agent/actions/workflows/ci.yml) · [下载发行包](https://github.com/Lupynow/math-modeling-agent/releases) · [MIT](LICENSE)

输入一份月度用水量和一张管网表，预测下月需求，求最低供水费用。如果求解失败，Agent 会检查最大流，区分容量不足和求解器故障，并把每一步的证据写进可复核的报告。

[运行样例](docs/showcase/README.md) · [使用手册](docs/usage.md) · [架构与取舍](docs/architecture.md) · [真实模型对照](evals/model-results/REPORT.md) · [安全边界](SECURITY.md) · [版本与验收](docs/release.md)

| 入口 | 适合的工作 | 运行方式 |
| --- | --- | --- |
| **mm-agent** | 月度预测、监督分类、管网优化、TOPSIS 综合评价及组合任务 | Python 3.11+，可离线运行，可选接入模型 |
| [Solver](skills/math-modeling-solver/SKILL.md) | 赛题拆解、文献、模型选择和算法模板 | [单独安装 Skill](#安装)，无需 Agent |
| [Paper](skills/math-modeling-paper/SKILL.md) | 把建模证据和已有材料组织成论文草稿 | 单独安装或与 Solver 配合 |

## 运行 Agent

克隆仓库后进入项目目录。建议先创建并激活虚拟环境。首次安装需下载科学计算依赖，随后这些命令可离线使用。

```sh
git clone https://github.com/Lupynow/math-modeling-agent.git
cd math-modeling-agent
python -m pip install .
mm-agent demo water
mm-agent demo shortage
mm-agent demo chain
```

| 场景 | 可以当场核对的结论 |
| --- | --- |
| water | 需求为 18，最低费用为 96。逐条检查容量、流量守恒和费用，检查残量网络中的负费用环。 |
| shortage | 需求为 31。第 4、5、7 条管道构成最小割，12 + 10 + 8 = 30，缺口为 1。 |
| chain | 在 120 个月的合成序列上用末 12 个月选模型，再用全量历史预测。预测需求约 20.3313，对应最低费用约 109.9876。 |

[查看组合任务的完整报告](docs/showcase/d8ac7eaf228e4bbfbf0ee3410ffeb34e/report.md) · [查看论文交接草稿](docs/showcase/d8ac7eaf228e4bbfbf0ee3410ffeb34e/paper.md)

![末十二个月的真实值与 ARIMA、SARIMA 预测曲线](docs/showcase/d8ac7eaf228e4bbfbf0ee3410ffeb34e/artifacts/forecast.svg)

每次运行会打印编号和报告路径。将以下命令中的 `RUN_ID` 换成编号即可查看过程、复核证据或调整价格。

```sh
mm-agent inspect RUN_ID
mm-agent verify RUN_ID
mm-agent reprice RUN_ID --costs 1,3,1,2,2,1,4
```

`reprice` 适用于组合任务，复用已核验预测并新建运行。还可以用 `mm-agent demo chain --pause-after forecast` 保存检查点，再用 `mm-agent resume RUN_ID` 继续。分类和评价示例分别是 `mm-agent demo classify` 与 `mm-agent demo rank`。

## 一条请求如何变成证据

```mermaid
flowchart LR
    A[任务说明与本地 CSV] --> B[输入与单位校验]
    B --> C[本地规则或模型规划]
    C --> D[依赖和权限检查]
    D --> E[数值工具]
    E --> F{独立核验}
    F -->|通过| R[报告、图表与证据]
    F -->|失败| G[诊断与受限重规划]
    G --> D
    D -->|固定启用费| H[草稿与人工确认]
    H -->|本版确认| I[隔离容器]
    I --> F
    H -->|拒绝或不可用| J[保留未执行草稿]
```

默认离线模式按表头和约束编排。使用 `python -m pip install ".[model]"` 并[配置模型](docs/usage.md#接入模型)后，`--model` 会把任务说明、允许的工具和手册片段发送到指定服务。CSV 数据行保留在本地。工具只能读取已绑定的输入。临时代码目前只针对管道固定启用费，须逐版确认并在专用 Docker 容器内执行。

## 评测结果

同一批 **24 道合成题**，每种策略运行 3 轮。下面统计每组符合预期的尝试，包括可解任务、故障恢复、正确停止和模拟审批。各项分母见链接中的明细。

| 规划方式 | 固定计划 | 规则恢复 | 动态恢复 |
| --- | ---: | ---: | ---: |
| [本地规则](evals/results/REPORT.md) | 63/72 | 72/72 | 72/72 |
| [本机 Qwen2.5 0.5B](evals/model-results/REPORT.md) | 63/72 | 72/72 | 69/72 |

本次小模型的动态恢复比规则组少通过 3 次。首选求解器停用时，小模型选择停止，本地核验能证明容量充足，仍缺少费用方案。规则组切换到最短增广路算法后完成了求解。已知故障建议优先使用 `--mode rules`。离线 dynamic 共用本地规则，审批测试模拟了容器边界。

[评分口径](evals/PROTOCOL.md) · [真实模型逐次记录](evals/model-results/attempts.jsonl) · [模型调试与复现](docs/model-runs/README.md) · [失败复盘](docs/architecture.md#失败复盘)

## 安装

如果只需竞赛建模与论文写作指导，可以分别安装本仓库内的 Skills。它们继承自 [math-modeling-skills 的 83d0ac0 版本](https://github.com/Lupynow/math-modeling-skills/tree/83d0ac0b804054b562ab041606626c34ece45cac)，保留原路径和 MIT 许可。

~~~sh
npx skills add Lupynow/math-modeling-agent --skill math-modeling-solver
npx skills add Lupynow/math-modeling-agent --skill math-modeling-paper
~~~

也可把对应目录复制到宿主应用的 skills 目录。Solver 包含 8 本算法手册、12 个完整案例、22 个 Python 和 7 个 MATLAB 模板。Paper 可使用用户已有材料，也可接收 Agent 输出的论文草稿。写作标记不会授权代码执行。

## 参与开发

[贡献指南](CONTRIBUTING.md) · [安全报告](SECURITY.md) · [原 Skills 项目](https://github.com/Lupynow/math-modeling-skills) · [MIT 许可证](LICENSE)
