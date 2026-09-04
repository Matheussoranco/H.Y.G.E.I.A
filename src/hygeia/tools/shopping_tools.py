"""Tools for the procurement side: derive needs, price a basket, stop.

Note the risk levels. ``propose_basket`` is risk 3 — it only reads and returns
a list. There is deliberately no ``place_order`` tool at any risk level: the
capability simply does not exist in this package, which is a stronger guarantee
than a permission check on one that does.
"""

from __future__ import annotations

from typing import Any

from hygeia.core.records import to_dict
from hygeia.tools.registry import ToolRegistry, schema


def shopping_needs() -> Any:
    """What the current data says the user needs to buy."""
    from hygeia.shopping.needs import derive

    items = derive()
    return {
        "ok": True,
        "count": len(items),
        "items": [to_dict(item) for item in items],
        "note": "Nothing here has been ordered. HYGEIA cannot place orders.",
    }


def propose_basket(budget: float = 0.0) -> Any:
    """Assemble a budgeted basket from derived needs."""
    from hygeia.shopping.cart import build, markdown, purchasable_total

    basket = build(budget=budget or None)
    return {
        "ok": True,
        "id": basket.id,
        "currency": basket.currency,
        "checkout_total": purchasable_total(basket),
        "budget": basket.budget,
        "approved": basket.approved,
        "items": [to_dict(item) for item in basket.items],
        "markdown": markdown(basket),
        "note": ("Approval is a human action. This basket is a shopping list, not an order."),
    }


def medication_review(days: int = 30) -> Any:
    """Adherence, refill forecasts and doses still due today."""
    from hygeia.meds.schedule import review

    summary = review(days=days)
    return {
        "ok": True,
        "medications": summary["medications"],
        "adherence": [
            {
                "name": a.name,
                "rate": round(a.rate, 3),
                "taken": a.taken,
                "expected": a.expected,
                "streak": a.current_streak,
                "summary": a.summary,
            }
            for a in summary["adherence"]
        ],
        "refills": [
            {
                "name": r.name,
                "days_left": r.days_left,
                "runs_out": r.runs_out.isoformat() if r.runs_out else None,
                "reorder_now": r.reorder_now,
                "summary": r.summary,
            }
            for r in summary["refills"]
        ],
        "due_today": [
            {"name": d.name, "at": d.at, "overdue": d.overdue} for d in summary["due_today"]
        ],
    }


def check_interactions(extra: list[str] | None = None) -> Any:
    """Flag documented interactions among the user's medications."""
    from hygeia.meds.interactions import check_vault, interactions_markdown

    flags = check_vault(extra=extra or [])
    return {
        "ok": True,
        "count": len(flags),
        "flags": [
            {
                "left": f.left,
                "right": f.right,
                "severity": f.severity,
                "message": f.message,
            }
            for f in flags
        ],
        "markdown": interactions_markdown(flags),
    }


def register_tools(registry: ToolRegistry) -> None:
    """Register the shopping and medication tools into a registry."""
    registry.tool(
        "shopping_needs",
        "Derive what the user actually needs to buy from their measured data. "
        "Returns an empty list when nothing justifies a purchase.",
        schema({}),
        risk=1,
    )(shopping_needs)

    registry.tool(
        "propose_basket",
        "Assemble a budgeted shopping basket from derived needs. Never places an order; "
        "approval is a separate human action.",
        schema({"budget": {"type": "number"}}),
        risk=1,
    )(propose_basket)

    registry.tool(
        "medication_review",
        "Adherence rates, refill forecasts, and doses still due today.",
        schema({"days": {"type": "integer"}}),
    )(medication_review)

    registry.tool(
        "check_interactions",
        "Flag documented drug/supplement interactions as questions for a pharmacist. "
        "Not a complete interaction database; a clean result does not mean safe.",
        schema({"extra": {"type": "array", "items": {"type": "string"}}}),
    )(check_interactions)
