"""
Hello World HTTP service for the DBAI workflow POC.

This is the "deployed application" that the workflow POC builds, deploys, and
monitors via Azure Application Insights.  A single /hello endpoint demonstrates
the full observability loop:

  Build workflow  → deploys this app to ACA with INTRODUCE_BUG env var
  Monitoring scan → AzureAppInsightsMonitoringProvider queries App Insights KQL
  Defect detected → workflow creates a bug ticket and re-runs the build
  Bug fix deploy  → ACA update removes INTRODUCE_BUG / sets it to "false"
  Clean scan      → monitoring returns no defects → Jira closed

Bug injection:
  INTRODUCE_BUG=true  → /hello returns HTTP 500 with an error detail.
                         App Insights captures this as a failed_request.
                         The monitoring KQL finds it and raises a DefectSignal.
  INTRODUCE_BUG=false → /hello returns 200 with {"message": "Hello, World!"}
                         App Insights sees only successful requests → clean scan.

Application Insights telemetry:
  Set APPLICATIONINSIGHTS_CONNECTION_STRING to the connection string from your
  App Insights resource.  The azure-monitor-opentelemetry package auto-configures
  distributed tracing and captures exceptions / request outcomes automatically.

  If the connection string is absent the app still serves requests; telemetry
  is simply not sent (so App Insights will not have data to query).
"""

from __future__ import annotations

import logging
import os

from fastapi import FastAPI, HTTPException, Response

# ── Logging ───────────────────────────────────────────────────────────────────
# Configure logging FIRST so the telemetry-configuration result is actually visible in the
# container logs. Without an explicit handler, module-level INFO logs are silently dropped —
# which is exactly why earlier deployments showed no telemetry-config line and gave no clue
# that instrumentation never ran.
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Application Insights instrumentation ──────────────────────────────────────
# azure-monitor-opentelemetry exports traces/requests/exceptions to App Insights when the
# APPLICATIONINSIGHTS_CONNECTION_STRING env var is present. The value is .strip()'d because the
# ACA-stored connection string carried a trailing carriage return that can corrupt parsing.
# Any failure is logged (never swallowed as before, where only ImportError was caught) and must
# never crash the app. FastAPI request capture is wired explicitly after the app is created
# (see below) — relying on auto-instrumentation alone produced no `requests` telemetry.
_APPINSIGHTS_CONNECTION_STRING = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "").strip()
_TELEMETRY_CONFIGURED = False
if _APPINSIGHTS_CONNECTION_STRING:
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
        configure_azure_monitor(connection_string=_APPINSIGHTS_CONNECTION_STRING)
        _TELEMETRY_CONFIGURED = True
        logger.info("Azure Monitor OpenTelemetry configured — telemetry will flow to App Insights.")
    except Exception as telemetry_error:  # noqa: BLE001 - telemetry must never crash the app
        logger.warning(
            "Azure Monitor telemetry NOT configured (%s): %s",
            type(telemetry_error).__name__,
            telemetry_error,
        )
else:
    logger.info("APPLICATIONINSIGHTS_CONNECTION_STRING not set — telemetry disabled.")

# ── Bug flag ──────────────────────────────────────────────────────────────────
# When INTRODUCE_BUG=true the /hello endpoint returns HTTP 500.  App Insights
# records this as a failed_request, which the monitoring KQL in
# monitoring_providers.py will detect and surface as a DefectSignal.
_INTRODUCE_BUG = os.getenv("INTRODUCE_BUG", "false").lower() in ("true", "1", "yes")

app = FastAPI(title="Hello World POC Service")

# Explicitly instrument FastAPI so every request — including the INTRODUCE_BUG 500s — is captured
# as an App Insights `requests` record, which is the exact signal the production monitoring scan
# queries (success == false). This is done explicitly rather than via auto-instrumentation
# because auto-instrumentation alone emitted no request telemetry from the deployed container.
if _TELEMETRY_CONFIGURED:
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        FastAPIInstrumentor.instrument_app(app)
        logger.info("FastAPI request instrumentation enabled — /hello outcomes will reach App Insights.")
    except Exception as instrument_error:  # noqa: BLE001 - never crash the app over telemetry
        logger.warning(
            "FastAPI instrumentation failed (%s): %s",
            type(instrument_error).__name__,
            instrument_error,
        )


# ── Routes ────────────────────────────────────────────────────────────────────


@app.get("/hello")
def get_hello() -> dict:
    """Return the canonical greeting, or a 500 when the bug flag is active.

    The 500 path is intentional — it produces a failed_request in App Insights
    so the workflow monitoring scan can detect it without needing to parse
    output text.
    """
    if _INTRODUCE_BUG:
        logger.error(
            "INTRODUCE_BUG active — returning 500 to simulate missing-exclamation defect"
        )
        raise HTTPException(
            status_code=500,
            detail=(
                "Output validation failed: greeting is 'Hello, World' — "
                "missing exclamation mark ('!')."
            ),
        )
    logger.info("Serving correct greeting: 'Hello, World!'")
    return {"message": "Hello, World!"}


@app.get("/health")
def get_health(response: Response) -> dict:
    """Liveness probe — always 200 regardless of bug flag so ACA keeps the container alive."""
    return {"status": "ok", "introduce_bug": _INTRODUCE_BUG}


@app.get("/")
def get_root() -> dict:
    """Root redirect — confirms the service is reachable."""
    return {
        "service": "hello-world-poc",
        "endpoints": ["/hello", "/health"],
        "introduce_bug": _INTRODUCE_BUG,
    }
