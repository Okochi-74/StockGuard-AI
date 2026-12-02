"""Tests for financial helpers using fixed examples."""
from decimal import Decimal

from backend.app.finance import calculate_invoice, discount_policy_impact, inventory_value_difference, money



def test_invoice_totals_are_correct_for_known_values():
    result = calculate_invoice(Decimal("1000.00"), Decimal("10"), Decimal("5"))
    assert result["subtotal"] == Decimal("1000.00")
    assert result["discount"] == Decimal("100.00")
    assert result["taxable"] == Decimal("900.00")
    assert result["gst"] == Decimal("45.00")
    assert result["total"] == Decimal("945.00")


def test_discount_policy_impact_only_calculates_excess_discount():
    assert discount_policy_impact(Decimal("1000"), Decimal("15"), Decimal("10")) == Decimal("50.00")
    assert discount_policy_impact(Decimal("1000"), Decimal("5"), Decimal("10")) == Decimal("0.00")


def test_inventory_discrepancy_is_cost_value_not_a_confirmed_loss():
    assert inventory_value_difference(4, Decimal("250.50")) == Decimal("1002.00")


def test_money_rounds_to_two_places():
    assert money("123.456") == Decimal("123.46")
