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

# ── Application Insights auto-instrumentation ─────────────────────────────────
# azure-monitor-opentelemetry patches FastAPI request tracking automatically when
# the APPLICATIONINSIGHTS_CONNECTION_STRING env var is present.  Nothing else is
# required — every request outcome, exception, and dependency call is captured.
_APPINSIGHTS_CONNECTION_STRING = os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "")
if _APPINSIGHTS_CONNECTION_STRING:
    try:
        from azure.monitor.opentelemetry import configure_azure_monitor
        configure_azure_monitor(connection_string=_APPINSIGHTS_CONNECTION_STRING)
        logging.getLogger(__name__).info(
            "Azure Monitor OpenTelemetry configured — telemetry flowing to App Insights."
        )
    except ImportError:
        logging.getLogger(__name__).warning(
            "azure-monitor-opentelemetry not installed — App Insights telemetry disabled. "
            "Install it with: pip install azure-monitor-opentelemetry"
        )

# ── Bug flag ──────────────────────────────────────────────────────────────────
# When INTRODUCE_BUG=true the /hello endpoint returns HTTP 500.  App Insights
# records this as a failed_request, which the monitoring KQL in
# monitoring_providers.py will detect and surface as a DefectSignal.
_INTRODUCE_BUG = os.getenv("INTRODUCE_BUG", "false").lower() in ("true", "1", "yes")

logger = logging.getLogger(__name__)
app = FastAPI(title="Hello World POC Service")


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
