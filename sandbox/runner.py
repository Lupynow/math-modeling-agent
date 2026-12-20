"""Container-only entry point. Receive one job without mounting host paths."""

import io
import json
import sys

if __name__ == "__main__":
    from pathlib import Path

    if not Path("/.dockerenv").is_file() or sys.platform != "linux":
        raise SystemExit("Container-only runner")
    job = json.load(sys.stdin)
    sys.stdin = io.StringIO(json.dumps(job["inputs"]))
    exec(compile(job["code"], "<reviewed-program>", "exec"), {"__name__": "__main__"})
