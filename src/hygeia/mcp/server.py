"""MCP stdio server — Claude co-works with H.Y.G.E.I.A. over JSON-RPC 2.0.

Zero-dependency implementation of the Model Context Protocol's stdio transport
(same approach as I.S.A.A.C. and O.L.I.V.I.A.): newline-delimited JSON-RPC on
stdin/stdout, logging strictly to stderr. Register in Claude Code with::

    {"mcpServers": {"hygeia": {"command": "hygeia", "args": ["mcp-serve"]}}}

A note on what this exposes. The tools read a personal health vault, so any
client connected here can see that data. There is no ``place_order`` tool and
no tool that changes a medication — those capabilities do not exist in this
package, so no client can be tricked into invoking them.
"""

from __future__ import annotations

import json
import logging
import sys
from typing import Any

from hygeia import __version__

logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "2024-11-05"
# Derived, never hardcoded: a literal here silently drifts from the package
# version on every release and reports a stale version to the MCP client.
SERVER_INFO = {"name": "hygeia", "version": __version__}


# ---------------------------------------------------------------------------
# Tools beyond the shared registry
# ---------------------------------------------------------------------------


def _hygeia_ask(question: str) -> Any:
    from hygeia.core.graph import run_cycle

    state = run_cycle(question, mode="ask")
    triage = state.get("triage")
    return {
        "answer": state.get("answer", ""),
        "expert": state.get("answer_expert", ""),
        "triage_level": triage.level if triage else "none",
    }


def _hygeia_briefing(period: str = "day") -> Any:
    from hygeia.core.graph import run_cycle

    mode = "review" if period == "week" else "briefing"
    state = run_cycle("", mode=mode)
    briefing = state.get("briefing")
    return briefing.markdown if briefing else "no briefing could be produced"


def _hygeia_triage(text: str = "") -> Any:
    from datetime import datetime, timedelta

    from hygeia.safety.triage import triage, triage_markdown
    from hygeia.vault.store import get_vault

    recent = get_vault().observations(since=datetime.now() - timedelta(days=2))
    result = triage(text, recent)
    return {
        "level": result.level,
        "matched": result.matched,
        "message": triage_markdown(result) or "no red flags matched",
        "blocking": result.blocking(),
    }


def _hygeia_scope() -> Any:
    from hygeia.safety.constitution import constitution_markdown

    return constitution_markdown()


_EXTRA_TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "hygeia_ask": (
        "Ask a question about the user's own health data. Routes through the "
        "Mixture-of-Experts (vitals, sleep, activity, nutrition, labs, medication) "
        "after a red-flag triage screen.",
        {
            "type": "object",
            "properties": {"question": {"type": "string"}},
            "required": ["question"],
        },
        _hygeia_ask,
    ),
    "hygeia_briefing": (
        "Produce the daily or weekly health briefing: what changed, what stands out, "
        "and what to do about it. Returns markdown.",
        {
            "type": "object",
            "properties": {"period": {"type": "string", "enum": ["day", "week"]}},
            "required": [],
        },
        _hygeia_briefing,
    ),
    "hygeia_triage": (
        "Run the red-flag screen over a description of how the user feels, combined "
        "with their last 48 hours of measurements. Use this before giving any health "
        "guidance of your own.",
        {"type": "object", "properties": {"text": {"type": "string"}}, "required": []},
        _hygeia_triage,
    ),
    "hygeia_scope": (
        "The rules HYGEIA operates under (non-diagnostic, no dosing advice, escalate "
        "emergencies). Read this before advising the user on anything clinical.",
        {"type": "object", "properties": {}, "required": []},
        _hygeia_scope,
    ),
}


# Same risk scale as Tool.risk: 1 = read-only, 3 = writes to the vault,
# 5 = money or medication. Every extra tool below is read-only or
# static content, so all sit below the MCP write gate — but they go
# THROUGH the gate anyway, so a future write-capable extra tool cannot
# silently bypass it the way these four used to.
_EXTRA_RISK: dict[str, int] = {
    "hygeia_ask": 2,  # reads vault + appends an egress-log line to the journal
    "hygeia_briefing": 1,
    "hygeia_triage": 1,
    "hygeia_scope": 1,
}


