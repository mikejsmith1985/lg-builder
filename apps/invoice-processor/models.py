"""Request and response models for the invoice line-item calculation API."""

from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, Field


class LineItem(BaseModel):
    """A single line item on an invoice."""

    description: str = Field(..., min_length=1, description="Description of the product or service.")
    quantity: int = Field(..., description="Number of units. Use 0 for returns or credits.")
    unit_price: float = Field(..., ge=0.0, description="Price per unit in the invoice currency.")
    discount_percent: float = Field(
        0.0, ge=0.0, le=100.0,
        description="Line-item discount as a percentage (0–100). Applied before tax.",
    )
    tax_rate_percent: float = Field(
        0.0, ge=0.0, le=100.0,
        description="Tax rate applied to this line item as a percentage (0–100).",
    )


class LineItemResult(BaseModel):
    """Calculated totals for a single line item."""

    description: str
    quantity: int
    unit_price: float
    subtotal: float          # quantity × unit_price
    discount_amount: float   # subtotal × discount_percent / 100
    taxable_amount: float    # subtotal − discount_amount
    tax_amount: float        # taxable_amount × tax_rate_percent / 100
    line_total: float        # taxable_amount + tax_amount


class InvoiceRequest(BaseModel):
    """Inbound payload for invoice calculation."""

    invoice_id: Optional[str] = Field(None, description="Optional invoice reference identifier.")
    line_items: List[LineItem] = Field(..., min_length=1, description="One or more line items to calculate.")


class InvoiceResponse(BaseModel):
    """Calculated totals for the full invoice."""

    invoice_id: Optional[str]
    line_items: List[LineItemResult]
    subtotal: float           # Sum of all line subtotals before discount and tax
    total_discount: float     # Sum of all line discount amounts
    total_tax: float          # Sum of all line tax amounts
    grand_total: float        # subtotal − total_discount + total_tax


class ErrorResponse(BaseModel):
    """Standard error payload."""

    detail: str
