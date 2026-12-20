"""Render only independently checked numbers. Rebuilding a report needs no API."""

from __future__ import annotations

import html
import re
from pathlib import Path

from .contracts import TaskSpec, ToolResult

STATUS = {
    "completed": "已完成并核验",
    "feasible": "可行性已核验，最优性待证",
    "infeasible": "约束无解，已核验",
    "approval_required": "等待执行确认",
    "checkpoint": "已保存检查点",
    "blocked": "执行受阻",
    "failed": "未完成",
    "declined": "用户未授权",
    "paused": "已暂停",
}


def clean(text) -> str:
    return (
        html.escape(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(text)))
        .replace("|", "\\|")
        .replace("[", "\\[")
    )


def summary(r: ToolResult) -> str:
    v = r.values
    match r.tool:
        case "flow":
            return f"需求 {v['demand']:.6g} {v['unit']}，最低费用 {v['cost']:.8g}"
        case "fixed":
            return f"含固定费的可行方案费用 {v['cost']:.8g}，未独立证明最优"
        case "capacity":
            return f"输送上限 {v['capacity']:.6g} {v['unit']}，缺口 {v['gap']:.6g}"
        case "forecast":
            scores = "，".join(f"{k} MAE {s['mae']:.4f}" for k, s in v["scores"].items())
            return (
                f"{v['model']} 预测 {v['month']} 为 {v['forecast']:.6g} {v['unit']}。"
                f"留出 12 个月的验证误差：{scores}"
            )
        case "classify":
            return f"留出 {len(v['actual'])} 个样本，宏平均 F1 为 {v['macro_f1']:.4f}"
        case "rank":
            return "综合排名第一：" + "、".join(v["winners"])


def render(run_id: str, task: TaskSpec, record: dict) -> str:
    result = record["results"]
    source = "本地工具与规则" if record["provider"] == "offline" else "模型规划 + 本地工具"
    lines = [
        "# 数学建模报告",
        "",
        f"运行 `{run_id}` · {source} · {STATUS[record['status']]}",
        "",
        clean(task.prompt),
        "",
        clean(record["message"]),
        "",
        "## 核验结果",
        "",
    ]
    if not result:
        lines.append("暂无通过核验的结果。")
    for name, item in result.items():
        obj = ToolResult.model_validate(item)
        v = obj.values
        lines += [
            f"### {name}",
            "",
            clean(summary(obj)),
            "",
            "核验项目：" + "、".join(record["checks"][name]),
            "",
            f"证据：`artifacts/results.json → results.{name}.values`",
            "",
        ]
        if name in ("flow", "capacity", "fixed"):
            lines += [
                "| 行 | 管道 | 流量 | 容量 | 单价 | 启用费 |",
                "| ---: | --- | ---: | ---: | ---: | ---: |",
            ]
            for row, (p, x) in enumerate(zip(task.network.pipes, v["flow"], strict=True), start=1):
                lines.append(
                    f"| {row} | {clean(p.start)} → {clean(p.end)} | {x:.8g} | {p.capacity:.8g} | {p.cost:.8g} | {p.fixed:.8g} |"
                )
            lines.append("")
        if name == "capacity":
            rows = "、".join(map(str, v["cut_rows"])) or "无"
            terms = (
                " + ".join(f"{task.network.pipes[i - 1].capacity:.8g}" for i in v["cut_rows"])
                or "0"
            )
            lines += [
                f"最小割穿过的管道行号为 {rows}。割容量 {terms} = {v['capacity']:.8g}，与已实现的流量相等。"
                f"需求为 {v['demand']:.8g} {clean(v['unit'])}。",
                "",
            ]
        if name == "classify":
            lines += [
                "混淆矩阵的行表示实际类别，列表示预测类别。类别顺序为 "
                + "、".join(map(clean, v["classes"]))
                + "。",
                "",
            ]
        if name == "forecast":
            for fit in v["fits"]:
                if fit["optimizer"] == "powell":
                    lines += [
                        f"{fit['model']} 在 {fit['months']} 个月的拟合中首次未收敛，改用 Powell 优化器后收敛。",
                        "",
                    ]
            lines += [
                f"95% 模型预测区间 [{v['lower']:.5g}, {v['upper']:.5g}]。留出期用于选型，未另测独立测试集。",
                "",
            ]
        if name == "rank":
            lines += ["| 方案 | 贴近度 | 名次 |", "| --- | ---: | ---: |"]
            lines.extend(
                f"| {clean(n)} | {s:.6g} | {r} |"
                for n, s, r in zip(v["names"], v["scores"], v["ranks"], strict=True)
            )
            lines.append("")
        if name in ("forecast", "rank", "classify", "flow", "fixed", "capacity"):
            lines += [f"![{name}](artifacts/{name}.svg)", ""]
    lines += ["## 计划记录", ""]
    if record["provider"] == "model":
        lines += ["以下为模型的规划建议。数值结论请以上方核验结果为准。", ""]
    lines.extend(f"- {clean(change)}" for change in record["decisions"])
    if record["errors"]:
        lines += ["", "## 失败与诊断", ""]
        lines.extend(
            f"- {clean(e['tool'])} / {clean(e['kind'])} · {clean(e['detail'])}"
            for e in record["errors"]
        )
    lines += [
        "",
        "## 写作交接",
        "",
        f"`[PAPER_READY]` 草稿状态：{STATUS[record['status']]}。仅上列已核验结果可供引用。"
        "缺失步骤保留为待验证，不补写数字。",
        "",
        "[方法、结果与局限草稿](paper.md)",
        "",
    ]
    return "\n".join(lines)


