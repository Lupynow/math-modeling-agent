import pytest

from mm_agent.inputs import demo, parse, sample
from mm_agent.tools.tabular import classify, forecast, rank
from mm_agent.validators import check


@pytest.mark.parametrize(
    "name,tool,field,metric",
    [
        ("forecast", forecast, "series", "month"),
        ("classify", classify, "samples", "macro_f1"),
        ("rank", rank, "criteria", "ranks"),
    ],
)
def test_metric_tampering(name, tool, field, metric):
    task = demo(name)
    result = tool(getattr(task, field))
    assert check(task, result, {}).passed
    result.values[metric] = None
    assert not check(task, result, {}).passed


def test_no_month_dropped():
    rows = sample("usage").splitlines()
    del rows[14]
    with pytest.raises(ValueError, match="月份"):
        parse("x", ["\n".join(rows)])


def test_original_120_month_backtest():
    from mm_agent._ml.time_series_forecast_template import TimeSeriesForecaster

    from mm_agent.contracts import Series, TaskSpec

    series = TimeSeriesForecaster._load_data()
    data = Series(
        months=series.index.strftime("%Y-%m").tolist(), values=series.tolist(), unit="value"
    )
    result = forecast(data)
    assert check(TaskSpec(prompt="test", series=data), result, {}).passed
    assert result.values["month"] == "2025-01" and len(result.values["actual"]) == 12


def test_rank_tie_and_guard():
    task = parse(
        "x", ["name,a,b\nA,2,2\nB,2,2\nC,3,1"], weights=[0.5, 0.5], directions=["neg", "pos"]
    )
    result = rank(task.criteria)
    assert result.values["winners"] == ["A", "B"]
    assert check(task, result, {}).passed
    task.criteria.rows[2][0] = 2
    with pytest.raises(ValueError, match="零列"):
        rank(task.criteria)
