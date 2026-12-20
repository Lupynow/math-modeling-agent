"""The reports visitors can download must replay without an API key or a checkpoint."""

import json
from pathlib import Path
from shutil import copyfile

import pytest

from evals.report import render
from mm_agent.store import verify

ROOT = Path(__file__).resolve().parents[1]


def test_showcase_is_portable_and_complete():
    showcase = ROOT / "docs/showcase"
    index = (showcase / "README.md").read_text(encoding="utf-8")
    seen = set()
    for manifest in showcase.glob("*/manifest.json"):
        folder = manifest.parent
        assert folder.name in index
        _, state = verify(folder)
        assert state["provider"] == "offline" and state["model_requests"] == 0
        assert not list(folder.rglob("*.sqlite*"))
        files = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
        assert files == set(json.loads(manifest.read_bytes())["files"]) | {"manifest.json"}
        seen.add((state["status"], tuple(state["results"])))
    assert seen == {
        ("completed", ("flow",)),
        ("completed", ("forecast", "flow")),
        ("infeasible", ("capacity",)),
    }


@pytest.mark.parametrize("name", ["results", "model-results"])
def test_regenerate_published_table_from_paired_attempts(tmp_path, name):
    original = ROOT / "evals" / name
    for source in ["metadata.json", "attempts.jsonl"]:
        copyfile(original / source, tmp_path / source)
    render(tmp_path)
    assert (original / "REPORT.md").read_bytes() == (tmp_path / "REPORT.md").read_bytes()

    ledger = tmp_path / "attempts.jsonl"
    rows = ledger.read_bytes().splitlines(keepends=True)
    rows[-1] = rows[0]
    ledger.write_bytes(b"".join(rows))
    with pytest.raises(ValueError, match="缺失或重复"):
        render(tmp_path)
