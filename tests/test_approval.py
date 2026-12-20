"""No test in this module runs code. Only the container I/O boundary is substituted."""

import json
from unittest.mock import Mock

import pytest

from mm_agent import sandbox, store
from mm_agent.inputs import demo
from mm_agent.runtime import resume, review_request, run

IMAGE = "sha256:" + "2" * 64
# Variable charge 96 plus 5 + 9 + 5 + 3 + 6 in fixed fees.
ANSWER = b'{"flow":[12,6,0,12,6,18,0],"cost":124}'


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(sandbox, "image_id", lambda: IMAGE)
    invoke = Mock(return_value=ANSWER)
    monkeypatch.setattr(sandbox, "_invoke", invoke)
    return invoke


def test_approved_once_and_verified_without_execution(tmp_path, engine):
    path, record = run(demo("fixed"), root=tmp_path)
    assert record["status"] == "approval_required" and not engine.called
    job = review_request(path, record)
    token = record["review"]["digest"]
    with pytest.raises(ValueError, match="确认码"):
        resume(path, "not the right version")
    assert not engine.called
    _, result = resume(path, token)
    assert result["status"] == "feasible" and engine.call_count == 1
    assert result["results"]["fixed"]["values"]["cost"] == 124
    with pytest.raises(ValueError, match="等待确认"):
        resume(path, token)
    with pytest.raises(sandbox.SandboxError, match="重复"):
        sandbox.run_reviewed(job, token, path)
    assert store.verify(path)[1] == result and engine.call_count == 1
    assert "未独立证明最优" in (path / "report.md").read_text(encoding="utf-8")


def test_declined_and_infeasible_do_not_run(tmp_path, engine):
    path, _ = run(demo("fixed"), root=tmp_path)
    _, record = resume(path, None)
    assert store.verify(path)[1]["status"] == "declined" and not engine.called
    other, r = run(demo("fixed", 31), root=tmp_path)
    assert r["status"] == "infeasible" and r["review"] is None
    assert not engine.called and not list(other.glob("review-*"))


@pytest.mark.parametrize(
    "key",
    ["code", "image", "inputs", "limits", "run", "revision", "seconds", "dependencies", "output"],
)
def test_approval_bound_to_all_fields(tmp_path, engine, key):
    path, state = run(demo("fixed"), root=tmp_path)
    job = review_request(path, state)
    job[key] = "changed"
    token = state["review"]["digest"]
    with pytest.raises(sandbox.SandboxError, match="确认"):
        sandbox.run_reviewed(job, token, path)
    (path / "review-1.json").write_bytes(json.dumps(job).encode())
    with pytest.raises(ValueError, match="已变更"):
        resume(path, token)
    assert not engine.called


def test_unavailable_and_changed_image(tmp_path, monkeypatch, engine):
    path, state = run(demo("fixed"), root=tmp_path)
    monkeypatch.setattr(sandbox, "image_id", lambda: "sha256:" + "a" * 64)
    assert resume(path, state["review"]["digest"])[1]["status"] == "blocked"
    monkeypatch.setattr(sandbox, "image_id", Mock(side_effect=sandbox.SandboxError("no engine")))
    other, record = run(demo("fixed"), root=tmp_path)
    assert record["status"] == "blocked" and review_request(other, record)["code"]
    assert not engine.called


@pytest.mark.parametrize(
    "answer",
    [
        b"{}",
        b'{"cost":0,"flow":[]}',
        b'{"flow":[12,6,0,12,6,18,0],"cost":96}',
        b'{"flow":[12,6,0,12,6,18,0],"cost":NaN}',
        b'{"flow":[],"cost":0,"extra":1}',
        sandbox.SandboxError("timeout"),
    ],
)
def test_bad_or_unverified_output_never_published(tmp_path, engine, answer):
    if isinstance(answer, Exception):
        engine.side_effect = answer
    else:
        engine.return_value = answer
    path, r = run(demo("fixed"), root=tmp_path)
    _, result = resume(path, r["review"]["digest"])
    assert result["status"] == "failed" and "fixed" not in result["results"]
    assert engine.call_count == 1
    assert store.verify(path)[1] == result


def test_checkpoint_tampering(tmp_path, engine):
    path, state = run(demo("fixed"), root=tmp_path)
    (path / "checkpoints.sqlite").write_bytes(b"changed")
    with pytest.raises(ValueError, match="检查点"):
        resume(path, state["review"]["digest"])
    assert not engine.called
