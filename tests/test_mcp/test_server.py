"""The MCP JSON-RPC stdio server."""

from __future__ import annotations

import json

from hygeia import __version__
from hygeia.mcp.server import PROTOCOL_VERSION, _handle, _tools


def _request(method: str, params: dict | None = None, request_id: int | None = 1) -> dict | None:
    payload = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        payload["id"] = request_id
    if params is not None:
        payload["params"] = params
    return _handle(payload)


def test_initialize_reports_the_package_version():
    """A hardcoded version silently drifts on every release."""
    response = _request("initialize")
    assert response["result"]["protocolVersion"] == PROTOCOL_VERSION
    assert response["result"]["serverInfo"]["version"] == __version__


def test_tools_list_is_well_formed():
    response = _request("tools/list")
    tools = response["result"]["tools"]
    assert tools
    for tool in tools:
        assert tool["name"] and tool["description"]
        assert tool["inputSchema"]["type"] == "object"


def test_tools_list_includes_registry_and_mcp_tools():
    names = {t["name"] for t in _request("tools/list")["result"]["tools"]}
    assert {"hygeia_ask", "hygeia_briefing", "hygeia_triage", "hygeia_scope"} <= names
    assert "log_metric" in names and "propose_basket" in names


def test_no_tool_can_place_an_order():
    names = " ".join(_tools()).lower()
    for forbidden in ("order", "checkout", "purchase", "pay"):
        assert forbidden not in names


def test_tools_call_dispatches(vault):
    response = _request(
        "tools/call", {"name": "log_metric", "arguments": {"metric": "weight", "value": 72.5}}
    )
    assert response["result"]["isError"] is False
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["ok"] is True


def test_triage_tool_is_exposed_for_the_client_to_use_first(vault):
    response = _request(
        "tools/call", {"name": "hygeia_triage", "arguments": {"text": "chest pain"}}
    )
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["level"] == "emergency"
    assert payload["blocking"] is True


def test_scope_tool_returns_the_rules():
    response = _request("tools/call", {"name": "hygeia_scope", "arguments": {}})
    text = response["result"]["content"][0]["text"]
    assert "diagnosis" in text


def test_unknown_tool_is_a_protocol_error():
    response = _request("tools/call", {"name": "nope", "arguments": {}})
    assert response["error"]["code"] == -32602


def test_failing_tool_returns_is_error_not_an_exception(vault):
    response = _request("tools/call", {"name": "log_metric", "arguments": {"totally": "wrong"}})
    assert response["result"]["isError"] is True


def test_unknown_method():
    assert _request("does/not/exist")["error"]["code"] == -32601


def test_notifications_get_no_response():
    assert _request("notifications/initialized", request_id=None) is None
    assert _request("does/not/exist", request_id=None) is None


def test_ping():
    assert _request("ping")["result"] == {}


def test_ask_tool_end_to_end(vault, series):
    vault.add_observations(series("resting_heart_rate", [58] * 20, unit="bpm"))
    response = _request(
        "tools/call",
        {"name": "hygeia_ask", "arguments": {"question": "what is my resting heart rate?"}},
    )
    payload = json.loads(response["result"]["content"][0]["text"])
    assert "58" in payload["answer"]
    assert payload["triage_level"] == "none"
