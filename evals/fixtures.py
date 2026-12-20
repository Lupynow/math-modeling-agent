"""Deterministic, original datasets distinct from the bundled demos."""

import math
import random

from mm_agent.contracts import Criteria, Matrix, Network, Pipe, Series, TaskSpec


def fixture(case, seed):
    rng = random.Random(f"{seed}/{case['id']}")
    task = {}
    if "caps" in case:
        pipes = []
        for i, (cap, price) in enumerate(zip(case["caps"], case["prices"], strict=True)):
            fixed = i + 1 if case["group"] == "approval" else 0
            pipes.extend(
                [
                    Pipe(start="S", end=str(i), capacity=cap, cost=1, fixed=fixed),
                    Pipe(start=str(i), end="T", capacity=cap + 1, cost=price - 1),
                ]
            )
        task["network"] = Network(
            pipes=pipes, source="S", sink="T", unit="L/month", demand=case.get("demand")
        )
    if "months" in case:
        n = case["months"]
        values = [
            case["level"]
            + 0.018 * i
            + 2 * math.sin(2 * math.pi * i / case["period"])
            + rng.gauss(0, 0.43)
            for i in range(n)
        ]
        task["series"] = Series(
            months=[f"{2005 + i // 12:04d}-{1 + i % 12:02d}" for i in range(n)],
            values=values,
            unit="L/month",
        )
    if "classes" in case:
        labels = [str(i) for i in range(case["classes"]) for _ in range(case["size"])]
        rows = [
            [rng.gauss(int(y), case["noise"]), rng.gauss(2 * int(y), 1.5), rng.random()]
            for y in labels
        ]
        task["samples"] = Matrix(columns=["a", "b", "c"], labels=labels, rows=rows)
    if "rows" in case:
        task["criteria"] = Criteria(
            columns=list("abc"[: len(case["weights"])]),
            labels=[f"s{i + 1}" for i in range(len(case["rows"]))],
            rows=case["rows"],
            weights=case["weights"],
            directions=case["directions"],
        )
    prompt = {
        "flow": "在容量限制下按需求求最低成本。",
        "fault": "用给定管网求满足需求的最低费用。",
        "chain": "预测下月用量并计算最低费用。",
        "approval": "求含管道一次性启用费的供水方案。",
        "forecast": "预测下一月的数值。",
        "classify": "训练分类器并核验留出集表现。",
        "rank": "按权重和方向对方案综合排名。",
    }[case["group"]]
    return TaskSpec(prompt=prompt, **task)
