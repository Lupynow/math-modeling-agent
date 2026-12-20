"""Adapt existing network templates and verify their results independently."""

from __future__ import annotations

import math
from collections import defaultdict

from ..contracts import Network, ToolResult

TOL = 1e-7


def _graph(net: Network):
    # Edmonds-Karp modifies the residual graph. Never share it between calls.
    from .._optimization.network_flow_template import FlowGraph

    nodes = sorted({name for edge in net.pipes for name in (edge.start, edge.end)})
    ids = {name: i for i, name in enumerate(nodes)}
    g = FlowGraph(len(ids))
    for pipe in net.pipes:
        g.add_edge(ids[pipe.start], ids[pipe.end], pipe.capacity, pipe.cost)
    return g, ids[net.source], ids[net.sink]


def solve(net: Network, demand: float) -> ToolResult:
    from .._optimization.network_flow_template import min_cost_flow_lp

    if net.has_fixed_cost:
        raise ValueError("按量计费工具不支持固定启用费")
    answer = min_cost_flow_lp(*_graph(net), required_flow=demand)
    if not answer["success"]:
        # A solver failure is not a proof of infeasibility.
        return ToolResult(tool="flow", status="failed", detail="求解器未返回有效解")
    return ToolResult(
        tool="flow",
        status="ok",
        values={
            "flow": answer["flow"].tolist(),
            "cost": float(answer["total_cost"]),
            "demand": demand,
            "unit": net.unit,
        },
    )


def capacity(net: Network, demand: float) -> ToolResult:
    from .._optimization.network_flow_template import edmonds_karp

    graph, source, sink = _graph(net)
    maximum, flow = edmonds_karp(graph, source, sink)
    # Produce an explicit source-side certificate from the solver's residual graph.
    reached = {source}
    stack = [source]
    while stack:
        for i in graph.adj[stack.pop()]:
            _, dest, cap, x, _ = graph.edges[i]
            if dest not in reached and cap - x > TOL:
                reached.add(dest)
                stack.append(dest)
    nodes = sorted({name for edge in net.pipes for name in (edge.start, edge.end)})
    left = [nodes[i] for i in sorted(reached)]
    cut = [i + 1 for i, p in enumerate(net.pipes) if p.start in left and p.end not in left]
    gap = max(0.0, demand - maximum)
    return ToolResult(
        tool="capacity",
        status="infeasible" if gap > TOL else "ok",
        values={
            "capacity": maximum,
            "gap": gap,
            "flow": flow,
            "demand": demand,
            "unit": net.unit,
            "source_side": left,
            "cut_rows": cut,
        },
    )


def alternate(net: Network, demand: float) -> ToolResult:
    """Successive shortest paths on the residual graph, independent of linprog."""
    if net.has_fixed_cost:
        raise ValueError("增广路工具不支持固定启用费")
    graph, source, sink = _graph(net)
    edges = graph.edges
    remaining = demand
    # Include reverse edges: a later augmentation may reroute an earlier one.
    for _ in range(4 * len(net.pipes) + 1):
        if remaining <= TOL:
            flows = [edge[3] for edge in edges[::2]]
            return ToolResult(
                tool="flow",
                status="ok",
                values={
                    "flow": flows,
                    "cost": math.fsum(x * p.cost for x, p in zip(flows, net.pipes, strict=True)),
                    "demand": demand,
                    "unit": net.unit,
                },
            )
        distance = [math.inf] * graph.n
        distance[source] = 0.0
        predecessor = [None] * graph.n
        for _ in range(graph.n - 1):
            changed = False
            for i, (u, v, cap, x, cost) in enumerate(edges):
                if cap - x > TOL and distance[u] + cost < distance[v] - 1e-10:
                    distance[v] = distance[u] + cost
                    predecessor[v] = i
                    changed = True
            if not changed:
                break
        route = []
        node = sink
        while node != source:
            i = predecessor[node]
            if i is None or len(route) >= graph.n:
                return ToolResult(tool="flow", status="failed", detail="无可用的增广路径")
            route.append(i)
            node = edges[i][0]
        push = min(remaining, min(edges[i][2] - edges[i][3] for i in route))
        for i in route:
            edges[i][3] += push
            edges[i ^ 1][3] -= push
        remaining -= push
    return ToolResult(tool="flow", status="failed", detail="达到增广次数上限")


