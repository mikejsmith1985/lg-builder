"""Invoice line-item calculation API.

Accepts a list of invoice line items and returns calculated subtotals,
discounts, taxes, and grand total. Designed for integration by billing
platforms on behalf of Billing Clerk users.

Authentication: API key passed via X-API-Key header.
"""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI, HTTPException, Security
from fastapi.security.api_key import APIKeyHeader

from calculator import calculate_invoice
from models import ErrorResponse, InvoiceRequest, InvoiceResponse

# ── Logging ────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)

# ── App Insights telemetry (optional — gracefully disabled when not configured) ─

_APPINSIGHTS_CONNECTION_STRING = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "")
if _APPINSIGHTS_CONNECTION_STRING:
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
        configure_azure_monitor(connection_string=_APPINSIGHTS_CONNECTION_STRING)
        logger.info("Azure Application Insights telemetry enabled.")
    except ImportError:
        logger.warning("azure-monitor-opentelemetry not installed — telemetry disabled.")

# ── API key auth ───────────────────────────────────────────────────────────────

_API_KEY = os.getenv("INVOICE_API_KEY", "dev-key-change-in-production")
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def _require_api_key(api_key: str | None = Security(_api_key_header)) -> str:
    """Reject requests that do not supply the correct API key."""
    if api_key != _API_KEY:
        raise HTTPException(status_code=401, detail="Invalid or missing API key.")
    return api_key


# ── FastAPI app ────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Invoice Processor",
    description="Line-item invoice calculation API for the DBAI billing workflow.",
    version="1.0.0",
)


@app.get("/health")
async def health_check() -> dict:
    """Liveness probe — returns 200 when the service is ready."""
    return {"status": "healthy", "service": "invoice-processor"}


@app.post(
    "/invoices/calculate",
    response_model=InvoiceResponse,
    responses={400: {"model": ErrorResponse}, 401: {"model": ErrorResponse}},
    summary="Calculate invoice totals",
    description=(
        "Accepts one or more line items and returns per-line and invoice-level "
        "subtotals, discount amounts, tax amounts, and grand total. "
        "Each line item may carry an independent discount percentage and tax rate."
    ),
)
async def calculate(
    request: InvoiceRequest,
    _: str = Security(_require_api_key),
) -> InvoiceResponse:
    """Calculate totals for all line items on an invoice."""
    logger.info(
        "Calculating invoice %s — %d line item(s)",
        request.invoice_id or "(no id)",
        len(request.line_items),
    )
    try:
        result = calculate_invoice(request)
        logger.info(
            "Invoice %s calculated — grand_total=%.2f",
            request.invoice_id or "(no id)",
            result.grand_total,
        )
        return result
    except ZeroDivisionError:
        logger.exception(
            "Invoice %s failed — zero-quantity line item caused division error",
            request.invoice_id or "(no id)",
        )
        raise
    except Exception:
        logger.exception("Unexpected error calculating invoice %s", request.invoice_id or "(no id)")
        raise
