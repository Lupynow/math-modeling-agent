"""Explicitly approved code runs in a disposable local container only."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from threading import Thread
from uuid import uuid4

from .contracts import Network, ToolResult

IMAGE = "mm-agent-sandbox:0.1"
LIMIT = 65536
POLICY = [
    "--pull=never",
    "--network=none",
    "--read-only",
    "--user=65534:65534",
    "--cap-drop=ALL",
    "--security-opt=no-new-privileges=true",
    "--pids-limit=48",
    "--cpus=1",
    "--memory=512m",
    "--memory-swap=512m",
    "--log-driver=none",
    "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=32m",
    "-e",
    "OPENBLAS_NUM_THREADS=1",
    "-e",
    "OMP_NUM_THREADS=1",
]
TIMEOUT = 25
DEPENDENCIES = {"python": "3.12", "numpy": "2.2.6", "scipy": "1.15.3"}
OUTPUT = {"flow": "number[] in pipe order", "cost": "number", "max_bytes": LIMIT}


def canonical(obj) -> bytes:
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SandboxError(Exception):
    pass


def _local_docker():
    exe = shutil.which("docker")
    if not exe:
        raise SandboxError("未找到 Docker，生成的程序未执行")
    host = os.getenv("DOCKER_HOST")
    if not host:
        host = (
            "npipe:////./pipe/docker_engine" if os.name == "nt" else "unix:///var/run/docker.sock"
        )
    if not host.startswith(("unix:///", "npipe:////./pipe/")):
        raise SandboxError("仅支持本地 Docker 引擎")
    return [exe, "--host", host]


def image_id():
    try:
        result = subprocess.run(
            [*_local_docker(), "image", "inspect", "--format", "{{.Id}}", IMAGE],
            text=True,
            capture_output=True,
            timeout=8,
            check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SandboxError("Docker 不可用或尚未构建专用镜像") from exc
    image = result.stdout.strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise SandboxError("无法识别镜像版本")
    return image


def build_request(
    network: Network, demand: float, code: str, run_id: str, revision: int, image: str
) -> dict:
    inputs = network.model_dump()
    inputs["demand"] = demand
    return {
        "run": run_id,
        "revision": revision,
        "image": image,
        "inputs": inputs,
        "code": code,
        "limits": list(POLICY),
        "seconds": TIMEOUT,
        "dependencies": dict(DEPENDENCIES),
        "output": dict(OUTPUT),
    }


def _invoke(job: dict) -> bytes:
    docker = _local_docker()
    name = "mm-job-" + uuid4().hex
    args = [*docker, "run", "--rm", "--name", name, "-i", *POLICY, job["image"]]
    payload = canonical({"inputs": job["inputs"], "code": job["code"]})
    data = bytearray()
    with subprocess.Popen(
        args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as process:

        def exchange():
            try:
                process.stdin.write(payload)
                process.stdin.close()
                data.extend(process.stdout.read(LIMIT + 1))
            except (OSError, ValueError):
                return

        pipe = Thread(target=exchange, daemon=True)
        pipe.start()
        try:
            pipe.join(TIMEOUT)
            if pipe.is_alive() or len(data) > LIMIT:
                raise SandboxError("沙箱超时或输出超过限制")
            if process.wait(timeout=2) != 0:
                raise SandboxError("沙箱程序未成功退出")
        finally:
            if process.poll() is None:
                process.kill()
                subprocess.run(
                    [*docker, "rm", "-f", name],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                    check=False,
                )
                pipe.join(2)
    return bytes(data)


def run_reviewed(job: dict, approval: str, folder: Path) -> ToolResult:
    """The approval covers code, exact inputs, immutable image, limits, run and attempt."""
    token = digest(canonical(job))
    if not approval or approval != token or folder.name != job["run"]:
        raise SandboxError("执行确认与本次版本不匹配")
    if (
        job["limits"] != POLICY
        or job["seconds"] != TIMEOUT
        or job["image"] != image_id()
        or job["dependencies"] != DEPENDENCIES
        or job["output"] != OUTPUT
    ):
        raise SandboxError("执行环境已变更，需重新确认")
    # Exclusive create guards re-entry after process or checkpoint failure.
    try:
        with (folder / ("approval-" + token + ".json")).open("x", encoding="utf-8") as receipt:
            json.dump({"approval": token, "run": folder.name, "revision": job["revision"]}, receipt)
    except FileExistsError as exc:
        raise SandboxError("本次授权已使用，拒绝重复启动") from exc
    try:
        output = json.loads(_invoke(job))
        if not isinstance(output, dict) or set(output) != {"flow", "cost"}:
            raise ValueError
        flows = output["flow"]
        if not isinstance(flows, list) or len(flows) != len(job["inputs"]["pipes"]):
            raise ValueError
        if not all(type(x) in (int, float) and math.isfinite(x) for x in [*flows, output["cost"]]):
            raise ValueError
    except (
        ValueError,
        TypeError,
        RecursionError,
        OverflowError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        raise SandboxError("沙箱未返回有效的流量及费用") from exc
    return ToolResult(
        tool="fixed",
        status="ok",
        values={
            "flow": flows,
            "cost": output["cost"],
            "demand": job["inputs"]["demand"],
            "unit": job["inputs"]["unit"],
            "approval": token,
        },
    )
