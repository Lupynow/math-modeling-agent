"""Local CLI. The review prompt has no default authorization."""

from __future__ import annotations

import csv
import difflib
import json
import sqlite3
import sys
import unicodedata
from contextlib import contextmanager
from functools import wraps
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from . import inputs, runtime, store
from .contracts import Budget, ToolResult
from .planner import ChatPlanner, context
from .reporting import STATUS, summary

app = typer.Typer(
    no_args_is_help=True,
    pretty_exceptions_enable=False,
    help="本地数学建模 Agent · 试运行 mm-agent demo chain",
)
JsonOutput = Annotated[bool, typer.Option("--json", help="将运行摘要写入标准输出")]
UseModel = Annotated[bool, typer.Option("--model", help="发送任务说明和工具摘要到已配置的模型服务")]
ModeFlag = Annotated[str, typer.Option("--mode", help="static / rules / dynamic")]


def _safe(value):
    return "".join(
        c if unicodedata.category(c)[0] != "C" and c not in "\u2028\u2029" else ascii(c)[1:-1]
        for c in str(value)
    )


def _guarded(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ValidationError as exc:
            msg = "，".join(error["msg"] for error in exc.errors(include_input=False)[:3])
        except (OSError, ValueError, csv.Error, sqlite3.Error) as exc:
            msg = str(exc)
        except (KeyError, TypeError, IndexError, AttributeError) as exc:
            msg = "任务记录格式错误。" + type(exc).__name__
        typer.echo("无法继续。" + _safe(msg), err=True)
        raise typer.Exit(2)

    return wrapped


@contextmanager
def _provider(enabled, task):
    if not enabled:
        yield None
        return
    try:
        client = ChatPlanner()
    except ImportError as exc:
        raise ValueError("请安装 model 可选依赖。") from exc
    try:
        payload = context(task)
        typer.echo("将连接 " + _safe(client.url) + "，模型 " + _safe(client.model), err=True)
        typer.echo(
            "将发送任务说明、工具及依赖摘要和指南片段。失败时仅追加错误类别和步骤名，修订时附上一版程序。原始 CSV 留在本机。",
            err=True,
        )
        typer.echo("任务说明：" + _safe(task.prompt), err=True)
        typer.echo("指南：" + ", ".join(payload["guides"]), err=True)
        yield client
    finally:
        client.close()


def _print_record(folder, state, as_json, *, show_plan=False):
    if as_json:
        typer.echo(
            json.dumps(
                {"run_id": folder.name, "report": str(folder / "report.md"), **state},
                ensure_ascii=False,
                allow_nan=False,
            )
        )
        return
    typer.echo(
        f"{STATUS[state['status']]}  ·  {folder.name}  ·  {state['provider']} / {state['mode']}"
    )
    typer.echo(_safe(state["message"]))
    for raw in state["results"].values():
        item = ToolResult.model_validate(raw)
        typer.echo(f"  {item.tool:<10}  " + _safe(summary(item)))
    if show_plan:
        for i, reason in enumerate(state["decisions"], start=1):
            typer.echo(f"  计划记录 {i}  " + _safe(reason))
        for err in state["errors"]:
            typer.echo("  " + _safe(f"{err['tool']} / {err['kind']}  {err['detail']}"))
    typer.echo(
        f"工具 {state['calls']} 次  ·  调整计划 {state['replans']} 次  ·  模型 {state['model_requests']} 次"
    )
    typer.echo("报告  " + _safe(folder / "report.md"))
    if state.get("review"):
        typer.echo(f"审阅  mm-agent inspect {folder.name}")
    if state["status"] in ("approval_required", "checkpoint"):
        suffix = " --model" if state["provider"] == "model" else ""
        typer.echo(f"恢复  mm-agent resume {folder.name}{suffix}")


def _outcome(outcome, as_json):
    folder, state = outcome
    _print_record(folder, state, as_json)
    if state["status"] not in ("completed", "infeasible", "feasible"):
        raise typer.Exit(3 if state["status"] in ("approval_required", "checkpoint") else 1)


def _show_review(folder, state):
    job = runtime.review_request(folder, state)
    metadata = {k: v for k, v in job.items() if k != "code"}
    typer.echo("审阅参数（JSON，含完整输入、镜像与资源限制）")
    typer.echo(json.dumps(metadata, ensure_ascii=True, indent=2))
    typer.echo("镜像预装 Python 3.12、NumPy 2.2.6、SciPy 1.15.3。只接收 JSON 对象 flow 和 cost。")
    if job["revision"] > 1:
        previous = json.loads((folder / f"review-{job['revision'] - 1}.json").read_bytes())
        typer.echo("相对上一版的代码变化")
        for line in difflib.unified_diff(
            previous["code"].split("\n"), job["code"].split("\n"), lineterm=""
        ):
            typer.echo("  | " + _safe(line))
    typer.echo("完整候选程序（控制字符转义，行号不属于程序）")
    for i, line in enumerate(job["code"].split("\n"), start=1):
        typer.echo(f"{i:4} | " + _safe(line))
    typer.echo("本版 SHA-256  " + state["review"]["digest"])


@app.command()
@_guarded
def demo(
    name: str,
    mode: ModeFlag = "dynamic",
    model: UseModel = False,
    as_json: JsonOutput = False,
    demand: float | None = typer.Option(None, help="覆盖 water、shortage 或 fixed 的需求"),
    pause_after: str | None = None,
):
    """运行内置场景 water / shortage / forecast / classify / rank / chain / fixed。"""
    if demand is not None and name not in ("water", "shortage", "fixed"):
        raise ValueError("此示例无需指定固定需求量")
    task = inputs.demo(name, demand)
    with _provider(model, task) as provider:
        _outcome(runtime.run(task, mode=mode, model=provider, pause_after=pause_after), as_json)


def _parts(text, fn=str):
    return [fn(x.strip()) for x in text.split(",")] if text is not None else None


@app.command()
@_guarded
def run(
    prompt: str,
    data: Annotated[list[Path], typer.Option("--data", help="输入 CSV，可多次提供")],
    mode: ModeFlag = "dynamic",
    model: UseModel = False,
    as_json: JsonOutput = False,
    demand: float | None = None,
    source: str = "0",
    sink: str = "4",
    target: str = "label",
    weights: str | None = None,
    directions: str | None = None,
    max_calls: int = 12,
    max_seconds: float = 180.0,
    max_tokens: int = 24000,
    max_replans: int = 3,
    pause_after: str | None = None,
    interactive: bool | None = typer.Option(
        None, "--interactive/--no-interactive", help="缺少关键参数时在终端询问"
    ),
):
    """按表头绑定工具与输入，使用 --model 启用自然语言规划。"""
    args = dict(
        demand=demand,
        source=source,
        sink=sink,
        target=target,
        weights=_parts(weights, float),
        directions=_parts(directions),
    )
    asked = set()
    while True:
        try:
            task = inputs.from_paths(data, prompt, **args)
            break
        except inputs.MissingInput as exc:
            if (
                as_json
                or not (interactive if interactive is not None else sys.stdin.isatty())
                or exc.field in asked
            ):
                raise
            asked.add(exc.field)
            typer.echo(_safe(exc), err=True)
            label, convert = {
                "demand": ("需求量", float),
                "target": ("标签列名", str),
                "weights": ("权重（用逗号分隔，合计为 1）", lambda s: _parts(s, float)),
                "directions": ("指标方向（pos 或 neg，用逗号分隔）", _parts),
            }[exc.field]
            args[exc.field] = convert(typer.prompt(label, err=True))
    budget = Budget(calls=max_calls, seconds=max_seconds, tokens=max_tokens, replans=max_replans)
    with _provider(model, task) as provider:
        _outcome(
            runtime.run(task, mode=mode, model=provider, budget=budget, pause_after=pause_after),
            as_json,
        )


@app.command()
@_guarded
def inspect(run_id: str, as_json: JsonOutput = False):
    """查看结果、修订原因、错误及待审程序。"""
    folder = store.path_for(run_id)
    _, record = store.verify(folder)
    _print_record(folder, record, as_json, show_plan=True)
    if not as_json and record.get("review"):
        _show_review(folder, record)


@app.command()
@_guarded
def verify(
    run_id: str, runs_dir: Path | None = typer.Option(None, help="指定公开样例或已归档记录的父目录")
):
    """只读复核清单、报告和数值证据，不发起网络或代码调用。"""
    _, record = store.verify(store.path_for(run_id, runs_dir))
    typer.echo(
        f"核验通过  {run_id}  ·  {STATUS[record['status']]}  ·  {len(record['results'])} 个已核验步骤"
    )


@app.command()
@_guarded
def resume(run_id: str, model: UseModel = False):
    """展示本次完整执行请求。需手动输入对应摘要才会启动容器。"""
    folder = store.path_for(run_id)
    task, record = store.verify(folder)
    if record["status"] == "checkpoint":
        with _provider(model, task) as provider:
            _outcome(runtime.resume(folder, model=provider), False)
        return
    if record["status"] != "approval_required":
        raise ValueError("当前任务没有等待确认的步骤")
    _show_review(folder, record)
    typer.echo("请检查完整内容。容器隔离有局限，只运行你信任的代码。")
    answer = typer.prompt(
        "若同意本次执行，请输入上方完整 SHA-256。输入 no 拒绝", default="no", show_default=True
    )
    if answer.lower() == "no":
        _outcome(runtime.resume(folder, None), False)
    elif answer != record["review"]["digest"]:
        raise ValueError("确认码不匹配，未执行")
    else:
        with _provider(model, task) as provider:
            _outcome(runtime.resume(folder, answer, model=provider), False)


@app.command()
@_guarded
def reprice(
    run_id: str,
    costs: Annotated[str, typer.Option("--costs", help="按原管网的行序用逗号分隔")],
    as_json: JsonOutput = False,
):
    """保留已核验的预测，仅更新单位费用并在新运行中求解。"""
    _outcome(runtime.reprice(store.path_for(run_id), _parts(costs, float)), as_json)
