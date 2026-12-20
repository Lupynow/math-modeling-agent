"""HTTP request and constrained planning tests, never contact an external service."""

import json
from unittest.mock import Mock

import httpx
import pytest
from pydantic import ValidationError

from mm_agent import sandbox
from mm_agent.contracts import Budget, Plan, Step
from mm_agent.inputs import demo
from mm_agent.planner import ChatPlanner, ModelError, context, proposal, schedule
from mm_agent.runtime import resume, run


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setenv("MM_AGENT_MODEL", "mock-model")
    monkeypatch.setenv("MM_AGENT_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("MM_AGENT_API_KEY", "unit-test-key")
    clients = []

    def create(*answers):
        it = iter(answers)

        def handle(request):
            assert request.url.path == "/v1/chat/completions"
            assert request.headers.get("Authorization") == "Bearer unit-test-key"
            answer = next(it)
            if isinstance(answer, Exception):
                raise answer
            return httpx.Response(
                200,
                json={
                    "usage": {"total_tokens": 100},
                    "choices": [{"message": {"content": json.dumps(answer)}}],
                },
            )

        listener = Mock(side_effect=handle)
        client = ChatPlanner(client=httpx.Client(transport=httpx.MockTransport(listener)))
        clients.append(client)
        return client, listener

    yield create
    for client in clients:
        client.close()


def test_valid_topological_sort_and_packaged_context():
    task = demo("chain")
    plan = proposal(task)
    plan.steps.reverse()
    assert schedule(task, plan) == ["forecast", "flow"]
    assert set(context(task)["guides"]) == {"cookbook-statistical.md", "cookbook-network.md"}
    plan.steps[0].after = []
    with pytest.raises(ValueError, match="依赖"):
        schedule(task, plan)
    plan.steps[0].after = ["forecast"]
    plan.steps[1].after = ["flow"]
    with pytest.raises(ValueError, match="循环"):
        schedule(task, plan)
    with pytest.raises(ValidationError):
        Step(tool="shell")
    with pytest.raises(ValidationError):
        Plan(steps=[Step(tool="flow")], reason="bad", approved=True)


@pytest.mark.parametrize(
    "answer",
    [
        {"steps": [{"tool": "fixed"}], "reason": "unauthorized"},
        {"steps": [{"tool": "flow", "params": {"demand": 1}}], "reason": "changed"},
        {"steps": [{"tool": "flow", "after": ["flow"]}], "reason": "cycle"},
        {"steps": [{"tool": "flow"}, {"tool": "flow"}], "reason": "duplicate"},
        {"steps": [{"tool": "rank"}], "reason": "wrong file"},
        {"steps": [{"tool": "flow", "data": "file.txt"}], "reason": "read"},
        httpx.TimeoutException("unit-test-key"),
    ],
)
def test_reject_untrusted_plan(tmp_path, provider, answer):
    client, _ = provider(answer)
    executor = Mock()
    path, state = run(demo("water"), model=client, root=tmp_path, executor=executor)
    assert state["status"] == "failed" and not executor.called
    assert state["model_requests"] == 1
    assert not any(b"unit-test-key" in f.read_bytes() for f in path.rglob("*") if f.is_file())


def test_model_routing_no_data_sent(tmp_path, provider):
    task = demo("shortage")
    task.network.pipes[0].start = "private-well"
    task.network.pipes[1].start = "private-well"
    task.network.source = "private-well"
    planner, requests = provider(
        proposal(task).model_dump(), {"action": "capacity", "reason": "核实上限"}
    )
    path, state = run(task, root=tmp_path, model=planner)
    assert state["status"] == "infeasible" and state["replans"] == 1
    assert state["tokens"] == 200 and state["model_requests"] == 2
    for call in requests.call_args_list:
        assert b"private-well" not in call.args[0].content
        assert b"unit-test-key" not in call.args[0].content
    assert not any(b"unit-test-key" in f.read_bytes() for f in path.rglob("*") if f.is_file())


def test_bad_replan(tmp_path, provider):
    task = demo("shortage")
    planner, _ = provider(
        proposal(task).model_dump(), {"action": "repair", "reason": "generate code"}
    )
    _, state = run(task, root=tmp_path, model=planner)
    assert state["status"] == "failed" and state["review"] is None and state["calls"] == 1


def test_model_budget_prevents_request(tmp_path, provider):
    planner, requests = provider()
    _, state = run(demo("water"), root=tmp_path, model=planner, budget=Budget(tokens=80))
    assert state["status"] == "failed" and not requests.called
    assert "预算" in state["message"]


def test_program_repair_needs_a_new_approval(tmp_path, provider, monkeypatch):
    task = demo("fixed")
    planner, requests = provider(
        proposal(task).model_dump(),
        {"code": "# draft 1"},
        {"action": "repair", "reason": "try again"},
        {"code": "# draft 2"},
    )
    monkeypatch.setattr(sandbox, "image_id", lambda: "sha256:" + "8" * 64)
    invocation = Mock(side_effect=sandbox.SandboxError("timeout"))
    monkeypatch.setattr(sandbox, "_invoke", invocation)
    path, first = run(task, model=planner, root=tmp_path)
    assert not invocation.called and first["status"] == "approval_required"
    old = first["review"]["digest"]
    _, second = resume(path, old, model=planner)
    assert second["status"] == "approval_required" and second["review"]["revision"] == 2
    assert old != second["review"]["digest"] and requests.call_count == 4
    with pytest.raises(ValueError, match="确认码"):
        resume(path, old, model=planner)
    assert resume(path, None)[1]["status"] == "declined"
    assert invocation.call_count == 1


@pytest.mark.parametrize(
    "url",
    ["http://remote.test", "https://name:pw@example.test", "file:///test", "https://x.test?v=2"],
)
def test_bad_model_url(monkeypatch, url):
    monkeypatch.setenv("MM_AGENT_MODEL", "test")
    monkeypatch.setenv("MM_AGENT_BASE_URL", url)
    with pytest.raises(ValueError, match="URL"):
        ChatPlanner()


def test_usage_estimated_on_missing_count(monkeypatch):
    monkeypatch.setenv("MM_AGENT_MODEL", "test")
    monkeypatch.setenv("MM_AGENT_BASE_URL", "http://127.0.0.1:8080/v1")
    task = demo("water")

    def fake(_):
        return httpx.Response(
            200, json={"choices": [{"message": {"content": proposal(task).model_dump_json()}}]}
        )

    client = ChatPlanner(client=httpx.Client(transport=httpx.MockTransport(fake)))
    assert client.plan(task, 24000) == proposal(task) and client.estimated and client.usage > 0
    with pytest.raises(ModelError, match="预算"):
        client.plan(task, 1)
    client.close()


def test_structured_response_is_restricted_to_bound_tools(provider, monkeypatch):
    monkeypatch.setenv("MM_AGENT_RESPONSE_FORMAT", "json_schema")
    task = demo("rank")
    client, listener = provider({"order": "rank", "reason": proposal(task).reason})
    assert client.plan(task, 24000) == proposal(task)
    fmt = json.loads(listener.call_args.args[0].content)["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["schema"]["properties"]["order"]["enum"] == ["rank"]


def test_constrained_order_cannot_bypass_checks(provider, monkeypatch):
    from mm_agent.planner import routes

    monkeypatch.setenv("MM_AGENT_RESPONSE_FORMAT", "json_schema")
    task = demo("chain")
    assert list(routes(task)) == ["forecast > flow", "forecast > capacity > flow"]
    client, _ = provider({"order": "flow > forecast", "reason": "bad order"})
    with pytest.raises(ModelError, match="未经允许"):
        client.plan(task, 24000)
    assert list(routes(demo("fixed"))) == ["capacity > fixed"]


@pytest.mark.parametrize("name,status", [("shortage", "infeasible"), ("water", "failed")])
def test_model_abstention_allows_diagnosis_only(name, status, tmp_path, provider):
    from mm_agent import registry

    task = demo(name)
    client, _ = provider(proposal(task).model_dump(), {"action": "stop", "reason": "中止求解"})

    def executor(tool, *args):
        if tool == "flow":
            raise RuntimeError("solver unavailable")
        return registry.call(tool, *args)

    _, record = run(task, root=tmp_path, model=client, executor=executor)
    assert record["status"] == status and record["calls"] == 2
    assert list(record["results"]) == ["capacity"]
    assert record["plans"][-1]["source"] == "local_check"
