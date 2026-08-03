"""Basket assembly and the approval gate.

HYGEIA never buys anything. It produces a list, prices it against a budget, and
stops. :func:`approve` exists so that consent is an explicit, recorded act
rather than an inferred one — and it is the only way ``Basket.approved``
becomes ``True``.

Two categories never enter the purchasable total: prescription items (which a
pharmacy dispenses, not a shopping cart) and ``clinician_first`` items (which
need a conversation before money changes hands). They are still *listed*,
because knowing they are coming is useful; they are just not treated as things
to check out.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from hygeia.core.records import Basket, ShoppingItem

_URGENCY_ORDER = {"now": 0, "this_week": 1, "this_month": 2, "whenever": 3}


def build(
    items: list[ShoppingItem] | None = None,
    budget: float | None = None,
    vault: Any = None,
) -> Basket:
    """Assemble a basket from derived needs, trimmed to the budget.

    Trimming drops the *least* urgent purchasable items until the total fits.
    Prescription and clinician-first entries are never dropped for budget
    reasons — they are not optional, and they are not counted toward the total.
    """
    from hygeia.config import settings

    if items is None:
        from hygeia.shopping.needs import derive

        items = derive(vault)

    budget = settings.shopping.monthly_budget if budget is None else budget
    basket = Basket(
        items=list(items),
        budget=budget,
        currency=settings.shopping.currency,
        approved=False,
    )

    basket.items.sort(key=lambda i: (_URGENCY_ORDER.get(i.urgency, 3), -i.est_price))

    if budget > 0:
        while _purchasable_total(basket) > budget:
            droppable = [
                i
                for i in basket.items
                if not i.requires_prescription and not i.clinician_first and i.est_price > 0
            ]
            if not droppable:
                break
            victim = max(droppable, key=lambda i: (_URGENCY_ORDER.get(i.urgency, 3), i.est_price))
            basket.items.remove(victim)
            basket.note = (
                f"Trimmed to fit a {basket.currency} {budget:g} budget; "
                f"lower-priority items were left out."
            )

    return basket


def _purchasable_total(basket: Basket) -> float:
    """Total of items that can actually be bought over a counter."""
    return round(
        sum(
            item.est_price * item.quantity
            for item in basket.items
            if not item.requires_prescription and not item.clinician_first
        ),
        2,
    )


def purchasable_total(basket: Basket) -> float:
    """Public view of the checkout total."""
    return _purchasable_total(basket)


def approve(basket: Basket, confirmed: bool = False) -> Basket:
    """Record human approval. Without ``confirmed=True`` nothing changes.

    The redundant flag is intentional: it makes an accidental ``approve(basket)``
    in a script a no-op rather than a silent authorisation.
    """
    if confirmed:
        basket.approved = True
        basket.note = (basket.note + " Approved by the user.").strip()
    return basket


def markdown(basket: Basket) -> str:
    """Render a basket for a human to read, decide on, and take shopping."""
    if not basket.items:
        return (
            "**Nothing to buy.** Nothing in your current data justifies a purchase — "
            "no refills are due, no nutrient is consistently short, and no equipment "
            "is worn out."
        )

    lines = [
        f"## Proposed basket — {basket.created.strftime('%Y-%m-%d')}",
        "",
        f"_{len(basket.items)} item(s). Nothing here has been ordered._",
        "",
    ]

    groups: dict[str, list[ShoppingItem]] = {}
    for item in basket.items:
        label = (
            "Prescription — from your pharmacy"
            if item.requires_prescription
            else "Discuss with a clinician first"
            if item.clinician_first
            else "Ready to buy"
        )
        groups.setdefault(label, []).append(item)

    for label in (
        "Ready to buy",
        "Prescription — from your pharmacy",
        "Discuss with a clinician first",
    ):
        group = groups.get(label)
        if not group:
            continue
        lines += [f"### {label}", ""]
        for item in group:
            price = (
                f" — ~{basket.currency} {item.est_price * item.quantity:.2f}"
                if item.est_price
                else ""
            )
            lines.append(f"- **{item.name}** ×{item.quantity}{price} · _{item.urgency}_")
            lines.append(f"  - Why: {item.reason}")
            if item.search_query:
                lines.append(f"  - Search: `{item.search_query}`")
            for evidence in item.evidence[:2]:
                lines.append(f"  - Evidence: {evidence}")
        lines.append("")

    total = _purchasable_total(basket)
    lines.append(f"**Checkout total: {basket.currency} {total:.2f}**")
    if basket.budget:
        remaining = basket.budget - total
        lines.append(
            f"Budget {basket.currency} {basket.budget:g} — "
            f"{'over by' if remaining < 0 else 'leaves'} "
            f"{basket.currency} {abs(remaining):.2f}."
        )
    if basket.note:
        lines.append(f"\n_{basket.note}_")

    lines += [
        "",
        "HYGEIA does not place orders. Review this list, drop what you disagree "
        "with, and buy it yourself.",
    ]
    return "\n".join(lines)


def save(basket: Basket, vault: Any = None) -> str:
    """Persist a basket to the vault as a document."""
    if vault is None:
        from hygeia.vault.store import get_vault

        vault = get_vault()
    basket.created = basket.created or datetime.now()
    return vault.put("basket", basket)
