"""Small, checkpointed execution graph. Only verified evidence crosses a step boundary."""

from __future__ import annotations

import json
import platform
import time
from importlib.metadata import version
from pathlib import Path
from typing import get_args

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from langsmith import tracing_context

from . import registry, sandbox, store
from .contracts import Budget, Mode, TaskSpec, ToolResult
from .fixed_example import DRAFT
from .planner import TOOLS, ChatPlanner, ModelError, Revision, proposal, schedule, targets
from .validators import check, demand_for


def _initial(task, mode, budget, model):
    if mode not in get_args(Mode):
        raise ValueError("模式应为 static、rules 或 dynamic")
    return {
        "mode": mode,
        "provider": "model" if model else "offline",
        "model": model.model if model else None,
        "prompt_version": "4",
        "policy_version": "2",
        "response_format": model.response_format if model else None,
        "budget": budget.model_dump(),
        "status": "running",
        "message": "",
        "calls": 0,
        "replans": 0,
        "retries": {},
        "model_requests": 0,
        "tokens": 0,
        "estimated_tokens": False,
        "seconds": 0.0,
        "plans": [],
        "decisions": [],
        "queue": [],
        "results": {},
        "checks": {},
        "errors": [],
        "review": None,
        "versions": {
            "python": platform.python_version(),
            **{
                p: version(p)
                for p in (
                    "math-modeling-agent",
                    "numpy",
                    "scipy",
                    "pandas",
                    "statsmodels",
                    "scikit-learn",
                    "langgraph",
                    "langgraph-checkpoint-sqlite",
                )
            },
        },
        "input_digest": sandbox.digest(sandbox.canonical(task.model_dump())),
        "tools": {
            n: TOOLS[n].model_dump()
            for n in targets(task)
            + (
                ["capacity", "alternate"]
                if task.network and not task.network.has_fixed_cost
                else []
            )
        },
    }


def _prior(state):
    return {k: ToolResult.model_validate(v) for k, v in state["results"].items()}


def _finish(state, status, message):
    return {**state, "status": status, "message": message, "next": END}


def _dispatch(state):
    if not state["queue"]:
        if "fixed" in state["results"]:
            return _finish(state, "feasible", "已复算固定费和流量，方案可行。最优性尚未独立证明。")
        return _finish(state, "completed", "已完成全部指定步骤，数值核验通过。")
    node = "draft" if state["queue"][0] == "fixed" else "execute"
    return {**state, "next": node, "status": "running"}


def _record_plan(state, reason, **details):
    state["decisions"] = [*state["decisions"], reason]
    state["plans"] = [
        *state["plans"],
        {
            "version": len(state["plans"]) + 1,
            "reason": reason,
            "pending": list(state["queue"]),
            "checked": list(state["results"]),
            **details,
        },
    ]


