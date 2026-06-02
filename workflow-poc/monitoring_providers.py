"""
Pluggable monitoring provider infrastructure for production defect scanning.

Defines the MonitoringProvider protocol so any backend — Azure App Insights,
Datadog, PagerDuty, or a local simulator — can be swapped in without changing
callers. New providers implement MonitoringProvider and register themselves in
create_monitoring_provider(); nothing else in the codebase needs to change.
"""

from __future__ import annotations

import logging
import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import aiohttp

from admin_console_models import ProductionWorkflowConfig

logger = logging.getLogger(__name__)

# ── Provider type constants ────────────────────────────────────────────────────

MONITORING_PROVIDER_SIMULATED = "simulated"
MONITORING_PROVIDER_AZURE_APP_INSIGHTS = "azure_app_insights"

# Environment variable the Forge Vault injects the App Insights API key into.
# The key is intentionally never stored in the database.
AZURE_APP_INSIGHTS_API_KEY_ENV_VAR = "AZURE_APP_INSIGHTS_API_KEY"

# REST API endpoint for querying App Insights via KQL.
AZURE_APP_INSIGHTS_QUERY_URL = "https://api.applicationinsights.io/v1/apps/{app_id}/query"

DEFAULT_QUERY_WINDOW_MINUTES = 30

# KQL template: union exceptions and failed requests over the query window.
# Limit 50 keeps payloads small; the orchestrator downstream only needs signals,
# not a full audit log.
_KQL_DEFECT_QUERY_TEMPLATE = """
union
    (exceptions
     | where timestamp > ago({window}m)
     | project signal_type="exception",
               severity="high",
               description=strcat(type, ": ", outerMessage)),
    (requests
     | where timestamp > ago({window}m)
     | where success == false
     | project signal_type="failed_request",
               severity="medium",
               description=strcat(name, " failed with ", tostring(resultCode)))
| summarize occurrence_count=count() by signal_type, severity, description
| limit 50
"""


# ── Value objects ──────────────────────────────────────────────────────────────

@dataclass
class DefectSignal:
    """A single detected defect signal returned by a monitoring provider scan."""

    signal_type: str           # "exception" | "failed_request" | "simulated_defect" | …
    severity: str              # "low" | "medium" | "high" | "critical"
    description: str
    environment: str
    source_provider: str       # provider_name of the MonitoringProvider that produced this
    raw_data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class MonitoringScanResult:
    """Aggregated result of one monitoring provider scan invocation."""

    has_defects: bool
    defect_signals: List[DefectSignal] = field(default_factory=list)
    # Set when the provider encountered an error but did not raise — callers can
    # log or surface this without blocking the workflow.
    scan_error: Optional[str] = None


# ── Abstract base ──────────────────────────────────────────────────────────────

class MonitoringProvider(ABC):
    """Abstract base class for all pluggable monitoring backends.

    Implementors need only override scan() and provider_name. The factory
    create_monitoring_provider() selects and constructs the right implementor
    based on configuration so callers never instantiate providers directly.
    """

    @abstractmethod
    async def scan(
        self,
        production_run_id: str,
        jira_issue_id: str,
        environment: str,
    ) -> MonitoringScanResult:
        """Scan the given environment for defects related to this deployment run."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Stable identifier for this provider. Used in DefectSignal.source_provider."""


# ── Simulated provider ─────────────────────────────────────────────────────────

class SimulatedMonitoringProvider(MonitoringProvider):
    """Simulated monitoring provider for development, CI, and POC demonstrations.

    Controlled entirely by the SIMULATE_DEFECT environment variable so QA can
    trigger the defect-handling code path without a real production failure.
    """

    @property
    def provider_name(self) -> str:
        """Return the stable provider identifier."""
        return MONITORING_PROVIDER_SIMULATED

    async def scan(
        self,
        production_run_id: str,
        jira_issue_id: str,
        environment: str,
    ) -> MonitoringScanResult:
        """Return a synthetic defect when SIMULATE_DEFECT=true, otherwise clean.

        The env-var check is intentionally case-insensitive so both 'true' and
        'True' work in different shell environments.
        """
        is_simulating = os.environ.get("SIMULATE_DEFECT", "").lower() == "true"

        if not is_simulating:
            logger.debug(
                "SimulatedMonitoringProvider: clean scan for run '%s'", production_run_id
            )
            return MonitoringScanResult(has_defects=False)

        logger.info(
            "SimulatedMonitoringProvider: SIMULATE_DEFECT active — injecting synthetic "
            "defect for run '%s'",
            production_run_id,
        )
        return MonitoringScanResult(
            has_defects=True,
            defect_signals=[
                DefectSignal(
                    signal_type="simulated_defect",
                    severity="medium",
                    description="Simulated defect injected for end-to-end workflow testing",
                    environment=environment,
                    source_provider=self.provider_name,
                )
            ],
        )


# ── Azure Application Insights provider ───────────────────────────────────────

