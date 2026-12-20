import json
from unittest.mock import Mock

import pytest
from typer.testing import CliRunner

from mm_agent import sandbox
from mm_agent.cli import app
from mm_agent.inputs import sample


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setenv("MM_AGENT_HOME", str(tmp_path))
    monkeypatch.delenv("MM_AGENT_MODEL", raising=False)
    monkeypatch.delenv("MM_AGENT_BASE_URL", raising=False)
    return CliRunner()


def test_json_and_verify(cli):
    result = cli.invoke(app, ["demo", "water", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["results"]["flow"]["values"]["cost"] == 96
    rid = data["run_id"]
    assert "核验通过" in cli.invoke(app, ["verify", rid]).output
    assert "计划记录" in cli.invoke(app, ["inspect", rid]).output


def test_no_assumptions_for_missing_data(cli, tmp_path):
    path = tmp_path / "data.csv"
    path.write_text(sample("pipes"), encoding="utf-8")
    result = cli.invoke(app, ["run", "最低成本", "--data", str(path)])
    assert result.exit_code == 2 and "需求量" in result.output
    assert not (tmp_path / "runs").exists()
    good = cli.invoke(app, ["run", "最低成本", "--data", str(path), "--demand", "18"])
    assert good.exit_code == 0 and "96" in good.output


def test_invalid_provider(cli):
    result = cli.invoke(app, ["demo", "water", "--model"])
    assert result.exit_code == 2 and "MM_AGENT_MODEL" in result.output


def test_prompt_is_not_consent(cli, monkeypatch):
    monkeypatch.setattr(sandbox, "image_id", lambda: "sha256:" + "d" * 64)
    invocation = Mock()
    monkeypatch.setattr(sandbox, "_invoke", invocation)
    result = cli.invoke(app, ["demo", "fixed", "--json"])
    assert result.exit_code == 3
    rid = json.loads(result.stdout)["run_id"]
    result = cli.invoke(app, ["resume", rid], input="yes\n")
    assert result.exit_code == 2 and "确认码不匹配" in result.output
    result = cli.invoke(app, ["resume", rid], input="\n")
    assert result.exit_code == 1 and "用户未授权" in result.output
    assert not invocation.called


def test_unsafe_characters_are_printed_as_text():
    from mm_agent.cli import _safe

    assert _safe("\x1b[2J\n\u202e") == "\\x1b[2J\\n\\u202e"


@pytest.mark.parametrize(
    ("table", "response", "needle"),
    [
        ("pipes", "18\n", "最低费用 96"),
        ("suppliers", ".35,.4,.25\nneg,pos,pos\n", "综合排名第一"),
        ("parts", "class\n", "宏平均 F1"),
    ],
)
def test_constraint_clarification(cli, tmp_path, table, response, needle):
    csv = tmp_path / "sample.csv"
    csv.write_text(sample(table).replace("label", "class"), encoding="utf-8")
    result = cli.invoke(app, ["run", "建模", "--interactive", "--data", str(csv)], input=response)
    assert result.exit_code == 0 and needle in result.output, result.output