class Session:
    """The task, client and callable registry are deliberately outside serialized state."""

    def __init__(self, folder, task, budget, model, executor):
        self.folder = folder
        self.task = task
        self.budget = budget
        self.model = model
        self.executor = executor
        self.started = time.monotonic()
        self.previous_seconds = 0.0

    def _tick(self, state):
        state["seconds"] = self.previous_seconds + time.monotonic() - self.started
        if state["seconds"] >= self.budget.seconds:
            return _finish(state, "paused", "达到活动时间上限，已停止调度。")
        if state["calls"] >= self.budget.calls:
            return _finish(state, "paused", "达到工具调用上限，已停止调度。")
        return None

    def _model_call(self, state, method, *args):
        previous = self.model.usage
        calls = self.model.requests
        try:
            return method(*args, self.budget.tokens - state["tokens"])
        finally:
            state["tokens"] += self.model.usage - previous
            state["model_requests"] += self.model.requests - calls
            state["estimated_tokens"] |= self.model.estimated

    def plan(self, state):
        state = dict(state)
        if stop := self._tick(state):
            return stop
        try:
            plan = (
                self._model_call(state, self.model.plan, self.task)
                if self.model
                else proposal(self.task)
            )
            order = schedule(self.task, plan)
        except (ModelError, ValueError) as exc:
            return _finish(state, "failed", "计划未通过检查。" + str(exc))
        state["queue"] = [name for name in order if name not in state["results"]]
        # Bind all I/O locally. No command, parameter, or filename comes from model output.
        bindings = {}
        for name in order:
            ref = {"forecast": "series", "classify": "samples", "rank": "criteria"}.get(
                name, "network"
            )
            binding = {"input": ref, "output": f"results.{name}.values", "checker": name}
            if ref == "network":
                binding["demand"] = (
                    "network.demand"
                    if self.task.network.demand is not None
                    else "results.forecast.values.forecast"
                )
            bindings[name] = binding
        _record_plan(state, plan.reason, steps=plan.model_dump()["steps"], bindings=bindings)
        store.event(self.folder, "plan", **state["plans"][-1])
        return _dispatch(state)

    def _problem(self, state, tool, kind, detail):
        issue = {"tool": tool, "kind": kind, "detail": detail}
        store.event(self.folder, "failure", **issue)
        return {**state, "errors": [*state["errors"], issue], "next": "revise"}

    def _accept(self, state, tool, result):
        name = "flow" if tool == "alternate" else tool
        if not isinstance(result, ToolResult) or result.tool != name:
            return self._problem(state, tool, "schema", "返回了错误的工具类型")
        if result.status in ("failed", "blocked"):
            return self._problem(state, tool, "solver", result.detail or "工具未完成")
        verdict = check(self.task, result, _prior(state))
        if not verdict.passed:
            try:
                raw = sandbox.canonical(result.model_dump())
                store.save(self.folder / "artifacts" / f"rejected-{state['calls']}.json", raw)
            except (ValueError, TypeError):
                pass
            return self._problem(state, tool, "invalid", verdict.error)
        state["results"] = {**state["results"], name: result.model_dump()}
        state["checks"] = {**state["checks"], name: verdict.checks}
        state["queue"] = state["queue"][1:]
        store.event(self.folder, "checked", tool=tool, status=result.status, checks=verdict.checks)
        if result.status == "infeasible":
            return _finish(
                state, "infeasible", "最大流低于需求，当前约束下无法供足。未给出供水费用。"
            )
        if name == "capacity" and state.pop("diagnosing", False):
            # Capacity suffices. The failed objective still needs its own solution.
            if state.pop("diagnose_only", False):
                return _finish(
                    state, "failed", "已核实容量充足。模型建议停止求解，未获得可信费用。"
                )
            return self._problem(state, "flow", "capacity_ok", "容量充足，主求解器未给出可核验方案")
        if state.get("pause_after") == name and state["queue"]:
            return {
                **state,
                "next": "checkpoint",
                "status": "checkpoint",
                "message": f"已核验 {name}，按要求暂停。恢复后从剩余步骤继续。",
            }
        return _dispatch(state)

    def checkpoint(self, state):
        choice = interrupt({"checked": list(state["results"]), "pending": state["queue"]})
        if choice != "continue":
            return _finish(state, "blocked", "未确认恢复。")
        return _dispatch({**state, "pause_after": None, "message": ""})

    def execute(self, state):
        state = dict(state)
        if stop := self._tick(state):
            return stop
        name = state["queue"][0]
        state["calls"] += 1
        store.event(self.folder, "call", tool=name, number=state["calls"])
        try:
            result = self.executor(name, self.task, _prior(state))
        except TimeoutError:
            return self._problem(state, name, "timeout", "工具调用超时")
        except Exception as exc:
            # Store no arbitrary exception repr (may include local paths or raw data).
            kind = type(exc).__name__
            detail = str(exc)[:240] if isinstance(exc, ValueError) else "工具异常：" + kind
            return self._problem(state, name, "exception", detail)
        return self._accept(state, name, result)

    def _action(self, state, tool, kind):
        if kind == "timeout" and tool != "fixed":
            return Revision(action="retry", reason="调用超时，按通用重试策略重试。")
        if state["mode"] == "static":
            return Revision(action="stop", reason="静态模式不增加步骤。")
        if state["mode"] == "dynamic" and self.model:
            return self._model_call(state, self.model.revise, tool, kind, list(state["results"]))
        if tool == "flow":
            if "capacity" in state["results"]:
                return Revision(
                    action="alternate", reason="容量已核实，切换至最短增广路求解相同费用目标。"
                )
            return Revision(action="capacity", reason="最低费用未求出，先在独立管网上核实最大流。")
        if tool == "fixed" and self.model:
            return Revision(action="repair", reason="生成修订版，需重新审阅与确认。")
        return Revision(action="stop", reason="没有适用于此错误的已注册替代工具。")

    def revise(self, state):
        state = dict(state)
        if stop := self._tick(state):
            return stop
        issue = state["errors"][-1]
        tool, kind = issue["tool"], issue["kind"]
        if state["replans"] >= self.budget.replans and kind != "timeout":
            return _finish(state, "paused", "达到重规划上限。")
        try:
            change = self._action(state, tool, kind)
        except ModelError as exc:
            return _finish(state, "failed", str(exc))
        source = (
            "model" if self.model and state["mode"] == "dynamic" and kind != "timeout" else "rules"
        )
        # An abstention ends optimization. Independently account for feasibility
        # using the original inputs, unless the tool or time budget forbids it.
        if (
            source == "model"
            and change.action == "stop"
            and tool == "flow"
            and "capacity" not in state["results"]
        ):
            store.event(self.folder, "abstention", tool=tool, reason=change.reason)
            state["diagnose_only"] = True
            source = "local_check"
            change = Revision(
                action="capacity",
                reason="模型建议停止求解。仅使用本地最大流工具核对容量，不继续尝试费用求解。",
            )
        action = change.action
        if action == "stop":
            return _finish(state, "failed", issue["detail"] + "。" + change.reason)
        if action == "retry" and tool != "fixed" and kind == "timeout":
            n = state["retries"].get(tool, 0)
            if n >= self.budget.retries:
                return _finish(state, "failed", "达到重试上限。" + issue["detail"])
            state["retries"] = {**state["retries"], tool: n + 1}
        elif action == "capacity" and tool == "flow" and "capacity" not in state["results"]:
            # Keep flow pending until we have a certificate or valid cost.
            state["queue"] = ["capacity", *[n for n in state["queue"] if n != "capacity"]]
            state["diagnosing"] = True
        elif action == "alternate" and tool == "flow" and "capacity" in state["results"]:
            state["queue"] = ["alternate", *state["queue"][1:]]
        elif action == "repair" and tool == "fixed" and self.model:
            if len([e for e in state["errors"] if e["tool"] == "fixed"]) > self.budget.retries:
                return _finish(state, "failed", "达到代码修订上限。")
        else:
            return _finish(state, "failed", "拒绝不满足约束或重复的重规划操作。")
        if action != "retry":
            state["replans"] += 1
        _record_plan(state, change.reason, action=action, trigger=kind, source=source)
        store.event(self.folder, "revision", **state["plans"][-1])
        return _dispatch(state)

    def draft(self, state):
        state = dict(state)
        if stop := self._tick(state):
            return stop
        if not self.task.network.has_fixed_cost:
            return _finish(state, "blocked", "现有工具可直接求解，无需代码。")
        previous = state["review"]
        old = review_request(self.folder, state)["code"] if previous else ""
        try:
            code = self._model_call(state, self.model.program, old) if self.model else DRAFT
        except ModelError as exc:
            return _finish(state, "failed", str(exc))
        if old == code:
            return _finish(state, "failed", "修订版没有变化，不会重复执行。")
        revision = previous["revision"] + 1 if previous else 1
        problem = ""
        try:
            image = sandbox.image_id()
        except sandbox.SandboxError as exc:
            image = ""
            problem = str(exc)
        job = sandbox.build_request(
            self.task.network,
            demand_for(self.task, _prior(state)),
            code,
            self.folder.name,
            revision,
            image,
        )
        raw = sandbox.canonical(job)
        state["review"] = {"revision": revision, "digest": sandbox.digest(raw)}
        store.save(self.folder / f"review-{revision}.json", raw)
        store.event(self.folder, "draft", **state["review"], available=bool(image))
        if problem:
            return _finish(state, "blocked", problem + "。已保留草稿，未执行。")
        return {
            **state,
            "next": "review",
            "status": "approval_required",
            "message": "待确认本版程序、输入和运行环境。尚未执行。",
        }

    def review(self, state):
        # This node restarts on resume. No external action before or during interruption.
        choice = interrupt(state["review"])
        if choice == "decline":
            return _finish(state, "declined", "用户未授权本次执行。")
        if choice != state["review"]["digest"]:
            return _finish(state, "blocked", "版本或确认码不一致。")
        return {**state, "next": "launch", "status": "running", "approval": choice}

    def launch(self, state):
        state = dict(state)
        if stop := self._tick(state):
            return stop
        job = review_request(self.folder, state)
        token = state.pop("approval")
        expected = sandbox.build_request(
            self.task.network,
            demand_for(self.task, _prior(state)),
            job["code"],
            self.folder.name,
            state["review"]["revision"],
            job["image"],
        )
        if job != expected or token != state["review"]["digest"]:
            return _finish(state, "blocked", "运行内容已改变，拒绝执行。")
        state["calls"] += 1
        store.event(self.folder, "call", tool="fixed", number=state["calls"], digest=token)
        try:
            result = sandbox.run_reviewed(job, token, self.folder)
        except sandbox.SandboxError as exc:
            if not (self.folder / f"approval-{token}.json").is_file():
                return _finish(state, "blocked", str(exc))
            return self._problem(state, "fixed", "sandbox", str(exc))
        return self._accept(state, "fixed", result)

    def invoke(self, state, decision=None):
        config = {"configurable": {"thread_id": self.folder.name}, "recursion_limit": 150}
        self.previous_seconds = state["seconds"]
        self.started = time.monotonic()
        graph = StateGraph(dict)
        graph.add_edge(START, "plan")
        for node in ("plan", "execute", "revise", "draft", "review", "launch", "checkpoint"):
            graph.add_node(node, getattr(self, node))
            graph.add_conditional_edges(node, lambda s: s["next"])
        db = self.folder / "checkpoints.sqlite"
        with tracing_context(enabled=False), SqliteSaver.from_conn_string(str(db)) as saver:
            app = graph.compile(checkpointer=saver)
            if decision is not None:
                snapshot = app.get_state(config)
                saved = snapshot.values
                if (
                    snapshot.next
                    != (("checkpoint",) if state["status"] == "checkpoint" else ("review",))
                    or not saved
                    or saved.get("review") != state["review"]
                    or saved["input_digest"] != state["input_digest"]
                    or saved["results"] != state["results"]
                ):
                    raise ValueError("检查点与当前任务不一致")
                payload = Command(resume=decision)
            else:
                payload = state
            app.invoke(payload, config)
            result = dict(app.get_state(config).values)
        result["seconds"] = self.previous_seconds + time.monotonic() - self.started
        if result["seconds"] > self.budget.seconds and result["status"] in (
            "completed",
            "feasible",
            "infeasible",
        ):
            result = _finish(result, "paused", "活动时间已超限，已保留通过核验的中间结果。")
        result.pop("next", None)
        result.pop("approval", None)
        # LangGraph may annotate a root dict with its internal interrupt objects.
        result.pop("__interrupt__", None)
        store.event(
            self.folder,
            "status",
            status=result["status"],
            calls=result["calls"],
            requests=result["model_requests"],
            seconds=result["seconds"],
        )
        store.publish(self.folder, self.task, result)
        return self.folder, result


