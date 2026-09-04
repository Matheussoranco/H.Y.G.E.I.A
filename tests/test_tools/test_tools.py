"""The tool registry and its concrete tools."""

from __future__ import annotations

from hygeia.tools import build_default_registry
from hygeia.tools.registry import Tool, ToolRegistry


def test_registry_register_and_execute():
    registry = ToolRegistry()

    @registry.tool("double", "Double a number", {"type": "object", "properties": {}})
    def double(x: int) -> int:
        return x * 2

    assert registry.get("double") is not None
    assert registry.execute("double", {"x": 4}) == 8


def test_registry_returns_errors_rather_than_raising():
    registry = ToolRegistry()
    registry.register(Tool(name="boom", description="", fn=lambda: 1 / 0))

    assert "error" in str(registry.execute("nonexistent"))
    assert "error" in str(registry.execute("boom"))


def test_registry_reports_bad_arguments():
    registry = ToolRegistry()
    registry.register(Tool(name="needs_x", description="", fn=lambda x: x))
    assert "bad arguments" in str(registry.execute("needs_x", {"wrong": 1}))


def test_registry_requires_confirmation_for_risky_tools():
    registry = ToolRegistry()
    registry.register(Tool(name="write", description="", fn=lambda: "changed", risk=3))
    assert "confirmation" in registry.execute("write")
    assert registry.execute("write", confirmed=True) == "changed"


def test_default_registry_is_populated_and_idempotent():
    first = build_default_registry()
    second = build_default_registry()
    assert first is second
    assert "log_metric" in first.names()
    assert len(first.names()) == len(set(first.names()))


def test_every_tool_has_a_description_and_schema():
    for tool in build_default_registry().list():
        assert tool.description
        assert tool.parameters.get("type") == "object"
        assert tool.fn is not None


def test_write_tools_carry_a_higher_risk_than_reads():
    registry = build_default_registry()
    assert registry.get("log_metric").risk >= 3
    assert registry.get("import_export").risk >= 3
    assert registry.get("latest_value").risk == 1


# ── Concrete tools ─────────────────────────────────────────────────────────


def test_log_metric_and_read_it_back(vault):
    from hygeia.tools.health_tools import latest, log_metric

    result = log_metric("weight", 160, "lb")
    assert result["ok"] is True
    assert result["unit"] == "kg"

    read = latest("weight")
    assert read["ok"] is True
    assert 72.0 < read["value"] < 73.0


def test_log_metric_rejects_unknown_metric_helpfully(vault):
    from hygeia.tools.health_tools import log_metric

    result = log_metric("phlogiston", 5)
    assert result["ok"] is False
    assert result["known"]


def test_log_symptom_runs_triage(vault):
    from hygeia.tools.health_tools import log_symptom

    benign = log_symptom("mild headache", 2)
    assert benign["triage_level"] == "none"

    serious = log_symptom("chest pain", 9, "radiating to my left arm")
    assert serious["triage_level"] == "emergency"


def test_metric_trend_tool(vault, series):
    from hygeia.tools.health_tools import metric_trend

    vault.add_observations(series("steps", [8000] * 20, unit="count"))
    result = metric_trend("steps", 28)
    assert result["ok"] is True
    assert result["direction"] in {"rising", "falling", "stable", "insufficient"}


def test_metric_trend_tool_on_missing_data(vault):
    from hygeia.tools.health_tools import metric_trend

    assert metric_trend("steps")["ok"] is False


def test_day_summary_tool(vault):
    from hygeia.core.records import Observation
    from hygeia.tools.health_tools import day_summary

    vault.add_observation(Observation(metric="steps", value=8000, source="test"))
    result = day_summary()
    assert result["ok"] is True
    assert "Steps" in result["metrics"]


def test_log_meal_tool(vault):
    from hygeia.tools.health_tools import log_meal

    result = log_meal("2 eggs and 80 g oatmeal")
    assert result["ok"] is True
    assert result["totals"]["kcal"] > 0
    assert len(vault.meals()) == 1


def test_shopping_tools_never_claim_to_order(vault):
    from hygeia.tools.shopping_tools import propose_basket, shopping_needs

    needs = shopping_needs()
    assert "cannot place orders" in needs["note"]

    basket = propose_basket()
    assert basket["approved"] is False
    assert "not an order" in basket["note"]


def test_list_metrics_tool(vault, series):
    from hygeia.tools.health_tools import list_metrics

    vault.add_observations(series("steps", [1000] * 3, unit="count"))
    result = list_metrics()
    assert result["metrics"][0]["metric"] == "steps"
    assert result["stats"]["observations"] == 3
