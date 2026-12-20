"""Install fixtures into empty directories. No host tools or user accounts needed."""

import re
from pathlib import Path
from shutil import copytree, ignore_patterns
from tempfile import TemporaryDirectory

import pytest

SKILLS = Path(__file__).resolve().parents[1] / "skills"


@pytest.fixture
def install_root():
    # Keep the installation path short even when TEMP is deep on Windows.
    with TemporaryDirectory(dir=SKILLS.parent, prefix=".skill-") as temp:
        yield Path(temp)


@pytest.mark.parametrize("names", [("solver",), ("paper",), ("solver", "paper")])
def test_skill_installation(install_root, names):
    tmp_path = install_root
    for name in names:
        directory = "math-modeling-" + name
        copytree(SKILLS / directory, tmp_path / directory, ignore=ignore_patterns("__pycache__"))
    for name in names:
        root = tmp_path / ("math-modeling-" + name)
        text = (root / "SKILL.md").read_text(encoding="utf-8")
        assert f"name: math-modeling-{name}" in text
        assert "[PAPER_READY]" in text and "未执行" in text
        for ref in re.findall(r"`(references/[^\x60]*?\.md)`", text):
            assert (root / ref).is_file(), ref
    if "solver" in names:
        solver = tmp_path / "math-modeling-solver"
        guide = solver.parent / "math-modeling-paper/references/literature-review.md"
        assert guide.exists() == ("paper" in names)
        assert "可跳过检索" in (solver / "SKILL.md").read_text(encoding="utf-8")
    if "paper" in names:
        assert "用户自己的材料" in (tmp_path / "math-modeling-paper/SKILL.md").read_text(
            encoding="utf-8"
        )
