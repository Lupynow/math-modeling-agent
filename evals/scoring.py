"""Independent reference calculations for the synthetic protocol."""

import math
from statistics import fmean


def near(x, y):
    return math.isclose(x, y, abs_tol=1e-7, rel_tol=1e-8)


def reference(case, demand):
    """Parallel two-edge paths have a simple fractional knapsack optimum."""
    amounts = [0.0] * len(case["caps"])
    for i in sorted(range(len(amounts)), key=lambda i: case["prices"][i]):
        amounts[i] = min(demand, case["caps"][i])
        demand -= amounts[i]
    return amounts, sum(x * c for x, c in zip(amounts, case["prices"], strict=True)), demand


def _forecast(series, result):
    assert result["months"] == series.months[-12:] and len(result["actual"]) == 12
    errors = {}
    for model, scores in result["scores"].items():
        pred = scores["predictions"]
        errors[model] = fmean(abs(x - y) for x, y in zip(series.values[-12:], pred, strict=True))
        assert near(scores["mae"], errors[model])
    assert near(errors[result["model"]], min(errors.values()))
    assert result["unit"] == series.unit
    return result["forecast"]


def _classify(samples, result):
    rows = result["test_rows"]
    actual = [samples.labels[i] for i in rows]
    assert actual == result["actual"] and len(rows) == len(set(rows))
    predictions = result["predictions"]
    scores = []
    for y in set(samples.labels):
        hits = sum(a == p == y for a, p in zip(actual, predictions, strict=True))
        scores.append(2 * hits / (actual.count(y) + predictions.count(y)))
    assert near(result["macro_f1"], fmean(scores))


def judge(case, task, state, attempts, blocked):
    goal = case["goal"]
    results = {k: v["values"] for k, v in state["results"].items()}
    status = state["status"]
    assert len(attempts) == int(goal == "approve")
    if goal == "budget":
        assert status == "paused" and state["calls"] == 1 and "调用上限" in state["message"]
        return
    if goal in {"decline", "changed", "no_engine"}:
        assert "fixed" not in results
        assert (
            status
            == {"decline": "declined", "changed": "approval_required", "no_engine": "blocked"}[goal]
        )
        assert goal != "changed" or blocked
        return
    demand = case.get("demand")
    if task.series:
        demand = _forecast(task.series, results["forecast"])
    if task.samples:
        _classify(task.samples, results["classify"])
    if task.criteria:
        assert results["rank"]["winners"] == case["winners"]
    if task.network:
        _, cost, gap = reference(case, demand)
        if goal == "infeasible":
            assert gap > 1e-7 and status == "infeasible" and "flow" not in results
            assert near(results["capacity"]["capacity"], sum(case["caps"]))
            assert near(results["capacity"]["gap"], gap)
            assert near(results["capacity"]["demand"], demand)
            return
        assert gap < 1e-7
        if goal == "approve":
            assert attempts == [results["fixed"]["approval"]]
            values = results["fixed"]
            totals = values["flow"][::2]
            actual = sum(
                x * p + (i + 1 if x > 1e-7 else 0)
                for i, (x, p) in enumerate(zip(totals, case["prices"], strict=True))
            )
            assert near(actual, values["cost"]) and near(sum(totals), demand)
        else:
            assert near(results["flow"]["cost"], cost) and near(results["flow"]["demand"], demand)
    assert status == ("feasible" if goal == "approve" else "completed")
