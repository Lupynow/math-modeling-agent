"""Recompute evidence without a language model or code execution."""

import math
from bisect import bisect_right
from datetime import date
from statistics import fmean

from .contracts import CheckResult, Criteria, Matrix, Series, TaskSpec, ToolResult
from .tools.water import check_water


def require(test: bool, message: str):
    if not test:
        raise ValueError(message)


def _near(a, b):
    return (
        type(a) in (float, int)
        and math.isfinite(a)
        and math.isclose(a, b, rel_tol=1e-8, abs_tol=1e-8)
    )


def _forecast(data: Series, v: dict) -> list[str]:
    require(
        v["months"] == data.months[-12:] and v["actual"] == data.values[-12:],
        "回测月份或实际值不符",
    )
    require(set(v["scores"]) == {"ARIMA", "SARIMA"}, "缺少候选模型")
    expected = [
        ("ARIMA", len(data.months) - 12),
        ("SARIMA", len(data.months) - 12),
        (v["model"], len(data.months)),
    ]
    for fit, (model, count) in zip(v["fits"], expected, strict=True):
        require(
            fit["model"] == model
            and fit["months"] == count
            and fit["optimizer"] in {"lbfgs", "powell"},
            "拟合窗口或方法不符",
        )
    for score in v["scores"].values():
        require(set(score) == {"mae", "predictions"}, "误差字段不符")
        mae = fmean(abs(a - b) for a, b in zip(v["actual"], score["predictions"], strict=True))
        require(_near(score["mae"], mae), "预测误差复算不符")
    minimum = min(score["mae"] for score in v["scores"].values())
    require(_near(v["scores"][v["model"]]["mae"], minimum), "没有选择较低验证误差的模型")
    last = date.fromisoformat(data.months[-1] + "-01")
    month = f"{last.year + last.month // 12:04d}-{last.month % 12 + 1:02d}"
    require(v["unit"] == data.unit and v["month"] == month, "目标月份或单位不符")
    require(
        v["lower"] <= v["forecast"] <= v["upper"]
        and all(
            type(v[k]) in (float, int) and math.isfinite(v[k])
            for k in ("lower", "upper", "forecast")
        ),
        "无效预测区间",
    )
    return ["验证窗口覆盖", "平均绝对误差", "模型选择", "下月日期与区间"]


def _classification(data: Matrix, v: dict) -> list[str]:
    from .tools.tabular import split

    labels = sorted(set(data.labels))
    require(v["classes"] == labels, "类别集不符")
    _, test = split(data)
    require(
        v["test_rows"] == test.tolist() and v["actual"] == [data.labels[i] for i in test],
        "验证集与标签不符",
    )
    counts = [[0] * len(labels) for _ in labels]
    indexes = {x: i for i, x in enumerate(labels)}
    for a, b in zip(v["actual"], v["predictions"], strict=True):
        counts[indexes[a]][indexes[b]] += 1
    require(counts == v["confusion"], "混淆矩阵不符")
    f1 = fmean(
        2 * row[i] / (sum(row) + sum(col[i] for col in counts)) for i, row in enumerate(counts)
    )
    require(_near(v["macro_f1"], f1), "宏平均 F1 不符")
    return ["留出样本", "混淆矩阵", "宏平均 F1"]


def _ranking(data: Criteria, v: dict) -> list[str]:
    vectors = []
    for column, w, kind in zip(
        zip(*data.rows, strict=True), data.weights, data.directions, strict=True
    ):
        top = max(column)
        transformed = [top - x if kind == "neg" else x for x in column]
        norm = math.hypot(*transformed)
        require(norm > 1e-12, "指标为零列")
        vectors.append([x * w / norm for x in transformed])
    ideal = [max(col) for col in vectors]
    worst = [min(col) for col in vectors]
    scores = [
        math.dist(row, worst) / (math.dist(row, ideal) + math.dist(row, worst) + 1e-10)
        for row in zip(*vectors, strict=True)
    ]
    require(all(_near(a, b) for a, b in zip(v["scores"], scores, strict=True)), "TOPSIS 得分不符")
    ordered = sorted(scores)
    ranks = [1 + len(ordered) - bisect_right(ordered, s + 1e-9) for s in scores]
    require(
        v["names"] == data.labels
        and ranks == v["ranks"]
        and v["winners"] == [name for name, r in zip(data.labels, ranks, strict=True) if r == 1],
        "方案排序不符",
    )
    return ["权重和方向", "贴近度", "排名与并列"]


def demand_for(task: TaskSpec, results: dict[str, ToolResult]) -> float:
    net = task.network
    if net is None:
        raise ValueError("缺少管网数据")
    if net.demand is not None:
        return net.demand
    upstream = results.get("forecast")
    if not upstream or upstream.status != "ok" or upstream.values["unit"] != net.unit:
        raise ValueError("缺少单位相同的需求预测")
    value = upstream.values["forecast"]
    require(math.isfinite(value) and value >= 0, "需求预测为负值或非有限")
    return value


def check(task: TaskSpec, result: ToolResult, prior: dict[str, ToolResult]) -> CheckResult:
    try:
        require(
            result.status == "ok" or (result.status == "infeasible" and result.tool == "capacity"),
            "工具未给出可核验的结果",
        )
        fields = {
            "forecast": "months actual scores model month unit forecast lower upper fits",
            "classify": "classes test_rows actual predictions macro_f1 confusion",
            "rank": "names scores ranks winners",
            "flow": "flow cost demand unit",
            "fixed": "flow cost demand unit approval",
            "capacity": "flow capacity gap demand unit source_side cut_rows",
        }
        require(set(result.values) == set(fields[result.tool].split()), "工具输出字段不符")
        match result.tool:
            case "forecast":
                checks = _forecast(task.series, result.values)
            case "classify":
                checks = _classification(task.samples, result.values)
            case "rank":
                checks = _ranking(task.criteria, result.values)
            case "flow" | "capacity" | "fixed":
                checks = check_water(task.network, demand_for(task, prior), result)
        return CheckResult(passed=True, checks=checks)
    except (KeyError, ValueError, TypeError, IndexError, AttributeError, ArithmeticError) as exc:
        return CheckResult(passed=False, checks=[], error=str(exc))
