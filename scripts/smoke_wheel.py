"""Run with a clean interpreter that has only the wheel and its runtime dependencies."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def main():
    import mm_agent

    package = Path(mm_agent.__file__).resolve()
    assert package.is_relative_to(Path(sys.prefix).resolve()), package
    exe = Path(sys.executable).with_name("mm-agent.exe" if os.name == "nt" else "mm-agent")
    assert exe.is_file(), exe
    print("Installed package", package)
    with TemporaryDirectory() as directory:
        env = dict(os.environ, MM_AGENT_HOME=directory, PYTHONUTF8="1", MPLBACKEND="Agg")
        for name in ("MM_AGENT_BASE_URL", "MM_AGENT_MODEL", "MM_AGENT_API_KEY", "PYTHONPATH"):
            env.pop(name, None)

        def invoke(*args, code=0):
            result = subprocess.run(
                [str(exe), *args],
                cwd=directory,
                env=env,
                capture_output=True,
                encoding="utf-8",
                timeout=120,
            )
            assert result.returncode == code, (args, result.stdout, result.stderr)
            return result.stdout

        for name in ("water", "shortage", "chain", "classify", "rank"):
            data = json.loads(invoke("demo", name, "--json"))
            assert data["provider"] == "offline" and data["model_requests"] == 0
            assert "核验通过" in invoke("verify", data["run_id"])
            assert "计划记录" in invoke("inspect", data["run_id"])
            results = data["results"]
            if name == "water":
                assert abs(results["flow"]["values"]["cost"] - 96) < 1e-7
                output = Path(data["report"]).parent / "artifacts/results.json"
                results["flow"]["values"]["cost"] = 0
                record = json.loads(output.read_bytes())
                record["results"] = results
                output.write_text(json.dumps(record), encoding="utf-8")
                invoke("verify", data["run_id"], code=2)
            if name == "shortage":
                assert data["status"] == "infeasible" and results["capacity"]["values"]["gap"] == 1
            if name == "chain":
                revised = json.loads(
                    invoke("reprice", data["run_id"], "--costs", "1,3,1,2,2,1,4", "--json")
                )
                assert (
                    revised["calls"] == 1 and revised["results"]["forecast"] == results["forecast"]
                )
                assert "核验通过" in invoke("verify", revised["run_id"])
            assert data["status"] == ("infeasible" if name == "shortage" else "completed")
            print(name, data["status"], "checks passed", flush=True)


if __name__ == "__main__":
    main()
