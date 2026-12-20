import io
import subprocess
from unittest.mock import Mock

import pytest

from mm_agent import sandbox


def test_engine_must_be_local(monkeypatch):
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: None)
    with pytest.raises(sandbox.SandboxError, match="未找到"):
        sandbox.image_id()
    monkeypatch.setattr(sandbox.shutil, "which", lambda _: "docker")
    monkeypatch.setenv("DOCKER_HOST", "tcp://example.invalid:9999")
    with pytest.raises(sandbox.SandboxError, match="本地"):
        sandbox.image_id()
    monkeypatch.setenv("DOCKER_HOST", "unix:///test")
    inspect = Mock(return_value=subprocess.CompletedProcess([], 0, stdout="unrecognized"))
    monkeypatch.setattr(sandbox.subprocess, "run", inspect)
    with pytest.raises(sandbox.SandboxError, match="镜像版本"):
        sandbox.image_id()
    inspect.return_value.stdout = "sha256:" + "a" * 64 + "\n"
    assert sandbox.image_id() == inspect.return_value.stdout.strip()
    assert inspect.call_args.args[0][:3] == ["docker", "--host", "unix:///test"]


def test_only_minimal_inputs_and_restricted_docker_args(monkeypatch):
    monkeypatch.setattr(sandbox, "_local_docker", lambda: ["docker"])

    class Fake:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def wait(self, timeout):
            return 0

        def poll(self):
            return 0

    stub = Fake()
    stub.stdin = Mock()
    stub.stdout = io.BytesIO(b"{}")
    popen = Mock(return_value=stub)
    monkeypatch.setattr(sandbox.subprocess, "Popen", popen)
    job = {
        "inputs": {"approved": 1},
        "code": "# test",
        "image": "sha256:" + "b" * 64,
        "extra": "sensitive",
    }
    assert sandbox._invoke(job) == b"{}"
    assert b"sensitive" not in stub.stdin.write.call_args.args[0]
    args = popen.call_args.args[0]
    for flag in (
        "--network=none",
        "--read-only",
        "--pull=never",
        "--cap-drop=ALL",
        "--memory=512m",
        "--cpus=1",
        "--user=65534:65534",
        "--pids-limit=48",
    ):
        assert flag in args
    assert args[-1] == job["image"]
    assert not any(key in args for key in ("-v", "--mount", "--privileged"))
    stub.stdout = io.BytesIO(b"a" * (sandbox.LIMIT + 1))
    with pytest.raises(sandbox.SandboxError, match="限制"):
        sandbox._invoke(job)
