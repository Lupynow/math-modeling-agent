# Agent 使用手册

## 安装

使用 Python 3.11 或 3.12。在含有 `pyproject.toml` 的仓库根目录执行。安装只影响选中的 Python 环境。

```sh
python -m venv .venv
```

在 Windows PowerShell 中执行 `.\.venv\Scripts\Activate.ps1`。macOS 和 Linux 使用 `source .venv/bin/activate`。若系统阻止激活脚本，可以直接使用虚拟环境中的 Python 和 mm-agent 可执行文件。

```sh
python -m pip install .
python -m pip check
mm-agent --help
mm-agent demo water
```

未将命令行入口加入 PATH 时，所有示例中的 `mm-agent` 都可以替换为 `python -m mm_agent`。只使用原 Solver 或 Paper 的用户可以跳过本节，见[原有安装方式](../README.md#安装)。

## 运行自己的数据

支持 UTF-8 CSV。每次最多四张表，每种表最多一张，每张不超过 4 MB。输入名称没有特殊含义，工具按表头识别。表中不得包含空单元格、重复列名、无穷大或非数值的特征。详见[示例和字段说明](../examples/README.md)。

```sh
mm-agent run "计算最低供水费用" --data examples/pipes.csv --demand 18
mm-agent run "预测下月需求，求最低供水费用" --data examples/usage.csv --data examples/pipes.csv
mm-agent run "零件分类" --data examples/parts.csv --target label
mm-agent run "供应商综合评价" --data examples/suppliers.csv --weights 0.35,0.40,0.25 --directions neg,pos,pos
```

任务描述用于规划，参数和表格决定约束。若同时提供月表和管网表，默认把预测数值作为需求。显式设置 `--demand` 后，管网只使用该常数，预测作为独立任务保留。原始输入没有单独的预算、整数流或多源约束字段。遇到工具无法表达的约束时，应先扩展适配器，避免仅靠自然语言改变求解含义。

缺少需求量、标签列、权重或方向时，交互终端会询问。使用 `--no-interactive` 或 `--json` 时，缺项直接报错，避免脚本等待输入。使用 `--interactive` 可以显式启用询问。

## 检查点与调价

```sh
mm-agent demo chain --pause-after forecast
mm-agent inspect RUN_ID
mm-agent resume RUN_ID
mm-agent verify RUN_ID
mm-agent reprice RUN_ID --costs 1,3,1,2,2,1,4
```

用第一条命令返回的 32 位编号替换 `RUN_ID`。暂停点必须是该任务中的工具，且该步通过核验后还有后续步骤。恢复不会重复已完成的预测。调价会新建运行，复用原记录中的预测，七个价格与示例的七条管道按行对应。换了历史数据或拓扑时，请创建新任务。

每次运行的报告在 `~/.mm-agent/runs/RUN_ID/report.md`。设置 `MM_AGENT_HOME` 可以变更父目录。报告中的图引用同目录的 `artifacts/`，转交时需保留相对路径。仅核验公开记录时可用 `mm-agent verify RUN_ID --runs-dir docs/showcase`，完整命令见[运行样例](showcase/README.md)。

| 文件 | 用途 |
| --- | --- |
| `artifacts/input.json` | 规范化任务和原始数据内容 |
| `artifacts/results.json` | 已核验的数值证据，含计划版本、预算、检查项和错误记录 |
| `artifacts/rejected-*.json` | 可序列化的未通过候选结果，仅供排错 |
| `events.jsonl` | 计划、调用、修订、核验、结束状态 |
| `paper.md` | 带有 [PAPER_READY] 标记的方法、结果与局限草稿 |
| `manifest.json` | 运行编号、包版本和文件摘要 |
| `checkpoints.sqlite` | 本机继续执行所用的检查点 |
| `review-N.json`、`approval-*.json` | 完整待审程序和一次性确认记录 |

`verify` 离线检查文件摘要与数值关系，重新生成报告文本并逐字比较。它不重训统计模型，也不重启容器。对未完成任务，核验通过只代表已有证据一致，输出会保留原任务状态。

## 接入模型

先安装 `python -m pip install ".[model]"`。服务需提供 OpenAI 兼容的 `/chat/completions` 和 JSON 输出。基础地址以服务提供的前缀为准，请勿重复附加接口路径。下例假定本机已有模型服务。

```powershell
$env:MM_AGENT_BASE_URL="http://127.0.0.1:8080/v1"
$env:MM_AGENT_MODEL="local-model"
$env:MM_AGENT_RESPONSE_FORMAT="json_schema"
mm-agent demo chain --model
```

Bash 的对应写法如下。

```sh
export MM_AGENT_BASE_URL=http://127.0.0.1:8080/v1
export MM_AGENT_MODEL=local-model
export MM_AGENT_RESPONSE_FORMAT=json_schema
mm-agent demo shortage --model
```

默认格式为 `json_object`。服务支持 JSON Schema 时可显式使用 `json_schema`，执行器仍会独立检查计划。需要凭据的服务从进程环境读取 `MM_AGENT_API_KEY`。请勿把密钥写进任务说明、代码、Shell 历史或 Git。远程端点必须使用 HTTPS。配置变量本身不会触发请求，每个模型任务都需要 `--model`。拒绝执行待审程序不需要重新联系服务。费用由所选服务决定。

工具数据行和本地路径保留在本机。首次请求包含完整任务说明、允许的工具、依赖和有关手册片段。错误恢复只传工具名、故障类别、已核验步骤和可选动作。修订程序时会传回上一版程序。用户在提示词中自行写入的信息也会发送，请先脱敏。

## 比较策略和预算

```sh
mm-agent demo shortage --mode static
mm-agent demo shortage --mode rules
mm-agent demo shortage --mode dynamic
mm-agent run "求供水费用" --data examples/pipes.csv --demand 31 --max-calls 1
```

静态组在初始计划之外只允许通用的瞬时超时重试。规则组可以安排最大流和增广路备用求解。动态组在启用模型后允许按失败反馈重新决策，离线时沿用本地规则。三组共用工具、数据、核验、预算和审批逻辑。

默认上限为 12 次工具调用、3 次计划调整、每个工具 1 次超时重试、180 秒活动时间和 24,000 个模型 tokens。运行参数为 `--max-calls`、`--max-replans`、`--max-seconds` 和 `--max-tokens`。活动时间在调度边界检查，不强行中断正在进行的本地数值拟合。等待用户的时间单独排除。模型未返回用量时，保守估算并标记 `estimated_tokens`，不据此虚构价格。

## 含固定启用费的管网

```sh
mm-agent demo fixed
mm-agent inspect RUN_ID
```

默认示例使用仓库内置的固定程序草稿。只有显式指定模型才会生成新的候选代码。执行器先调用最大流，容量不足时直接给出证明。具备容量但无 Docker 或专用镜像时，任务状态为 `blocked`，只保存已核验部分和草稿。补齐环境后重新创建运行。

[隔离环境说明](../sandbox/README.md)列出镜像构建和测试步骤。若已具备环境，使用 `mm-agent resume RUN_ID` 查看输入、完整程序、相对上一版的差异、镜像、依赖、输出和资源上限。默认选项为拒绝。确认仅匹配当次展示的完整摘要，修改程序、输入或资源后必须重新审阅。即使容器返回成功，Agent 也只认独立复核过的流量与费用。固定费方案只标为可行。

## 状态与退出码

| 退出码 | 含义 |
| --- | --- |
| 0 | `completed` 完成，`infeasible` 已证明无解，或 `feasible` 仅证明可行。使用脚本时请再读 `status`。 |
| 1 | 执行受阻、故障、拒绝或预算用尽。预算停止的任务需在明确修改配置后重新运行。 |
| 2 | 输入、配置、确认码或已有文件核验未通过 |
| 3 | `checkpoint` 可直接继续，或 `approval_required` 等待人工确认 |

`--json` 可用于 demo、run、inspect 和 reprice。模型发送范围的预览写到标准错误，结构化结果写到标准输出。核验成功的 verify 返回 0，即使被核验的记录保存了失败状态。