def handoff(run_id: str, task: TaskSpec, record: dict) -> str:
    """Short deterministic paper draft. Do not quote planning suggestions as findings."""
    lines = [
        "[PAPER_READY]",
        "",
        "# 建模与求解草稿",
        "",
        f"运行 `{run_id}` · {STATUS[record['status']]}",
        f"输入版本 `{record['input_digest']}`",
        "",
        "## 方法与结果",
        "",
    ]
    methods = {
        "forecast": "将末 12 个月作为验证窗口，比较 ARIMA 与 SARIMA 的平均绝对误差。选取误差较低的模型，在全部已知历史上重新拟合。",
        "classify": "按类别分层划分训练集和 20% 留出集，训练含 100 棵树的随机森林。按类别计算 F1 并取算术平均。",
        "rank": "按指定方向处理各指标，使用向量归一化和给定权重构造决策矩阵，再按 TOPSIS 贴近度排序。",
        "flow": "将管道建模为有向边，在满足容量约束与逐节点流量守恒的条件下最小化总费用。对得到的可行流检查残量网络，未发现可降低总费用的负费用环。",
        "capacity": "用增广路算法计算最大流，复核源点可达分区对应的割容量，所得容量上界与可实现的流量相等。",
        "fixed": "在按量计费的基础上，对正流量管道计入一次启用费。复核管道容量、节点流量守恒与费用。",
    }
    for name, raw in record["results"].items():
        item = ToolResult.model_validate(raw)
        lines += [
            methods[name] + clean(summary(item)) + "。",
            "",
            f"数据来源为 `artifacts/results.json → results.{name}.values`。",
            "",
        ]
    if not record["results"]:
        lines += ["本次没有可引用的核验数值，实验结果待验证。", ""]
    lines += ["## 局限与待验证事项", ""]
    if task.series:
        lines += ["- 留出期参与了模型选择，仍需在独立时间窗口评估泛化误差。"]
    if task.samples:
        lines += ["- 当前结果基于一次分层划分，应进一步检验不同划分下的波动。"]
    if task.criteria:
        lines += ["- 排名受指标方向和权重影响，需要检查权重变化对结论的影响。"]
    if task.network:
        lines += ["- 供水结论仅针对给定的网络、单位与需求，未纳入管损和容量波动。"]
    if record["status"] not in ("completed", "infeasible", "feasible"):
        lines += ["- 任务尚未完成。未执行或未通过核验的步骤保留为待验证。"]
    lines += ["", "请补充真实数据来源和经核对的文献。交接标记只用于写作，不授权执行程序。", ""]
    return "\n".join(lines)


def figures(folder: Path, task: TaskSpec, results: dict):
    if not results:
        return
    import numpy as np
    from matplotlib.figure import Figure

    for name, item in results.items():
        v = item["values"]
        fig = Figure(figsize=(7.4, 3.6), layout="constrained")
        ax = fig.subplots()
        ax.spines[["top", "right"]].set_visible(False)
        ax.set_axisbelow(True)
        if name == "forecast":
            ax.plot(v["months"], v["actual"], color="#1b273a", lw=2, label="Observed")
            for model, score in v["scores"].items():
                ax.plot(v["months"], score["predictions"], lw=1.5, label=model)
            ax.set_title("Validation window · 12 months", loc="left")
            ax.tick_params(axis="x", labelrotation=35, labelsize=8)
            ax.legend(frameon=False, ncols=3, fontsize=8)
        elif name == "classify":
            cm = np.array(v["confusion"])
            ax.imshow(cm, cmap="Blues")
            if len(cm) <= 12:
                for (i, j), n in np.ndenumerate(cm):
                    ax.text(
                        j,
                        i,
                        str(n),
                        ha="center",
                        va="center",
                        color="white" if n > cm.max() / 2 else "#172637",
                    )
            ax.set(xlabel="Predicted class index", ylabel="Actual class index")
            ax.set_title("Held-out confusion matrix", loc="left")
        elif name == "rank":
            ax.bar(range(1, len(v["scores"]) + 1), v["scores"], color="#117b75")
            ax.set(xlabel="Alternative · row number", ylim=(0, 1))
            ax.set_title("TOPSIS · relative closeness", loc="left")
        else:
            edges = np.arange(len(v["flow"])) + 1
            ax.bar(
                edges, [p.capacity for p in task.network.pipes], color="#dce4ef", label="Capacity"
            )
            ax.bar(edges, v["flow"], color="#176c79", label="Flow")
            ax.set_xlabel("Pipe · row number")
            ax.set_title("Network flow and capacity", loc="left")
            ax.legend(frameon=False, ncols=2)
        fig.savefig(folder / (name + ".svg"), format="svg", metadata={"Date": None})