def review_request(folder: Path, state: dict) -> dict:
    review = state.get("review")
    if not review or type(review["revision"]) is not int:
        raise ValueError("没有待审阅的程序")
    raw = (folder / f"review-{review['revision']}.json").read_bytes()
    if sandbox.digest(raw) != review["digest"]:
        raise ValueError("待审阅的版本已变更")
    return json.loads(raw)


def run(
    task: TaskSpec,
    *,
    mode: Mode = "dynamic",
    budget: Budget | None = None,
    model: ChatPlanner | None = None,
    root: Path | None = None,
    executor=registry.call,
    pause_after: str | None = None,
):
    task = TaskSpec.model_validate(task.model_dump())
    budget = budget or Budget()
    state = _initial(task, mode, budget, model)
    if pause_after and pause_after not in targets(task):
        raise ValueError("暂停点必须是当前任务的工具名")
    state["pause_after"] = pause_after
    folder = store.initialize(task, root)
    store.event(
        folder, "created", mode=mode, provider=state["provider"], input=state["input_digest"]
    )
    return Session(folder, task, budget, model, executor).invoke(state)


def resume(folder: Path, approval: str | None = None, *, model: ChatPlanner | None = None):
    task, state = store.verify(folder)
    if state["status"] == "checkpoint":
        if approval is not None:
            raise ValueError("普通检查点不接收执行确认")
        decision = "continue"
    elif state["status"] == "approval_required":
        review_request(folder, state)
        if approval is not None and approval != state["review"]["digest"]:
            raise ValueError("确认码与待执行版本不符")
        decision = approval or "decline"
    else:
        raise ValueError("当前任务没有等待确认的步骤")
    if model and model.model != state["model"]:
        raise ValueError("模型与原运行不一致")
    if decision != "decline" and state["provider"] == "model" and model is None:
        raise ValueError("恢复原模型任务需要显式指定 --model")
    db = folder / "checkpoints.sqlite"
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if not db.is_file() or manifest.get("checkpoint") != sandbox.digest(db.read_bytes()):
        raise ValueError("本地检查点不存在或已改变，无法恢复")
    budget = Budget.model_validate(state["budget"])
    lock = folder / ".resuming"
    try:
        lock.touch(exist_ok=False)
    except FileExistsError as exc:
        raise ValueError("有其他恢复进程或上次执行中断，请核对授权记录") from exc
    try:
        return Session(folder, task, budget, model, registry.call).invoke(state, decision)
    finally:
        lock.unlink(missing_ok=True)


def reprice(folder: Path, prices: list[float], *, root: Path | None = None, executor=registry.call):
    """Reuse a verified forecast, keeping all constraints and pipeline inputs immutable."""
    original, record = store.verify(folder)
    if (
        not original.network
        or original.network.demand is not None
        or "forecast" not in record["results"]
    ):
        raise ValueError("仅适用于已有核验预测的组合管网任务")
    data = original.model_dump()
    for pipe, price in zip(data["network"]["pipes"], prices, strict=True):
        pipe["cost"] = price
    task = TaskSpec.model_validate(data)
    budget = Budget.model_validate(record["budget"])
    state = _initial(task, record["mode"], budget, None)
    state["results"]["forecast"] = record["results"]["forecast"]
    state["checks"]["forecast"] = record["checks"]["forecast"]
    state["parent"] = folder.name
    state["decisions"] = ["仅更新管道单位费用。复用运行 " + folder.name + " 已核验的预测。"]
    new = store.initialize(task, root)
    store.event(new, "reuse", parent=folder.name, tool="forecast", input=state["input_digest"])
    return Session(new, task, budget, None, executor).invoke(state)
