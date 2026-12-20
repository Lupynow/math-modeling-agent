[PAPER_READY]

# 建模与求解草稿

运行 `d8ac7eaf228e4bbfbf0ee3410ffeb34e` · 已完成并核验
输入版本 `e9b0d59d8b06446cce50a963ef6af49170564aa5e4ccb3d9dc69a846e0d36cec`

## 方法与结果

将末 12 个月作为验证窗口，比较 ARIMA 与 SARIMA 的平均绝对误差。选取误差较低的模型，在全部已知历史上重新拟合。SARIMA 预测 2025-01 为 20.3313 m3/month。留出 12 个月的验证误差：ARIMA MAE 1.5323，SARIMA MAE 0.6032。

数据来源为 `artifacts/results.json → results.forecast.values`。

将管道建模为有向边，在满足容量约束与逐节点流量守恒的条件下最小化总费用。对得到的可行流检查残量网络，未发现可降低总费用的负费用环。需求 20.3313 m3/month，最低费用 109.98755。

数据来源为 `artifacts/results.json → results.flow.values`。

## 局限与待验证事项

- 留出期参与了模型选择，仍需在独立时间窗口评估泛化误差。
- 供水结论仅针对给定的网络、单位与需求，未纳入管损和容量波动。

请补充真实数据来源和经核对的文献。交接标记只用于写作，不授权执行程序。
