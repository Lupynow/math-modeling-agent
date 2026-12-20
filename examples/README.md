# 示例数据

本目录只包含可公开的合成样本。管网来自本仓库已有的五节点供水模板，月度用量与管道使用同一单位。数据仅用于演示。

| 文件 | 表头与语义 | 约束 |
| --- | --- | --- |
| [usage.csv](usage.csv) | `month,value,unit`，每行一个月份 | 连续 60 至 2400 个月，月份为 YYYY-MM。示例 120 个月，单位 m3/month |
| [pipes.csv](pipes.csv) | `start,end,capacity,cost,unit`，每行一条有向管道 | 容量和单位费用非负，最多 500 条。默认起点 0，终点 4，可用 `--source` 与 `--sink` 改变 |
| [fixed.csv](fixed.csv) | 在管网上增加 `fixed`，管道实际启用时收一次费用 | 非负。任一正固定费都会走受审批的程序路径，按量计价工具不得忽略固定费 |
| [parts.csv](parts.csv) | 3 个数值特征和 `label`，90 个零件 | 用 `--target` 指定其他标签列。要求 2 至 100 类，每类至少 5 行 |
| [suppliers.csv](suppliers.csv) | `name` 为方案名，其余为数值指标 | 逐列指定权重与方向。权重非负且合计 1，pos 越大越好，neg 越小越好 |

分类、评价均最多 20,000 行和 100 个数值特征。未提供缺失值填充，单位转换和异常值处理需要在输入前完成。修改列顺序时，必须同步更新指标权重和方向。

[运行手册](../docs/usage.md) · [已有运行样例](../docs/showcase/README.md)