class AzureAppInsightsMonitoringProvider(MonitoringProvider):
    """Queries Azure Application Insights for exceptions and failed HTTP requests.

    Uses the App Insights REST query API (KQL) over HTTPS. The API key is never
    stored here — callers must inject it from the environment (Forge Vault pattern).
    The _perform_api_query method is intentionally separated so unit tests can
    replace it with an AsyncMock without patching aiohttp globally.
    """

    def __init__(
        self,
        app_id: str,
        api_key: str,
        query_window_minutes: int = DEFAULT_QUERY_WINDOW_MINUTES,
    ) -> None:
        """Initialise with App Insights connection details.

        Args:
            app_id: The Application Insights application ID (non-secret, from config).
            api_key: The API key (secret, injected from AZURE_APP_INSIGHTS_API_KEY).
            query_window_minutes: How far back to look for defects. Default 30 minutes.
        """
        self._app_id = app_id
        self._api_key = api_key
        self._query_window_minutes = query_window_minutes

    @property
    def provider_name(self) -> str:
        """Return the stable provider identifier."""
        return MONITORING_PROVIDER_AZURE_APP_INSIGHTS

    async def scan(
        self,
        production_run_id: str,
        jira_issue_id: str,
        environment: str,
    ) -> MonitoringScanResult:
        """Query App Insights for recent exceptions and failed requests.

        Catches all network/API errors and returns has_defects=False with
        scan_error set — the workflow must never stall because of an observability
        outage.
        """
        kql_query = _KQL_DEFECT_QUERY_TEMPLATE.format(window=self._query_window_minutes)

        try:
            response_data = await self._perform_api_query(kql_query)
            return self._parse_response(response_data, environment)
        except Exception as query_exception:
            error_message = str(query_exception)
            logger.error(
                "AzureAppInsightsMonitoringProvider: query failed for run '%s': %s",
                production_run_id,
                error_message,
            )
            return MonitoringScanResult(has_defects=False, scan_error=error_message)

    async def _perform_api_query(self, kql_query: str) -> Dict[str, Any]:
        """Execute a KQL query against the App Insights REST API and return raw JSON.

        Separated from scan() so tests can AsyncMock this method without needing
        to mock the full aiohttp session lifecycle.
        """
        query_url = AZURE_APP_INSIGHTS_QUERY_URL.format(app_id=self._app_id)
        request_headers = {
            "x-api-key": self._api_key,
            "Content-Type": "application/json",
        }

        async with aiohttp.ClientSession() as http_session:
            async with http_session.post(
                query_url,
                headers=request_headers,
                json={"query": kql_query},
            ) as http_response:
                http_response.raise_for_status()
                return await http_response.json()

    def _parse_response(
        self, response_data: Dict[str, Any], environment: str
    ) -> MonitoringScanResult:
        """Convert the raw App Insights API response into a MonitoringScanResult.

        The App Insights query API returns a 'tables' array. Each table has
        'columns' (list of {name, type}) and 'rows' (list of value lists).
        We zip columns and rows so downstream code can use field names.
        """
        tables = response_data.get("tables", [])
        if not tables:
            return MonitoringScanResult(has_defects=False)

        first_table = tables[0]
        column_names = [column_def["name"] for column_def in first_table.get("columns", [])]
        data_rows = first_table.get("rows", [])

        if not data_rows:
            return MonitoringScanResult(has_defects=False)

        detected_signals: List[DefectSignal] = []
        for row_values in data_rows:
            row_dict = dict(zip(column_names, row_values))
            detected_signals.append(
                DefectSignal(
                    signal_type=str(row_dict.get("signal_type", "unknown")),
                    severity=str(row_dict.get("severity", "medium")),
                    description=str(row_dict.get("description", "")),
                    environment=environment,
                    source_provider=self.provider_name,
                    raw_data=row_dict,
                )
            )

        return MonitoringScanResult(has_defects=True, defect_signals=detected_signals)


# ── Factory functions ──────────────────────────────────────────────────────────

def create_monitoring_provider(
    provider_type: str = MONITORING_PROVIDER_SIMULATED,
    app_id: str = "",
    api_key: str = "",
    query_window_minutes: int = DEFAULT_QUERY_WINDOW_MINUTES,
) -> MonitoringProvider:
    """Construct the appropriate MonitoringProvider for the given configuration.

    Falls back to SimulatedMonitoringProvider when Azure credentials are absent so
    the system degrades gracefully rather than raising at startup.
    """
    if provider_type == MONITORING_PROVIDER_AZURE_APP_INSIGHTS:
        if not app_id or not api_key:
            # Credentials missing — log a warning and use the simulated provider so
            # the rest of the workflow continues unimpeded.
            logger.warning(
                "Azure App Insights provider requested but app_id or api_key is empty "
                "— falling back to SimulatedMonitoringProvider"
            )
            return SimulatedMonitoringProvider()
        return AzureAppInsightsMonitoringProvider(
            app_id=app_id,
            api_key=api_key,
            query_window_minutes=query_window_minutes,
        )

    return SimulatedMonitoringProvider()


def create_monitoring_provider_from_config(
    production_config: ProductionWorkflowConfig,
) -> MonitoringProvider:
    """Build a MonitoringProvider directly from a ProductionWorkflowConfig.

    The API key is read from the AZURE_APP_INSIGHTS_API_KEY environment variable
    (never from the database) following the Forge Vault secret-injection pattern
    used throughout this project.
    """
    injected_api_key = os.environ.get(AZURE_APP_INSIGHTS_API_KEY_ENV_VAR, "")

    return create_monitoring_provider(
        provider_type=production_config.monitoring_provider_type,
        app_id=production_config.azure_app_insights_app_id,
        api_key=injected_api_key,
        query_window_minutes=production_config.azure_app_insights_query_window_minutes,
    )
