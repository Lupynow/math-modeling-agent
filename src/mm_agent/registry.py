"""Only trusted functions can be called by name. No generated Python here."""

from .contracts import TaskSpec, ToolResult
from .tools import tabular, water
from .validators import demand_for


def call(tool: str, task: TaskSpec, prior: dict[str, ToolResult]) -> ToolResult:
    match tool:
        case "forecast":
            return tabular.forecast(task.series)
        case "classify":
            return tabular.classify(task.samples)
        case "rank":
            return tabular.rank(task.criteria)
        case "flow":
            return water.solve(task.network, demand_for(task, prior))
        case "alternate":
            return water.alternate(task.network, demand_for(task, prior))
        case "capacity":
            return water.capacity(task.network, demand_for(task, prior))
        case _:
            raise ValueError("该操作不在直接调用清单中")
