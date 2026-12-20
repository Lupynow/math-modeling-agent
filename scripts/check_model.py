"""Opt-in live smoke test on synthetic public demos. No code-generation or approval step."""

import argparse
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse

from mm_agent import runtime, store
from mm_agent.inputs import demo
from mm_agent.planner import ChatPlanner


def check(output):
    if urlparse(os.environ.get("MM_AGENT_BASE_URL", "")).hostname not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        raise ValueError("This script is for loopback model servers only")
    rows = []
    for name in ("water", "shortage", "chain", "rank", "classify"):
        planner = ChatPlanner()
        start = time.perf_counter()
        try:
            with TemporaryDirectory() as temp:
                folder, state = runtime.run(demo(name), model=planner, root=Path(temp))
                _, record = store.verify(folder)
                ok = record["status"] == ("infeasible" if name == "shortage" else "completed")
                row = {
                    "case": name,
                    "model": state["model"],
                    "format": state["response_format"],
                    "prompt_version": state["prompt_version"],
                    "policy_version": state["policy_version"],
                    "revision_sources": [p["source"] for p in state["plans"] if "source" in p],
                    "errors": [e["kind"] for e in state["errors"]],
                    "status": state["status"],
                    "decision": state["plans"][-1].get("action") if state["plans"] else None,
                    "expected": ok,
                    "requests": state["model_requests"],
                    "tokens": state["tokens"],
                    "estimated": state["estimated_tokens"],
                    "tools": list(state["results"]),
                    "plan": [x["pending"] for x in state["plans"]],
                    "elapsed_seconds": round(time.perf_counter() - start, 3),
                }
                rows.append(row)
                print(json.dumps(row), flush=True)
        finally:
            planner.close()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8", newline="\n")
    if not all(r["expected"] for r in rows):
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/local-model.json"))
    check(parser.parse_args().output)
