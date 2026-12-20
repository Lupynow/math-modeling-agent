"""Opt-in real Docker checks using only versioned fixtures and synthetic data."""

import os

import pytest

from mm_agent import sandbox, store
from mm_agent.inputs import demo
from mm_agent.runtime import resume, run

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(
        os.getenv("MM_AGENT_TEST_DOCKER") != "1", reason="opt in with MM_AGENT_TEST_DOCKER=1"
    ),
]


def test_local_image_approved_original_once(tmp_path):
    # Explicit test opt-in authorizes only the checked-in fixed fixture. No planner.
    path, record = run(demo("fixed"), root=tmp_path)
    assert record["status"] == "approval_required"
    token = record["review"]["digest"]
    _, result = resume(path, token)
    assert result["status"] == "feasible", result["errors"]
    assert result["results"]["fixed"]["values"]["cost"] <= 124.0000001
    with pytest.raises(ValueError):
        resume(path, token)
    assert store.verify(path)[1] == result
    assert len(list(path.glob("approval-*.json"))) == 1


def test_real_image_denial_changed_version_and_missing(tmp_path, monkeypatch):
    path, record = run(demo("fixed"), root=tmp_path)
    assert record["status"] == "approval_required"
    with pytest.raises(ValueError):
        resume(path, "0" * 64)
    assert resume(path, None)[1]["status"] == "declined"
    assert not list(path.glob("approval-*.json"))
    path, state = run(demo("fixed"), root=tmp_path)
    review = path / "review-1.json"
    review.write_bytes(review.read_bytes() + b" ")
    with pytest.raises(ValueError):
        resume(path, state["review"]["digest"])
    assert not list(path.glob("approval-*.json"))
    monkeypatch.setattr(sandbox, "IMAGE", "mm-agent-sandbox:unavailable-for-test")
    path, state = run(demo("fixed"), root=tmp_path)
    assert state["status"] == "blocked" and not list(path.glob("approval-*.json"))


def test_isolation_fixture_and_timeout(tmp_path, monkeypatch):
    net = demo("fixed").network
    image = sandbox.image_id()
    fixture = """import json,os
from pathlib import Path
assert os.getuid()==65534 and not os.access("/",os.W_OK)
assert set(os.listdir("/sys/class/net"))=={"lo"}
assert not Path("/var/run/docker.sock").exists()
assert "MM_AGENT_API_KEY" not in os.environ
print(json.dumps({"flow":[12,6,0,12,6,18,0],"cost":124}))
"""
    job = sandbox.build_request(net, 18, fixture, tmp_path.name, 1, image)
    result = sandbox.run_reviewed(job, sandbox.digest(sandbox.canonical(job)), tmp_path)
    assert result.values["cost"] == 124
    monkeypatch.setattr(sandbox, "TIMEOUT", 3)
    sleeper = sandbox.build_request(net, 18, "import time\ntime.sleep(15)", tmp_path.name, 2, image)
    with pytest.raises(sandbox.SandboxError, match="超时"):
        sandbox.run_reviewed(sleeper, sandbox.digest(sandbox.canonical(sleeper)), tmp_path)
