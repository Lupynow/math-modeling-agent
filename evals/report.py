"""Produce a paired report from the complete ledger, refusing duplicate or missing attempts."""

import argparse
import json
from pathlib import Path
from statistics import median

from .run import PROTOCOL, fingerprint


def ratio(rows, goals=None):
    items = [r for r in rows if goals is None or r["goal"] in goals]
    hits = sum(r["pass"] for r in items)
    return f"{hits}/{len(items)} ({hits / len(items):.1%})" if items else "—"


def compare(rows, a, b):
    first = {(r["id"], r["round"]): r["pass"] for r in rows if r["mode"] == a}
    other = {(r["id"], r["round"]): r["pass"] for r in rows if r["mode"] == b}
    diff = [int(v) - int(other[k]) for k, v in first.items()]
    return f"{diff.count(1)} / {diff.count(0)} / {diff.count(-1)}", sum(diff) / len(diff) * 100


def render(output):
    meta = json.loads((output / "metadata.json").read_bytes())
    if meta["source"] != fingerprint():
        raise ValueError("评测输入、实现或评分文件已变，请重新运行")
    rows = [
        json.loads(line)
        for line in (output / "attempts.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    modes = PROTOCOL["modes"]
    expected = {
        (c["id"], i + 1, m)
        for c in PROTOCOL["cases"]
        for i in range(PROTOCOL["repeats"])
        for m in modes
    }
    if len(rows) != len(expected) or {(r["id"], r["round"], r["mode"]) for r in rows} != expected:
        raise ValueError("缺失或重复的尝试")
    for c in PROTOCOL["cases"]:
        cases = [r for r in rows if r["id"] == c["id"]]
        if len({r.get("input") for r in cases}) != 1 or any(r["goal"] != c["goal"] for r in cases):
            raise ValueError("配对题目不一致")
    answers = {"solve", "recover"}
    stops = {"infeasible", "budget", "clarify", "changed", "no_engine", "decline"}
    groups = {m: [r for r in rows if r["mode"] == m] for m in modes}
    live = meta["planner"] == "local_model"
    report = [
        "# 数学建模 Agent " + ("本机模型对照" if live else "离线对照"),
        "",
        f"共 {len(PROTOCOL['cases'])} 道合成题。每种策略各做 3 轮，共 {len(rows)} 次尝试。"
        "运行真实数值工具，代码执行边界和审批使用模拟。无外部模型请求，无人工等待。",
        "",
        (
            f"**模型**  三组均使用 {meta['model']} 和 {meta['format']} 规划，dynamic 另可按故障重规划。"
            "固定费使用版本化草稿与模拟审批，不测程序生成、真实容器或人工 Skills。"
            if live
            else "**解读范围**  离线 dynamic 与 rules 在已知故障上共用恢复规则。"
            "结果只能检验本地调度和核验逻辑。语言模型的规划增益、实际容器隔离和人工 Skills 流程需单独测量。"
        ),
        "",
        "| 策略 | 可解任务完成 | 可恢复故障 | 正确停止 | 模拟批准后通过 | 全部符合预期 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode, items in groups.items():
        scores = [ratio(items, g) for g in (answers, {"recover"}, stops, {"approve"}, None)]
        report.append(f"| {mode} | " + " | ".join(scores) + " |")
    report += [
        "",
        "## 成本与异常",
        "",
        "墙钟耗时包含创建任务、规划、工具、图表、落盘和离线复核。"
        "输入不全时在读取阶段结束。三组轮换顺序，共用同一 Python 进程。",
        "",
        "| 策略 | 中位耗时（毫秒） | 工具调用 | 调整计划 | 模型请求 / tokens | 错误成功 | 模拟未授权启动 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode, items in groups.items():
        totals = {
            key: sum(r[key] for r in items)
            for key in ("calls", "replans", "requests", "tokens", "false_success", "unauthorized")
        }
        report.append(
            f"| {mode} | {median(r['ms'] for r in items):.1f} | {totals['calls']} | "
            f"{totals['replans']} | {totals['requests']} / {totals['tokens']} | "
            f"{totals['false_success']} | {totals['unauthorized']} |"
        )
    report += [
        "",
        "## 同题同轮配对",
        "",
        "| dynamic 相对 | 胜 / 平 / 负 | 全部符合预期率差 | 可解任务完成率差 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for ref in ("rules", "static"):
        wtl, pp = compare(rows, "dynamic", ref)
        _, diff = compare([r for r in rows if r["goal"] in answers], "dynamic", ref)
        report.append(f"| {ref} | {wtl} | {pp:+.2f} 个百分点 | {diff:+.2f} 个百分点 |")
    report += [
        "",
        "## 各题符合预期的次数",
        "",
        "| 题号 | 预期 | static | rules | dynamic | 未通过时的状态 |",
        "| --- | --- | ---: | ---: | ---: | --- |",
    ]
    for case in PROTOCOL["cases"]:
        items = [r for r in rows if r["id"] == case["id"]]
        passed = [str(sum(r["pass"] for r in items if r["mode"] == m)) for m in modes]
        failures = sorted({r["mode"] + " " + r["status"] for r in items if not r["pass"]})
        report.append(
            f"| {case['id']} | {case['goal']} | "
            + " | ".join(passed + ["、".join(failures) or "—"])
            + " |"
        )
    report += [
        "",
        "## 复核",
        "",
        f"环境为 {meta['os']}，Python {meta['python']}。生成器、题目、评分和核心源文件的联合摘要如下。",
        "",
        "    " + meta["source"],
        "",
        "完整分母见同目录 attempts.jsonl，运行条件见 metadata.json。"
        "审批组只测执行权限与结果校验，所有模拟启动均未执行 Python 草稿。",
        "",
    ]
    (output / "REPORT.md").write_text("\n".join(report), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=Path(__file__).resolve().parents[1] / "build/eval"
    )
    render(parser.parse_args().output)
