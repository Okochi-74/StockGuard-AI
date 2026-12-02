"""Financial calculation helpers. Decimal is used for monetary precision."""
from decimal import Decimal, ROUND_HALF_UP




def money(value: str | int | float | Decimal) -> Decimal:
    """Convert input to a two-decimal Decimal without binary float artifacts."""
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)



def calculate_invoice(subtotal: Decimal, discount_percent: Decimal, gst_percent: Decimal) -> dict[str, Decimal]:
    """Return subtotal, discount amount, taxable amount, GST and grand total."""
    subtotal = money(subtotal)
    discount = money(subtotal * discount_percent / Decimal("100"))
    taxable = money(subtotal - discount)
    gst = money(taxable * gst_percent / Decimal("100"))
    total = money(taxable + gst)
    return {"subtotal": subtotal, "discount": discount, "taxable": taxable, "gst": gst, "total": total}



def discount_policy_impact(subtotal: Decimal, actual_percent: Decimal, allowed_percent: Decimal) -> Decimal:
    """Estimate excess discount in rupees if actual discount is over policy."""
    excess_percent = max(Decimal("0"), actual_percent - allowed_percent)
    return money(subtotal * excess_percent / Decimal("100"))



def inventory_value_difference(missing_units: int, unit_cost: Decimal) -> Decimal:
    """Calculate the cost value of a stock discrepancy (not a confirmed loss)."""
    return money(Decimal(missing_units) * unit_cost)
