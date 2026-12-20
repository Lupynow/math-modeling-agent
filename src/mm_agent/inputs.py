"""Read approved CSVs locally, without giving the planner arbitrary filesystem access."""

import csv
from importlib.resources import files
from io import StringIO
from pathlib import Path

from .contracts import Criteria, Matrix, Network, Pipe, Series, TaskSpec


class MissingInput(ValueError):
    """A user constraint, never a value the planner can invent."""

    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field


def sample(name: str) -> str:
    if name not in {"usage", "pipes", "fixed", "parts", "suppliers"}:
        raise ValueError("未知样例")
    return files("mm_agent.samples").joinpath(name + ".csv").read_text(encoding="utf-8")


def _table(raw: str) -> tuple[list[str], list[dict]]:
    reader = csv.DictReader(StringIO(raw.lstrip("\ufeff")), strict=True)
    names = reader.fieldnames
    if not names or len(set(names)) != len(names) or not all(names):
        raise ValueError("缺少列名或列名重复")
    rows = list(reader)
    if not rows or any(
        None in row or any(v is None or not v.strip() for v in row.values()) for row in rows
    ):
        raise ValueError("CSV 为空、行列错位或包含空值")
    return names, rows


def _unit(rows: list[dict]) -> str:
    units = {r.get("unit", "").strip() for r in rows}
    if len(units) != 1 or "" in units:
        raise ValueError("每行都需提供一致的 unit")
    return units.pop()


def parse(
    prompt: str,
    tables: list[str],
    *,
    demand: float | None = None,
    source: str = "0",
    sink: str = "4",
    target: str = "label",
    weights: list[float] | None = None,
    directions: list[str] | None = None,
) -> TaskSpec:
    data = {}
    for raw in tables:
        names, rows = _table(raw)
        fields = set(names)
        if {"start", "end", "capacity", "cost"} <= fields:
            if fields - {"start", "end", "capacity", "cost", "unit", "fixed"}:
                raise ValueError("不支持的管网字段，不能忽略额外约束")
            group = "network"
            item = Network(
                source=source,
                sink=sink,
                demand=demand,
                unit=_unit(rows),
                pipes=[
                    Pipe(
                        start=r["start"],
                        end=r["end"],
                        capacity=float(r["capacity"]),
                        cost=float(r["cost"]),
                        fixed=float(r.get("fixed", 0)),
                    )
                    for r in rows
                ],
            )
        elif fields == {"month", "value", "unit"}:
            group = "series"
            item = Series(
                months=[r["month"] for r in rows],
                values=[float(r["value"]) for r in rows],
                unit=_unit(rows),
            )
        elif target in fields or "name" in fields:
            is_rank = target not in fields
            key = "name" if is_rank else target
            cols = [c for c in names if c != key]
            if is_rank and not weights:
                raise MissingInput("weights", "需要按列指定 --weights，列顺序为 " + ", ".join(cols))
            if is_rank and not directions:
                raise MissingInput(
                    "directions", "需要按列指定 --directions，列顺序为 " + ", ".join(cols)
                )
            groups = dict(
                columns=cols,
                rows=[[float(r[c]) for c in cols] for r in rows],
                labels=[r[key] for r in rows],
            )
            if is_rank:
                group = "criteria"
                item = Criteria(**groups, weights=weights, directions=directions)
            else:
                group = "samples"
                item = Matrix(**groups)
        else:
            raise MissingInput(
                "target",
                "无法识别表头，请检查 CSV 规范或用 --target 指定标签列。现有列为 "
                + ", ".join(names),
            )
        if group in data:
            raise ValueError(f"输入表类型重复：{group}")
        data[group] = item
    if demand is not None and "network" not in data:
        raise ValueError("指定需求量时需要管网表")
    if "network" in data and demand is None and "series" not in data:
        raise MissingInput(
            "demand", "请输入需求量 --demand 或提供同单位的月度数据。单位为 " + data["network"].unit
        )
    if (weights or directions) and "criteria" not in data:
        raise ValueError("指定指标参数时需要评价表")
    return TaskSpec(prompt=prompt, **data)


def from_paths(paths: list[Path], prompt: str, **kwargs) -> TaskSpec:
    if len(paths) > 4 or any(not p.is_file() or p.stat().st_size > 4_000_000 for p in paths):
        raise ValueError("最多读取四份 CSV，每份不超过 4 MB")
    return parse(prompt, [p.read_text(encoding="utf-8-sig") for p in paths], **kwargs)


def demo(name: str, demand: float | None = None) -> TaskSpec:
    if name in ("water", "fixed", "shortage"):
        value = 31.0 if name == "shortage" else 18.0
        return parse(
            "计算最低供水费用",
            [sample("fixed" if name == "fixed" else "pipes")],
            demand=value if demand is None else demand,
        )
    if name == "chain":
        return parse("预测下月用水量，求最低供水费用", [sample("usage"), sample("pipes")])
    if name == "forecast":
        return parse("对比模型并预测下月用水量", [sample("usage")])
    if name == "classify":
        return parse("根据尺寸和质量预测零件类别", [sample("parts")])
    if name == "rank":
        return parse(
            "对供应商进行综合评价",
            [sample("suppliers")],
            weights=[0.35, 0.4, 0.25],
            directions=["neg", "pos", "pos"],
        )
    raise ValueError("可用示例：water, shortage, forecast, classify, rank, chain, fixed")
