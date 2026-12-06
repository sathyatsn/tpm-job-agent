from __future__ import annotations

from typer.testing import CliRunner

from tpm_agent.cli import app

runner = CliRunner()


def test_cli_help() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "Autonomous overnight Technical Program Manager" in result.output


def test_cli_status_runs_cleanly(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("TPM_AGENT_DB_PATH", str(tmp_path / "status_test.db"))
    result = runner.invoke(app, ["status"])
    assert result.exit_code == 0
    assert "total_runs" in result.output
