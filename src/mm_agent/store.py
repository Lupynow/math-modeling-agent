"""Local run directories. Checksums detect accidental changes, not hostile rewriting."""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from .contracts import TaskSpec, ToolResult
from .planner import targets
from .reporting import figures, handoff, render
from .sandbox import canonical, digest
from .validators import check


def save(path: Path, data: bytes):
    temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    temp.write_bytes(data)
    temp.replace(path)


def path_for(run_id: str, root: Path | None = None) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("运行编号格式不正确")
    directory = root or Path(os.getenv("MM_AGENT_HOME", Path.home() / ".mm-agent")) / "runs"
    path = directory.expanduser().resolve() / run_id
    if path.is_symlink():
        raise ValueError("运行目录不允许使用符号链接")
    return path


def initialize(task: TaskSpec, root=None) -> Path:
    folder = path_for(uuid4().hex, root)
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    (folder / "artifacts").mkdir(mode=0o700)
    save(folder / "artifacts" / "input.json", canonical(task.model_dump()))
    return folder


def event(folder: Path, event_name: str, **details):
    entry = {"time": datetime.now(UTC).isoformat(), "event": event_name, **details}
    with (folder / "events.jsonl").open("ab") as stream:
        stream.write(canonical(entry) + b"\n")


def publish(folder: Path, task: TaskSpec, record: dict):
    # Only serialize public run information, not model credentials or live state.
    data = folder / "artifacts"
    save(
        data / "results.json",
        json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False).encode(),
    )
    figures(data, task, record["results"])
    save(folder / "report.md", render(folder.name, task, record).encode())
    save(folder / "paper.md", handoff(folder.name, task, record).encode())
    names = [
        "artifacts/input.json",
        "artifacts/results.json",
        "report.md",
        "paper.md",
        "events.jsonl",
    ]
    names += [f"artifacts/{t}.svg" for t in record["results"]]
    names += [p.name for p in sorted(folder.glob("approval-*.json"))]
    names += [p.name for p in sorted(folder.glob("review-*.json"))]
    names += ["artifacts/" + p.name for p in sorted(data.glob("rejected-*.json"))]
    manifest = {
        "run": folder.name,
        "format": 1,
        "agent": version("math-modeling-agent"),
        "files": {n: digest((folder / n).read_bytes()) for n in names},
    }
    if record["status"] in ("approval_required", "checkpoint"):
        manifest["checkpoint"] = digest((folder / "checkpoints.sqlite").read_bytes())
    save(folder / "manifest.json", canonical(manifest))


def read(folder: Path) -> tuple[TaskSpec, dict]:
    task = TaskSpec.model_validate_json((folder / "artifacts/input.json").read_bytes())
    record = json.loads((folder / "artifacts/results.json").read_text(encoding="utf-8"))
    return task, record


def verify(folder: Path) -> tuple[TaskSpec, dict]:
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("run") != folder.name or manifest.get("format") != 1:
        raise ValueError("运行标识或格式错误")
    needed = {
        "artifacts/input.json",
        "artifacts/results.json",
        "report.md",
        "paper.md",
        "events.jsonl",
    }
    if not needed.issubset(manifest["files"]):
        raise ValueError("运行清单不完整")
    for name, checksum in manifest["files"].items():
        path = (folder / name).resolve()
        if (
            not path.is_relative_to(folder.resolve())
            or not path.is_file()
            or digest(path.read_bytes()) != checksum
        ):
            raise ValueError("文件已变更或缺失：" + name)
    task, record = read(folder)
    if digest(canonical(task.model_dump())) != record["input_digest"]:
        raise ValueError("输入摘要不一致")
    if record.get("review"):
        review = record["review"]
        key = f"review-{review['revision']}.json"
        if manifest["files"].get(key) != review["digest"]:
            raise ValueError("审阅版本不一致")
    prior = {}
    for name, raw in record["results"].items():
        result = ToolResult.model_validate(raw)
        verdict = check(task, result, prior)
        if result.tool != name or not verdict.passed or record["checks"][name] != verdict.checks:
            raise ValueError("未通过数值核验：" + name + " " + verdict.error)
        if f"artifacts/{name}.svg" not in manifest["files"]:
            raise ValueError("缺少图表")
        if name == "fixed":
            token = result.values["approval"]
            receipt = f"approval-{token}.json"
            if receipt not in manifest["files"] or record["review"]["digest"] != token:
                raise ValueError("缺少执行确认记录")
            if json.loads((folder / receipt).read_bytes()) != {
                "run": folder.name,
                "approval": token,
                "revision": record["review"]["revision"],
            }:
                raise ValueError("确认记录不一致")
        prior[name] = result
    if record["status"] in ("completed", "feasible") and not set(targets(task)) <= prior.keys():
        raise ValueError("报告缺少必需结果")
    if record["status"] in ("completed", "feasible") and (
        ("fixed" in prior) != (record["status"] == "feasible")
        or any(r.status != "ok" for r in prior.values())
    ):
        raise ValueError("结论超出核验范围")
    if record["status"] == "infeasible" and (
        "capacity" not in prior or prior["capacity"].status != "infeasible"
    ):
        raise ValueError("缺少无解证明")
    if (folder / "report.md").read_bytes() != render(folder.name, task, record).encode():
        raise ValueError("报告与核验结果不符")
    if (folder / "paper.md").read_bytes() != handoff(folder.name, task, record).encode():
        raise ValueError("写作草稿与核验结果不符")
    return task, record