def _blocked_over_mcp(request_id: Any, name: str) -> dict[str, Any] | None:
    result = {
        "content": [
            {
                "type": "text",
                "text": (
                    f"error: '{name}' changes local state and is "
                    "blocked over MCP; perform it through the local CLI or "
                    "another explicitly confirmed interface"
                ),
            }
        ],
        "isError": True,
    }
    if request_id is None:
        return None
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _tools() -> dict[str, tuple[str, dict[str, Any], Any]]:
    """Registry tools plus the MCP-specific ones, in one dispatch table."""
    from hygeia.tools import build_default_registry

    table = dict(_EXTRA_TOOLS)
    for tool in build_default_registry().list():
        if tool.fn is None:
            continue
        table[tool.name] = (tool.description, tool.parameters, tool.fn)
    return table


# ---------------------------------------------------------------------------
# JSON-RPC plumbing
# ---------------------------------------------------------------------------


def _handle(request: dict[str, Any]) -> dict[str, Any] | None:
    """Dispatch one JSON-RPC request; None for notifications."""
    method = request.get("method", "")
    request_id = request.get("id")
    params = request.get("params") or {}

    if method == "initialize":
        result: Any = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        }
    elif method == "tools/list":
        result = {
            "tools": [
                {"name": name, "description": description, "inputSchema": schema}
                for name, (description, schema, _) in sorted(_tools().items())
            ]
        }
    elif method == "tools/call":
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        extra_entry = _EXTRA_TOOLS.get(name)
        if extra_entry is None:
            from hygeia.tools import build_default_registry

            registry = build_default_registry()
            tool = registry.get(name)
            if tool is None or tool.fn is None:
                return _error(request_id, -32602, f"unknown tool '{name}'")
            if tool.risk >= 3:
                return _blocked_over_mcp(request_id, name)
            try:
                output = registry.execute(name, arguments)
                if isinstance(output, str) and output.startswith("error:"):
                    result = {"content": [{"type": "text", "text": output}], "isError": True}
                else:
                    text = (
                        output
                        if isinstance(output, str)
                        else json.dumps(output, ensure_ascii=False, default=str, indent=2)
                    )
                    result = {"content": [{"type": "text", "text": text}], "isError": False}
            except Exception as exc:
                logger.exception("tool %s failed", name)
                result = {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True}
        else:
            entry = extra_entry
            # Risk-gate também vale para as ferramentas MCP-próprias: hoje
            # todas são leitura (risk < 3), mas uma futura ferramenta de
            # escrita cairia aqui — e seria bloqueada como as do registry.
            if _EXTRA_RISK.get(name, 3) >= 3:
                return _blocked_over_mcp(request_id, name)
            try:
                output = entry[2](**arguments)
                text = (
                    output
                    if isinstance(output, str)
                    else json.dumps(output, ensure_ascii=False, default=str, indent=2)
                )
                result = {"content": [{"type": "text", "text": text}], "isError": False}
            except Exception as exc:
                logger.exception("tool %s failed", name)
                result = {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True}

        if request_id is None:
            return None
        return {"jsonrpc": "2.0", "id": request_id, "result": result}
    elif method in ("notifications/initialized", "notifications/cancelled"):
        return None
    elif method == "ping":
        result = {}
    else:
        if request_id is None:
            return None
        return _error(request_id, -32601, f"method not found: {method}")

    if request_id is None:
        return None
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def serve() -> None:
    """Blocking stdio loop: one JSON-RPC message per line."""
    # A subprocess's stdio streams default to the platform's legacy codepage on
    # Windows (cp1252 etc.), not UTF-8. Health output is full of non-ASCII —
    # µg, °C, ³, arrows, accented food names — so the first such character
    # would otherwise crash the server with UnicodeEncodeError before any
    # client saw a response.
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    logger.warning("hygeia MCP server listening on stdio")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            sys.stdout.write(json.dumps(_error(None, -32700, "parse error")) + "\n")
            sys.stdout.flush()
            continue
        response = _handle(request)
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False, default=str) + "\n")
            sys.stdout.flush()
