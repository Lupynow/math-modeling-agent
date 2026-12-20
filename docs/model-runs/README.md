# 在本机验证模型规划

使用 [Qwen2.5-0.5B-Instruct-GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/tree/9217f5db79a29953eb74d5343926648285ec7e67) 的 Q4_K_M 权重，在 Windows CPU 上通过 [llama.cpp b13368](https://github.com/ggml-org/llama.cpp/releases/tag/b13368) 启动回环服务。仓库不分发权重或推理程序。五个演示任务用于调试，单独记录，不加入正式评测样本。

| 记录 | 达到预期 | 观察 |
| --- | ---: | --- |
| [初始结构化计划](initial.json) | 0/5 | 小模型重复列出依赖、自我依赖，个别输出耗尽生成上限。应用在调用工具前拒绝。 |
| [约束执行顺序](bounded-orders.json) | 4/5 | 枚举合法顺序，模型在其中选择。供水不足时模型仍建议退出。 |
| [解释各恢复动作](with-effects.json) | 4/5 | 提示词描述了各动作能取得的证据，缺水例仍未给出证明。 |
| [增加独立容量诊断](current.json) | 5/5 | 模型选择退出费用求解后，本地检查器核实上限，获得缺口证明。该步来源记录为 local_check。 |

五个演示都通过，仍需考察主求解器故障但实际有解的情况。在[本机模型对照](../../evals/model-results/REPORT.md)中，规则模式在 72 次尝试中全部达到预期，动态模式达到 69 次。动态组 9 次失败恢复请求均由模型建议终止，随后由本地检查器补充容量证据。E2 的三次尝试因此都没有得到费用解。当前样本支持保留规则模式，未显示该小模型在已知故障上的优势。

## 复现

运行下列命令前，先在本机准备可信的 llama-server 和对应的 GGUF 文件。下例的端口仅供本机使用。评测时服务关闭网页界面、限制为一个并行槽位，使用 5 个 CPU 线程，采样温度为 0。建议给回环服务配置短期访问凭据，在 Agent 进程中通过 `MM_AGENT_API_KEY` 提供。

```sh
llama-server --offline --model /path/to/qwen2.5-0.5b-instruct-q4_k_m.gguf --alias Qwen2.5-0.5B-Instruct-Q4_K_M --host 127.0.0.1 --port 8080 --no-ui --no-slots --parallel 1 --ctx-size 8192 --threads 5 --threads-batch 5
```

另开终端，在仓库根目录的 Python 环境中执行。PowerShell 的环境变量写法见[使用手册](../usage.md#接入模型)。

```sh
python -m pip install -e ".[dev,model]"
export MM_AGENT_BASE_URL=http://127.0.0.1:8080/v1
export MM_AGENT_MODEL=Qwen2.5-0.5B-Instruct-Q4_K_M
export MM_AGENT_RESPONSE_FORMAT=json_schema
python scripts/check_model.py
python -m evals.run --local-model --output build/model-results
python -m evals.report --output build/model-results
```

调试记录是开发过程中的历史测量。当前代码复现的是最后一版策略，机器和依赖变化可能影响耗时与模型输出。真实模型评测只允许回环地址。审批案例使用固定的版本化草稿与模拟容器，不运行任何临时生成代码。本次 216 次尝试合计 216 个模型请求、109,036 个服务端报告的 tokens。缺参场景没有发请求，故障恢复场景可能发多个请求。未调用付费接口，没有估算电费。

| 文件 | SHA-256 |
| --- | --- |
| qwen2.5-0.5b-instruct-q4_k_m.gguf | `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db` |
| llama-b13368-bin-win-cpu-x64.zip | `6ddc1b22f4d41c191097cb1474e6ccc64d76f006c2b178cb04c61e64cddc103f` |
