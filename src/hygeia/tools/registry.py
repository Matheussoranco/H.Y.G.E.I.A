"""Tool registry — JSON-Schema-described callables.

Modules register their tools into :data:`default_registry` via a module-level
``register_tools(registry)`` function so imports stay side-effect-free until
the CLI or MCP server explicitly wires everything together.

``risk`` matters more here than in a general-purpose agent: a tool that writes
to the health vault is not the same as one that reads a trend, and anything
touching money or medication is gated regardless of what asked for it.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class Tool:
    """A named callable with a JSON-Schema signature."""

    name: str
    description: str
    parameters: dict[str, Any] = field(default_factory=lambda: {"type": "object", "properties": {}})
    fn: Callable[..., Any] | None = None
    risk: int = 1
    """1 = read-only, 3 = writes to the vault, 5 = money or medication involved."""


class ToolRegistry:
    """Name → Tool mapping with safe execution."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        self._tools[tool.name] = tool
        return tool

    def tool(
        self,
        name: str,
        description: str,
        parameters: dict[str, Any] | None = None,
        risk: int = 1,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Decorator form: ``@registry.tool("log_metric", "...", {...}, risk=3)``."""

        def wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.register(
                Tool(
                    name=name,
                    description=description,
                    parameters=parameters or {"type": "object", "properties": {}},
                    fn=fn,
                    risk=risk,
                )
            )
            return fn

        return wrap

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def list(self) -> list[Tool]:
        return list(self._tools.values())

    def names(self) -> list[str]:
        return sorted(self._tools)

    def execute(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        confirmed: bool = False,
    ) -> Any:
        """Invoke a tool, requiring explicit confirmation for writes."""
        tool = self._tools.get(name)
        if tool is None or tool.fn is None:
            return f"error: unknown tool '{name}'"
        if tool.risk >= 3 and not confirmed:
            return f"error: tool '{name}' requires explicit confirmation"
        try:
            return tool.fn(**(arguments or {}))
        except TypeError as exc:
            return f"error: bad arguments for '{name}': {exc}"
        except Exception as exc:
            logger.warning("Tool %s failed: %s", name, exc)
            return f"error: {exc}"


default_registry = ToolRegistry()


def schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    """Shorthand for a JSON-Schema object."""
    return {"type": "object", "properties": properties, "required": required or []}
