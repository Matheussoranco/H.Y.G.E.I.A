"""CLI smoke tests — every command must run without blowing up.

These caught two failures the unit tests could not: commands crashing while
printing non-ASCII on a legacy Windows codepage, and a medication added through
the CLI reporting a month of retroactive missed doses.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from hygeia.__main__ import app

runner = CliRunner()


def _run(*args: str):
    return runner.invoke(app, list(args))


def test_help_lists_the_commands():
    result = _run("--help")
    assert result.exit_code == 0
    for command in ("import", "ask", "today", "shop", "meds", "privacy", "scope"):
        assert command in result.output


def test_version_matches_the_package():
    """`--version` must report the same string the package declares.

    Three places carry the version — ``pyproject.toml``, ``hygeia.__version__``
    and this flag. The flag is the one a user actually reads, so it is the one
    worth pinning to the source of truth.
    """
    from hygeia import __version__

    result = _run("--version")
    assert result.exit_code == 0
    assert __version__ in result.output


def test_pyproject_version_matches_the_package():
    """A release with three disagreeing version strings is a broken release.

    Parsed with a regex rather than ``tomllib`` because that is 3.11+ and this
    package supports 3.10 — a test that silently skips on the oldest supported
    interpreter is not a test.
    """
    import re

    from hygeia import __version__

    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    if not pyproject.exists():  # running against an installed wheel, not the repo
        pytest.skip("pyproject.toml not present")
    match = re.search(
        r'^version\s*=\s*"([^"]+)"', pyproject.read_text(encoding="utf-8"), re.MULTILINE
    )
    assert match is not None, "no version declared in pyproject.toml"
    assert match.group(1) == __version__


def test_info_runs_on_an_empty_vault(vault):
    result = _run("info")
    assert result.exit_code == 0
    assert "H.Y.G.E.I.A." in result.output


def test_scope_prints_the_rules(vault):
    result = _run("scope")
    assert result.exit_code == 0
    assert "diagnosis" in result.output


def test_privacy_reports_the_posture(vault):
    result = _run("privacy")
    assert result.exit_code == 0
    assert "local_only" in result.output
    assert "allow_image_egress" in result.output


def test_log_then_read_back(vault):
    assert _run("log", "weight", "72.5").exit_code == 0
    result = _run("metrics")
    assert result.exit_code == 0
    assert "weight" in result.output


def test_log_rejects_an_unknown_metric(vault):
    result = _run("log", "phlogiston", "5")
    assert result.exit_code == 2


def test_trend_without_data_exits_nonzero(vault):
    assert _run("trend", "resting_heart_rate").exit_code == 1


def test_today_renders_on_an_empty_vault(vault):
    result = _run("today")
    assert result.exit_code == 0
    assert "Today" in result.output


def test_shop_on_empty_vault_says_nothing_to_buy(vault):
    result = _run("shop")
    assert result.exit_code == 0
    assert "Nothing to buy" in result.output


def test_meals_add_and_list(vault):
    assert _run("meals", "add", "2 eggs and 80 g oatmeal").exit_code == 0
    result = _run("meals", "list")
    assert result.exit_code == 0
    assert "egg" in result.output


def test_symptom_with_a_red_flag_escalates(vault):
    result = _run("symptom", "chest pain", "--notes", "radiating to my left arm")
    assert result.exit_code == 0
    assert "emergency" in result.output.lower() or "now" in result.output.lower()


def test_meds_added_today_do_not_report_retroactive_misses(vault):
    """Adding a medication this morning must not report a month of failure."""
    assert _run("meds", "add", "metformin", "--at", "08:00", "--quantity", "60").exit_code == 0

    from hygeia.meds.schedule import review

    summary = review(vault)
    report = summary["adherence"][0]
    # One day active, one scheduled dose — not 30 days' worth.
    assert report.expected == 1
    assert "0/30" not in report.summary


def test_meds_review_runs(vault):
    _run("meds", "add", "metformin", "--at", "08:00", "--quantity", "5")
    result = _run("meds", "review")
    assert result.exit_code == 0
    assert "metformin" in result.output


def test_goals_add_and_list(vault, series):
    vault.add_observations(series("sleep_duration", [6.0] * 20, unit="h"))
    assert _run("goals", "add", "sleep_duration", "7.5").exit_code == 0
    result = _run("goals", "list")
    assert result.exit_code == 0
    assert "sleep" in result.output.lower()


def test_import_missing_file_exits_nonzero(vault):
    assert _run("import", "does_not_exist.csv").exit_code == 2


def test_import_csv_end_to_end(tmp_path, vault):
    path = tmp_path / "daily.csv"
    path.write_text(
        "date,steps,Resting Heart Rate\n2026-03-01,8000,58\n2026-03-02,9000,57\n",
        encoding="utf-8",
    )
    result = _run("import", str(path))
    assert result.exit_code == 0
    assert vault.latest("steps") is not None
