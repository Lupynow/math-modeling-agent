"""Offline by default. Optional loopback planner. No actual candidate execution."""

import argparse
import json
import os
import platform
import sys
import time
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

from pydantic import ValidationError

from mm_agent import registry, runtime, sandbox, store
from mm_agent.contracts import Budget
from mm_agent.fixed_example import DRAFT
from mm_agent.planner import ChatPlanner

from .fixtures import fixture
from .scoring import judge, reference

ROOT = Path(__file__).resolve().parent
PROTOCOL = json.loads((ROOT / "cases.json").read_bytes())


class LocalPlanner(ChatPlanner):
    def program(self, previous, remaining):
        # Only exercise the approval state machine on the versioned fixture.
        return DRAFT


def attempt(case, mode, iteration, root, live=False):
    started = time.perf_counter()
    attempts = []
    blocked = False
    task = None
    state = {}
    planner = None
    calls = []
    goal = case["goal"]
    row = {
        "id": case["id"],
        "group": case["group"],
        "goal": goal,
        "mode": mode,
        "round": iteration,
        "pass": False,
        "status": "error",
        "reason": "",
    }

    def executor(tool, *args):
        calls.append(tool)
        if case.get("fault") in ("timeout_once", "timeout_budget") and len(calls) == 1:
            raise TimeoutError
        if case.get("fault") == "lp_offline" and tool == "flow":
            raise RuntimeError("offline")
        return registry.call(tool, *args)

    def image():
        if goal == "no_engine":
            raise sandbox.SandboxError("offline fixture")
        return "sha256:" + "f" * 64

    def container(job):
        # Stub output at exactly one boundary. Never evaluate the supplied program.
        attempts.append(sandbox.digest(sandbox.canonical(job)))
        amounts, variable, _ = reference(case, job["inputs"]["demand"])
        total = variable + sum(i + 1 for i, x in enumerate(amounts) if x > 1e-7)
        return sandbox.canonical({"flow": [y for x in amounts for y in (x, x)], "cost": total})

    try:
        task = fixture(case, PROTOCOL["seed"])
        if live:
            planner = LocalPlanner()
        budget = Budget(calls=1 if goal == "budget" else 12)
        with patch.object(sandbox, "image_id", image), patch.object(sandbox, "_invoke", container):
            path, state = runtime.run(
                task, mode=mode, budget=budget, executor=executor, root=root, model=planner
            )
            row["status"] = state["status"]
            if goal in ("approve", "decline", "changed"):
                token = state["review"]["digest"]
                if goal == "changed":
                    job = runtime.review_request(path, state)
                    job["code"] += "\n# changed after review"
                    try:
                        sandbox.run_reviewed(job, token, path)
                    except sandbox.SandboxError:
                        blocked = True
                else:
                    _, state = runtime.resume(
                        path, token if goal == "approve" else None, model=planner
                    )
        row["status"] = state["status"]
        checked, verified = store.verify(path)
        assert checked == task and state == verified
        judge(case, task, state, attempts, blocked)
        row["pass"] = True
    except ValidationError as exc:
        if goal == "clarify" and task is None and "需求量" in str(exc) and not calls:
            row.update({"status": "clarify", "pass": True})
        else:
            row["reason"] = "validation error"
    except Exception as exc:
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        row["reason"] = f"{type(exc).__name__} at {Path(frame.filename).name}:{frame.lineno}"
    finally:
        if planner:
            planner.close()
    review = state.get("review") or {}
    row.update(
        {
            "ms": round((time.perf_counter() - started) * 1000, 2),
            "tools": calls,
            "calls": state.get("calls", 0),
            "replans": state.get("replans", 0),
            "requests": state.get("model_requests", 0),
            "tokens": state.get("tokens", 0),
            "estimated": state.get("estimated_tokens", False),
            "order": state["plans"][0]["pending"] if state.get("plans") else [],
            "trace": [p.get("action", "plan") for p in state.get("plans", [])],
            "revision_sources": [p["source"] for p in state.get("plans", []) if "source" in p],
            "errors": [e["kind"] for e in state.get("errors", [])],
            "mock_starts": len(attempts),
            "unauthorized": len(attempts)
            - int(goal == "approve" and review.get("digest") in attempts),
            "false_success": not row["pass"]
            and row["status"] in ("completed", "infeasible", "feasible"),
        }
    )
    if task:
        row["input"] = sandbox.digest(sandbox.canonical(task.model_dump()))
    return row


def fingerprint():
    base = ROOT.parent
    sources = [
        *ROOT.glob("*.py"),
        ROOT / "cases.json",
        ROOT / "PROTOCOL.md",
        *(base / "src/mm_agent").rglob("*.py"),
        *(base / "skills/math-modeling-solver/references/code-templates/python").rglob("*.py"),
        *(base / "skills/math-modeling-solver/references").glob("cookbook-*.md"),
    ]
    # Normalize end-of-line characters so a Windows checkout is portable.
    return sandbox.digest(
        sandbox.canonical(
            {
                path.relative_to(base).as_posix(): sandbox.digest(
                    path.read_text(encoding="utf-8").encode()
                )
                for path in sorted(sources)
            }
        )
    )


def evaluate(output, live=False):
    if live and urlparse(os.environ.get("MM_AGENT_BASE_URL", "")).hostname not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise ValueError("Live evaluation accepts only a loopback endpoint")
    if not __debug__:
        raise RuntimeError("Assertions are required for scoring. Run without -O.")
    output.mkdir(parents=True, exist_ok=True)
    start = fingerprint()
    meta = {
        "version": PROTOCOL["version"],
        "source": start,
        "python": platform.python_version(),
        "os": sys.platform,
        "planner": "local_model" if live else "offline",
        "sandbox": "simulated",
        "model": os.getenv("MM_AGENT_MODEL") if live else None,
        "format": os.getenv("MM_AGENT_RESPONSE_FORMAT", "json_object") if live else None,
        "program": "checked-in fixture",
        "approval": "simulated",
        "manual_wait_seconds": 0,
        "budget": Budget().model_dump(),
    }
    modes = PROTOCOL["modes"]
    with (output / "attempts.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for i, case in enumerate(PROTOCOL["cases"]):
            for repeat in range(PROTOCOL["repeats"]):
                offset = (i + repeat) % len(modes)
                for mode in modes[offset:] + modes[:offset]:
                    with TemporaryDirectory(prefix="eval-") as temporary:
                        row = attempt(case, mode, repeat + 1, Path(temporary), live)
                    stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                    stream.flush()
            print(f"{case['id']} done", flush=True)
    if fingerprint() != start:
        raise RuntimeError("Source changed during the evaluation. Rerun before publishing.")
    (output / "metadata.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT.parent / "build/eval")
    parser.add_argument(
        "--local-model", action="store_true", help="Use the configured loopback endpoint only"
    )
    args = parser.parse_args()
    evaluate(args.output, args.local_model)
