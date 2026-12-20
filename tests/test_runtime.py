"""Full LangGraph runs, fault injection and independently checked replay."""

import json

import pytest

from mm_agent import registry, store
from mm_agent.contracts import Budget, ToolResult
from mm_agent.inputs import demo
from mm_agent.runtime import reprice, run
from mm_agent.sandbox import canonical, digest


@pytest.mark.parametrize(
    ("mode", "expected"), [("static", "failed"), ("rules", "infeasible"), ("dynamic", "infeasible")]
)
def test_shortage_and_proof(tmp_path, mode, expected):
    path, state = run(demo("shortage"), root=tmp_path, mode=mode)
    assert state["status"] == expected
    assert "flow" not in state["results"]
    assert "最低费用 0" not in (path / "report.md").read_text(encoding="utf-8")
    assert store.verify(path)[1] == state
    if expected == "infeasible":
        assert state["results"]["capacity"]["values"]["gap"] == 1


def test_tool_outage_uses_alternative(tmp_path):
    tools = []

    def unavailable(tool, *args):
        tools.append(tool)
        if tool == "flow":
            raise RuntimeError("potentially private detail")
        return registry.call(tool, *args)

    path, result = run(demo("water"), root=tmp_path, executor=unavailable)
    assert result["status"] == "completed"
    assert tools == ["flow", "capacity", "alternate"]
    assert result["replans"] == 2
    assert "private detail" not in json.dumps(result)
    assert result["results"]["flow"]["values"]["cost"] == pytest.approx(96)
    assert store.verify(path)[1] == result


def test_no_unverified_cost_or_false_infeasibility(tmp_path):
    def corrupt(name, *args):
        result = registry.call(name, *args)
        if name != "capacity":
            result.values["cost"] = 0
        return result

    path, record = run(demo("water"), root=tmp_path, executor=corrupt)
    assert record["status"] == "failed"
    assert list(record["results"]) == ["capacity"]
    assert record["results"]["capacity"]["status"] == "ok"
    assert len(list((path / "artifacts").glob("rejected-*.json"))) == 2
    assert store.verify(path)[1] == record


@pytest.mark.parametrize(
    ("budget", "expected", "calls"),
    [
        (Budget(calls=1), "paused", 1),
        (Budget(), "failed", 2),
        (Budget(seconds=0.0000001), "paused", 0),
    ],
)
def test_bounded_retry(tmp_path, budget, expected, calls):
    def timeout(*_):
        raise TimeoutError

    path, result = run(demo("water"), root=tmp_path, executor=timeout, budget=budget)
    assert result["status"] == expected and result["calls"] == calls
    assert not store.verify(path)[1]["results"]


def test_replan_cap_and_wrong_tool(tmp_path):
    def bad(*_):
        return ToolResult(tool="rank", status="ok", values={"fake": 42})

    _, state = run(demo("water"), root=tmp_path, executor=bad, budget=Budget(replans=0))
    assert state["status"] == "paused" and state["calls"] == 1
    assert not state["results"]


def test_reprice_preserves_verified_forecast(tmp_path):
    path, before = run(demo("chain"), root=tmp_path)
    invocation = []

    def measured(name, *args):
        invocation.append(name)
        return registry.call(name, *args)

    changed, after = reprice(path, [1, 3, 1, 2, 2, 1, 4], executor=measured, root=tmp_path)
    assert invocation == ["flow"]
    assert before["results"]["forecast"] == after["results"]["forecast"]
    assert before["results"]["flow"]["values"]["cost"] > after["results"]["flow"]["values"]["cost"]
    assert (
        before["results"]["forecast"]["values"]["forecast"]
        == after["results"]["flow"]["values"]["demand"]
    )
    assert changed != path and store.verify(changed)[1]["parent"] == path.name
    assert store.verify(path)[1] == before
    with pytest.raises(ValueError):
        reprice(path, [1, 2], root=tmp_path)


def test_integrity_and_numerical_replay_are_separate(tmp_path):
    path, record = run(demo("water"), root=tmp_path)
    artifact = path / "artifacts/results.json"
    record["results"]["flow"]["values"]["cost"] += 1
    artifact.write_bytes(canonical(record))
    with pytest.raises(ValueError, match="文件已变更"):
        store.verify(path)
    manifest = json.loads((path / "manifest.json").read_bytes())
    manifest["files"]["artifacts/results.json"] = digest(artifact.read_bytes())
    (path / "manifest.json").write_bytes(canonical(manifest))
    with pytest.raises(ValueError, match="费用复算"):
        store.verify(path)


def test_paths():
    for name in ("..", "../runs", "X" * 32, "a" * 31, "z" * 32):
        with pytest.raises(ValueError):
            store.path_for(name)


def test_partial_resume_does_not_repeat_checked_tool(tmp_path, monkeypatch):
    from mm_agent.runtime import resume

    path, first = run(demo("chain"), pause_after="forecast", root=tmp_path)
    assert first["status"] == "checkpoint" and first["calls"] == 1
    assert list(store.verify(path)[1]["results"]) == ["forecast"]
    with pytest.raises(ValueError, match="不接收"):
        resume(path, "invalid")
    before = registry.call
    calls = []

    def guard(tool, *args):
        calls.append(tool)
        return before(tool, *args)

    monkeypatch.setattr(registry, "call", guard)
    _, record = resume(path)
    assert record["status"] == "completed" and record["calls"] == 2 and calls == ["flow"]
    assert record["results"]["forecast"] == first["results"]["forecast"]
    assert store.verify(path)[1] == record


def test_pause_before_sandbox_does_not_imply_consent(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from mm_agent import sandbox
    from mm_agent.runtime import resume

    invoke = Mock()
    monkeypatch.setattr(sandbox, "image_id", lambda: "sha256:" + "0" * 64)
    monkeypatch.setattr(sandbox, "_invoke", invoke)
    path, state = run(demo("fixed"), root=tmp_path, pause_after="capacity")
    assert state["status"] == "checkpoint" and state["review"] is None
    _, state = resume(path)
    assert state["status"] == "approval_required" and not invoke.called
    assert resume(path, None)[1]["status"] == "declined"
    assert not invoke.called
