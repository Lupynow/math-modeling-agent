import random

import pytest

from mm_agent.contracts import Network, Pipe
from mm_agent.inputs import demo
from mm_agent.tools.water import alternate, capacity, check_water, solve


def test_network_cut_is_independently_checked():
    net = demo("shortage").network
    result = capacity(net, 31)
    assert result.values["cut_rows"] == [4, 5, 7]
    assert sum(net.pipes[i - 1].capacity for i in result.values["cut_rows"]) == 30
    result.values["cut_rows"].pop()
    with pytest.raises(ValueError, match="最小割"):
        check_water(net, 31, result)


def test_rerouting_uses_reverse_edges():
    pipes = [
        Pipe(start=u, end=v, capacity=1, cost=c)
        for u, v, c in [
            ("s", "a", 0),
            ("s", "b", 0),
            ("a", "c", 0),
            ("a", "d", 2),
            ("b", "c", 1),
            ("b", "d", 10),
            ("c", "t", 0),
            ("d", "t", 0),
        ]
    ]
    net = Network(pipes=pipes, source="s", sink="t", unit="m3")
    # The first path s-a-c-t must be cancelled to reach the true minimum.
    result = alternate(net, 2)
    assert result.values["cost"] == 3 and result.values["flow"][2] == 0
    check_water(net, 2, result)


def test_cross_check_40_seeded_graphs():
    rng = random.Random(101)
    for _ in range(40):
        names = list("012345")
        edges = [("0", "5")] + [rng.sample(names, 2) for _ in range(17)]
        net = Network(
            pipes=[
                Pipe(start=u, end=v, capacity=rng.randint(1, 17), cost=rng.randint(0, 12))
                for u, v in edges
            ],
            source="0",
            sink="5",
            unit="L",
        )
        certificate = capacity(net, 500)
        check_water(net, 500, certificate)
        demand = certificate.values["capacity"] * rng.uniform(0.1, 0.95)
        ref = solve(net, demand)
        backup = alternate(net, demand)
        check_water(net, demand, ref)
        check_water(net, demand, backup)
        assert backup.values["cost"] == pytest.approx(ref.values["cost"])
