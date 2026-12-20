import pytest

from mm_agent.inputs import demo
from mm_agent.tools.water import capacity, check_water, solve


def test_original_cost_and_replay():
    n = demo("water").network
    result = solve(n, 18)
    assert result.values["cost"] == pytest.approx(96)
    assert check_water(n, 18, result)
    result.values["cost"] = 90
    with pytest.raises(ValueError, match="费用复算"):
        check_water(n, 18, result)


def test_zero_placeholder_never_reported():
    n = demo("water").network
    failed = solve(n, 31)
    assert failed.status == "failed" and not failed.values
    r = capacity(n, 31)
    assert r.status == "infeasible"
    assert r.values["capacity"] == 30 and r.values["gap"] == 1
    assert check_water(n, 31, r)
    assert capacity(n, 31) == r
    assert capacity(n, 18).status == "ok"


def test_nonoptimal_feasible_and_fake_max():
    n = demo("water").network
    r = solve(n, 18)
    r.values.update(flow=[12, 6, 0, 12, 0, 12, 6], cost=102)
    with pytest.raises(ValueError, match="并非最优"):
        check_water(n, 18, r)
    r.tool = "capacity"
    r.values.update(capacity=18, gap=0)
    with pytest.raises(ValueError, match="增广路"):
        check_water(n, 18, r)


def test_malformed_inputs():
    from mm_agent.inputs import parse, sample

    with pytest.raises(ValueError, match="不同"):
        parse("x", [sample("pipes")], source="4", demand=1)
    with pytest.raises(ValueError, match="启用费"):
        solve(demo("fixed").network, 18)
    with pytest.raises(ValueError, match="单位"):
        parse("x", [sample("usage").replace("/month", "/day"), sample("pipes")])
