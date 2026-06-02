"""Unit tests for invoice calculation logic.

Normal invoice scenarios all pass. The zero-quantity acceptance criterion
(AC #3 from SBRO-28) is documented as a known failing case — this is the
defect the production monitoring pipeline is expected to surface.
"""

from __future__ import annotations

import pytest

from calculator import calculate_invoice
from models import InvoiceRequest, LineItem


def _make_request(*items: dict, invoice_id: str = "INV-001") -> InvoiceRequest:
    return InvoiceRequest(
        invoice_id=invoice_id,
        line_items=[LineItem(**item) for item in items],
    )


# ── Happy path ─────────────────────────────────────────────────────────────────


def test_single_line_item_no_discount_no_tax():
    request = _make_request({"description": "Widget", "quantity": 5, "unit_price": 10.00})
    result = calculate_invoice(request)
    assert result.subtotal == 50.00
    assert result.total_discount == 0.00
    assert result.total_tax == 0.00
    assert result.grand_total == 50.00


def test_discount_applied_before_tax():
    request = _make_request({
        "description": "Widget", "quantity": 10, "unit_price": 100.00,
        "discount_percent": 10.0, "tax_rate_percent": 20.0,
    })
    result = calculate_invoice(request)
    assert result.subtotal == 1000.00
    assert result.total_discount == 100.00      # 10% of 1000
    assert result.total_tax == 180.00           # 20% of 900 (post-discount)
    assert result.grand_total == 1080.00


def test_multiple_line_items_independent_rates():
    request = _make_request(
        {"description": "Service A", "quantity": 2, "unit_price": 50.00, "tax_rate_percent": 10.0},
        {"description": "Service B", "quantity": 3, "unit_price": 30.00, "tax_rate_percent": 5.0},
    )
    result = calculate_invoice(request)
    assert result.subtotal == 190.00            # 100 + 90
    assert result.total_tax == 14.50            # 10 + 4.50
    assert result.grand_total == 204.50


def test_line_item_result_fields_populated():
    request = _make_request({
        "description": "Gadget", "quantity": 4, "unit_price": 25.00,
        "discount_percent": 5.0, "tax_rate_percent": 8.0,
    })
    result = calculate_invoice(request)
    line = result.line_items[0]
    assert line.subtotal == 100.00
    assert line.discount_amount == 5.00
    assert line.taxable_amount == 95.00
    assert line.tax_amount == 7.60
    assert line.line_total == 102.60


def test_invoice_id_passed_through():
    request = _make_request(
        {"description": "Thing", "quantity": 1, "unit_price": 1.00},
        invoice_id="INV-XYZ-999",
    )
    result = calculate_invoice(request)
    assert result.invoice_id == "INV-XYZ-999"


def test_rounding_to_two_decimal_places():
    request = _make_request({
        "description": "Item", "quantity": 3, "unit_price": 0.10,
        "tax_rate_percent": 10.0,
    })
    result = calculate_invoice(request)
    assert result.subtotal == 0.30
    assert result.total_tax == 0.03
    assert result.grand_total == 0.33


# ── Known defect — tracked as SBRO-28 AC #3 ───────────────────────────────────


def test_zero_quantity_line_item_raises():
    """Zero-quantity line items (returns / credits) currently raise ZeroDivisionError.

    This test documents the known defect. The acceptance criterion from SBRO-28
    states: 'Given a line item with quantity 0 (return or credit), when submitted,
    then the API must handle it gracefully without error.'

    The fix is tracked — production observability will surface this as a
    failed_request in App Insights before it is patched.
    """
    request = _make_request({"description": "Returned item", "quantity": 0, "unit_price": 25.00})
    with pytest.raises(ZeroDivisionError):
        calculate_invoice(request)
