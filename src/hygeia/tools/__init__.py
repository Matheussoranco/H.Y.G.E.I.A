"""Tooling package: registry + concrete health and procurement tools."""

from hygeia.tools.registry import Tool, ToolRegistry, default_registry, schema


def build_default_registry() -> ToolRegistry:
    """Return :data:`default_registry` with every built-in tool registered."""
    from hygeia.tools import health_tools, shopping_tools

    if default_registry.get("log_metric") is None:
        health_tools.register_tools(default_registry)
        shopping_tools.register_tools(default_registry)
    return default_registry


__all__ = ["Tool", "ToolRegistry", "build_default_registry", "default_registry", "schema"]