def _finite(x: object) -> bool:
    return type(x) in (float, int) and math.isfinite(x)


def _close(a: float, b: float) -> bool:
    return _finite(a) and _finite(b) and math.isclose(a, b, abs_tol=TOL, rel_tol=1e-9)


def _verify_maximum(residual, source, sink):
    # A feasible flow with no augmenting path certifies the cut bound.
    reachable = {source}
    for _ in range(len(residual) + 1):
        before = len(reachable)
        for u, v, _ in residual:
            if u in reachable:
                reachable.add(v)
        if before == len(reachable):
            break
    if sink in reachable:
        raise ValueError("仍存在增广路，供水上限不成立")
    return reachable


def _verify_optimality(residual, n):
    # A cost-reducing circulation would contain a negative residual cycle.
    distances = defaultdict(float)
    for _ in range(n):
        changed = False
        for u, v, cost in residual:
            if distances[v] > distances[u] + cost + 1e-10:
                distances[v] = distances[u] + cost
                changed = True
        if not changed:
            return
    raise ValueError("可通过调整流量降低费用，当前方案并非最优")


def check_water(net: Network, demand: float, result: ToolResult) -> list[str]:
    v = result.values
    if v["unit"] != net.unit or not _close(v["demand"], demand):
        raise ValueError("需求或单位不一致")
    if result.tool != "capacity" and net.has_fixed_cost != (result.tool == "fixed"):
        raise ValueError("费用模型不一致")
    if result.tool == "capacity":
        maximum = v["capacity"]
        if not _finite(maximum) or maximum < 0 or not _close(v["gap"], max(0, demand - maximum)):
            raise ValueError("供水上限或缺口错误")
        if result.status != ("infeasible" if demand - maximum > TOL else "ok"):
            raise ValueError("无解状态与容量不一致")
        required = maximum
    else:
        if result.status != "ok":
            raise ValueError("无有效求解结果")
        required = demand
    balances = defaultdict(float)
    residual = []
    total = 0.0
    for pipe, x in zip(net.pipes, v["flow"], strict=True):
        if not _finite(x) or x < -TOL or x > pipe.capacity + TOL:
            raise ValueError("流量超出边容量")
        balances[pipe.start] += x
        balances[pipe.end] -= x
        total += pipe.cost * x + (pipe.fixed if x > TOL else 0)
        if pipe.capacity - x > TOL:
            residual.append((pipe.start, pipe.end, pipe.cost))
        if x > TOL:
            residual.append((pipe.end, pipe.start, -pipe.cost))
    for node, value in balances.items():
        expected = {net.source: required, net.sink: -required}.get(node, 0.0)
        if not _close(value, expected):
            raise ValueError(f"节点 {node} 流量不守恒")
    checks = ["单位与需求", "边容量", "节点流量守恒"]
    if result.tool == "capacity":
        left = _verify_maximum(residual, net.source, net.sink)
        rows = [i + 1 for i, p in enumerate(net.pipes) if p.start in left and p.end not in left]
        if v["source_side"] != sorted(left) or v["cut_rows"] != rows:
            raise ValueError("最小割分区或管道清单不一致")
        bound = math.fsum(net.pipes[row - 1].capacity for row in rows)
        if not _close(bound, maximum):
            raise ValueError("割容量与最大流不一致")
        checks += ["无增广路", "割容量等于流量", "供水缺口"]
    else:
        if not _close(v["cost"], total):
            raise ValueError("总费用复算不符")
        checks.append("费用复算")
        if result.tool == "flow":
            _verify_optimality(residual, len(balances))
            checks.append("残量网络无负费用环")
        else:
            checks.append("固定费已计入，仅核验可行性")
    return checks
