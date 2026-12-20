"""Export only verified artifacts from new runs on the three public synthetic fixtures."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from mm_agent import runtime, store
from mm_agent.inputs import demo


def export(output):
    output.mkdir(parents=True, exist_ok=False)
    entries = []
    for name, status in (
        ("water", "completed"),
        ("shortage", "infeasible"),
        ("chain", "completed"),
    ):
        with TemporaryDirectory() as tmp:
            source, state = runtime.run(demo(name), root=Path(tmp))
            if state["status"] != status or state["provider"] != "offline" or state["review"]:
                raise RuntimeError("Unexpected output")
            store.verify(source)
            target = output / source.name
            (target / "artifacts").mkdir(parents=True)
            files = json.loads((source / "manifest.json").read_bytes())["files"]
            allowed = {
                "artifacts/input.json",
                "artifacts/results.json",
                "events.jsonl",
                "report.md",
                "paper.md",
                "artifacts/forecast.svg",
                "artifacts/flow.svg",
                "artifacts/capacity.svg",
            }
            if not set(files) <= allowed:
                raise ValueError("Unexpected artifact")
            for filename in [*files, "manifest.json"]:
                shutil.copyfile(source / filename, target / filename)
            store.verify(target)
            entries.append((name, target.name))
    lines = [
        "# 可复核的运行样例",
        "",
        "这三次运行来自随包合成数据。只保留结果、输入、图表、日志和摘要，省略运行时检查点。"
        "在仓库根目录执行下列命令可直接复算，无需模型或 Docker。",
        "",
        "| 场景 | 报告 | 数值 | 事件 |",
        "| --- | --- | --- | --- |",
    ]
    for name, rid in entries:
        lines.append(
            f"| {name} | [报告]({rid}/report.md) | [原始结果]({rid}/artifacts/results.json) | [日志]({rid}/events.jsonl) |"
        )
    lines += [
        "",
        "~~~sh",
        *[f"mm-agent verify {rid} --runs-dir docs/showcase" for _, rid in entries],
        "~~~",
        "",
    ]
    (output / "README.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(entries)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    export(parser.parse_args().directory)
