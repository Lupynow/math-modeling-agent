# 可复核的运行样例

这三次运行来自随包合成数据。只保留结果、输入、图表、日志和摘要，省略运行时检查点。在仓库根目录执行下列命令可直接复算，无需模型或 Docker。

| 场景 | 报告 | 数值 | 事件 |
| --- | --- | --- | --- |
| water | [报告](84bbba95efe44177995ec015f099f3ef/report.md) | [原始结果](84bbba95efe44177995ec015f099f3ef/artifacts/results.json) | [日志](84bbba95efe44177995ec015f099f3ef/events.jsonl) |
| shortage | [报告](8580bd8f7b264177b2478cb61bf9116a/report.md) | [原始结果](8580bd8f7b264177b2478cb61bf9116a/artifacts/results.json) | [日志](8580bd8f7b264177b2478cb61bf9116a/events.jsonl) |
| chain | [报告](d8ac7eaf228e4bbfbf0ee3410ffeb34e/report.md) | [原始结果](d8ac7eaf228e4bbfbf0ee3410ffeb34e/artifacts/results.json) | [日志](d8ac7eaf228e4bbfbf0ee3410ffeb34e/events.jsonl) |

~~~sh
mm-agent verify 84bbba95efe44177995ec015f099f3ef --runs-dir docs/showcase
mm-agent verify 8580bd8f7b264177b2478cb61bf9116a --runs-dir docs/showcase
mm-agent verify d8ac7eaf228e4bbfbf0ee3410ffeb34e --runs-dir docs/showcase
~~~
