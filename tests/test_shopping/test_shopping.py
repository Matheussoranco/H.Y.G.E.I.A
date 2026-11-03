"""Need derivation, basket assembly and the approval gate."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from hygeia.core.records import LabPanel, LabResult, Medication, Observation, ShoppingItem
from hygeia.shopping.cart import approve, build, markdown, purchasable_total
from hygeia.shopping.needs import derive, equipment_needs, lab_needs, medication_needs


def test_empty_vault_justifies_no_purchases(vault):
    """ "Nothing to buy" is a correct and frequent answer."""
    assert derive(vault) == []
    basket = build(vault=vault)
    assert basket.items == []
    assert "Nothing to buy" in markdown(basket)


def test_medication_running_low_becomes_a_refill(vault):
    vault.add_medication(
        Medication(
            name="metformin",
            schedule=["08:00", "20:00"],
            units_per_dose=1.0,
            quantity_on_hand=8,
            prescription=True,
        )
    )
    items = medication_needs(vault)
    assert items and items[0].category == "medication"
    assert items[0].requires_prescription is True
    assert items[0].urgency in {"now", "this_week"}


def test_well_stocked_medication_is_not_suggested(vault):
    vault.add_medication(
        Medication(name="metformin", schedule=["08:00"], units_per_dose=1.0, quantity_on_hand=200)
    )
    assert medication_needs(vault) == []


def test_abnormal_lab_is_clinician_first_not_add_to_cart(vault):
    """Supplementing to fix a lab value can mask why it was abnormal."""
    result = LabResult(analyte="Ferritin", value=8.0, unit="ng/mL", ref_low=15, ref_high=200)
    result.evaluate()
    vault.add_lab_panel(LabPanel(collected=date.today(), results=[result]))

    items = lab_needs(vault)
    assert items
    assert all(item.clinician_first for item in items)
    assert "harmful" in items[0].reason or "deficiency" in items[0].reason


def test_normal_lab_produces_nothing(vault):
    result = LabResult(analyte="Ferritin", value=90.0, ref_low=15, ref_high=200)
    result.evaluate()
    vault.add_lab_panel(LabPanel(collected=date.today(), results=[result]))
    assert lab_needs(vault) == []


def test_high_running_volume_suggests_shoes(vault):
    now = datetime.now()
    vault.add_observations(
        [
            Observation(metric="distance", value=10.0, ts=now - timedelta(days=i), source="test")
            for i in range(90)
        ]
    )
    items = equipment_needs(vault)
    assert any("shoes" in item.name.lower() for item in items)


def test_basket_respects_budget_by_dropping_least_urgent():
    items = [
        ShoppingItem(name="urgent thing", est_price=80.0, urgency="now"),
        ShoppingItem(name="nice to have", est_price=150.0, urgency="whenever"),
    ]
    basket = build(items=items, budget=100.0)
    names = [i.name for i in basket.items]
    assert "urgent thing" in names
    assert "nice to have" not in names
    assert purchasable_total(basket) <= 100.0


def test_budget_never_drops_prescription_or_clinician_first_items():
    items = [
        ShoppingItem(name="refill", est_price=0.0, urgency="now", requires_prescription=True),
        ShoppingItem(name="vitamin d", est_price=12.0, urgency="this_month", clinician_first=True),
        ShoppingItem(name="dumbbells", est_price=500.0, urgency="whenever"),
    ]
    basket = build(items=items, budget=10.0)
    names = [i.name for i in basket.items]
    assert "refill" in names and "vitamin d" in names
    assert "dumbbells" not in names


def test_checkout_total_excludes_prescription_and_clinician_first():
    items = [
        ShoppingItem(name="bands", est_price=25.0),
        ShoppingItem(name="refill", est_price=40.0, requires_prescription=True),
        ShoppingItem(name="iron", est_price=10.0, clinician_first=True),
    ]
    basket = build(items=items, budget=0.0)
    assert purchasable_total(basket) == 25.0


def test_basket_starts_unapproved_and_needs_explicit_confirmation():
    basket = build(items=[ShoppingItem(name="bands", est_price=25.0)], budget=0.0)
    assert basket.approved is False

    # An accidental call must be a no-op, not a silent authorisation.
    approve(basket)
    assert basket.approved is False

    approve(basket, confirmed=True)
    assert basket.approved is True

    approve(basket, confirmed=True)
    assert basket.note.count("Approved by the user.") == 1


def test_markdown_states_that_nothing_was_ordered():
    basket = build(items=[ShoppingItem(name="bands", est_price=25.0, reason="test")], budget=0.0)
    text = markdown(basket)
    assert "does not place orders" in text
    assert "Nothing here has been ordered" in text


def test_markdown_groups_by_how_the_item_must_be_obtained():
    items = [
        ShoppingItem(name="bands", est_price=25.0, reason="r"),
        ShoppingItem(name="refill", reason="r", requires_prescription=True),
        ShoppingItem(name="iron", reason="r", clinician_first=True),
    ]
    text = markdown(build(items=items, budget=0.0))
    assert "Ready to buy" in text
    assert "Prescription" in text
    assert "Discuss with a clinician first" in text


def test_there_is_no_ordering_tool_anywhere_in_the_registry():
    """The capability must not exist, not merely be permission-gated."""
    from hygeia.tools import build_default_registry

    names = " ".join(build_default_registry().names()).lower()
    for forbidden in ("order", "checkout", "purchase", "pay", "buy"):
        assert forbidden not in names
