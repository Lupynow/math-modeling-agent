"""Validated, serializable input and execution contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Pipe(Contract):
    start: str = Field(min_length=1)
    end: str = Field(min_length=1)
    capacity: float = Field(ge=0)
    cost: float = Field(ge=0)
    fixed: float = Field(default=0, ge=0)


class Network(Contract):
    pipes: list[Pipe] = Field(min_length=1, max_length=500)
    source: str = "0"
    sink: str = "4"
    unit: str = Field(min_length=1)
    demand: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_nodes(self) -> Network:
        nodes = {node for edge in self.pipes for node in (edge.start, edge.end)}
        if self.source == self.sink or not {self.source, self.sink} <= nodes:
            raise ValueError("起点、终点必须存在且不同")
        if any(edge.start == edge.end for edge in self.pipes):
            raise ValueError("不支持自环管道")
        return self

    @property
    def has_fixed_cost(self) -> bool:
        return any(p.fixed > 0 for p in self.pipes)


class Series(Contract):
    months: list[str]
    values: list[float] = Field(min_length=60, max_length=2400)
    unit: str = Field(min_length=1)

    @model_validator(mode="after")
    def monthly(self) -> Series:
        from datetime import date

        if len(self.months) != len(self.values):
            raise ValueError("月份数与观测数不一致")
        dates = [date.fromisoformat(m + "-01") for m in self.months]
        indexes = [d.year * 12 + d.month for d in dates]
        for i, (left, right) in enumerate(zip(indexes, indexes[1:], strict=False)):
            if right != left + 1:
                raise ValueError(f"月份缺失、重复或乱序：{self.months[i]} 与 {self.months[i + 1]}")
        return self


class Matrix(Contract):
    columns: list[str] = Field(min_length=1, max_length=100)
    rows: list[list[float]] = Field(min_length=2, max_length=20000)
    labels: list[str]

    @model_validator(mode="after")
    def check_dimensions(self) -> Matrix:
        if len(self.rows) != len(self.labels) or any(
            len(r) != len(self.columns) for r in self.rows
        ):
            raise ValueError("表格维度不一致")
        if not all(str(x).strip() for x in self.labels):
            raise ValueError("类别或方案名为空")
        return self


class Criteria(Matrix):
    weights: list[float]
    directions: list[Literal["pos", "neg"]]

    @model_validator(mode="after")
    def check_criteria(self) -> Criteria:
        if len(self.weights) != len(self.columns) or len(self.directions) != len(self.columns):
            raise ValueError("指标、权重、方向的数量必须一致")
        if min(self.weights) < 0 or abs(sum(self.weights) - 1) > 1e-8:
            raise ValueError("权重必须非负且合计为 1")
        if len(set(self.labels)) != len(self.labels):
            raise ValueError("方案名重复")
        return self


class TaskSpec(Contract):
    prompt: str = Field(min_length=1, max_length=4000)
    series: Series | None = None
    network: Network | None = None
    samples: Matrix | None = None
    criteria: Criteria | None = None

    @model_validator(mode="after")
    def check_inputs(self) -> TaskSpec:
        if not (self.series or self.network or self.samples or self.criteria):
            raise ValueError("需要至少一份输入数据")
        if self.network and self.network.demand is None:
            if not self.series:
                raise ValueError("请输入需求量或提供月度预测数据")
            if self.series.unit != self.network.unit or not self.series.unit.endswith("/month"):
                raise ValueError("月度预测与管道容量必须使用相同的每月单位")
        return self


Tool = Literal["forecast", "classify", "rank", "flow", "capacity", "fixed"]
Mode = Literal["static", "rules", "dynamic"]


class ToolSpec(Contract):
    name: Tool | Literal["alternate"]
    description: str
    guide: str
    section: str
    version: str = "1"
    requires_approval: bool = False


class Step(Contract):
    tool: Tool
    after: list[Tool] = Field(default_factory=list)


class Plan(Contract):
    steps: list[Step] = Field(min_length=1, max_length=6)
    reason: str = Field(min_length=1, max_length=500)


class ToolResult(Contract):
    tool: Tool
    status: Literal["ok", "failed", "infeasible", "blocked"]
    values: dict[str, Any] = Field(default_factory=dict)
    detail: str = ""


class CheckResult(Contract):
    passed: bool
    checks: list[str]
    error: str = ""


class Budget(Contract):
    replans: int = Field(default=3, ge=0, le=12)
    retries: int = Field(default=1, ge=0, le=3)
    calls: int = Field(default=12, ge=1, le=40)
    seconds: float = Field(default=180.0, gt=0, le=3600)
    tokens: int = Field(default=24000, gt=0)
