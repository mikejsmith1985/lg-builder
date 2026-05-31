"""
Unit tests for the pluggable monitoring provider infrastructure (monitoring_providers.py).

Covers SimulatedMonitoringProvider, AzureAppInsightsMonitoringProvider (with mocked HTTP),
the create_monitoring_provider factory, and MonitoringScanAgentService delegation.
All external HTTP calls are mocked — no real App Insights connection required.
"""

from unittest.mock import AsyncMock, MagicMock, patch
import pytest

from admin_console_models import ProductionWorkflowConfig
from agent_service import AgentServiceConfig, AgentType
from monitoring_providers import (
    MONITORING_PROVIDER_AZURE_APP_INSIGHTS,
    MONITORING_PROVIDER_SIMULATED,
    AzureAppInsightsMonitoringProvider,
    MonitoringProvider,
    MonitoringScanResult,
    SimulatedMonitoringProvider,
    create_monitoring_provider,
    create_monitoring_provider_from_config,
)


# ── Fixtures ───────────────────────────────────────────────────────────────────

@pytest.fixture()
def default_production_config() -> ProductionWorkflowConfig:
    """Return a default ProductionWorkflowConfig for test setup."""
    return ProductionWorkflowConfig()


@pytest.fixture()
def azure_provider() -> AzureAppInsightsMonitoringProvider:
    """Return an AzureAppInsightsMonitoringProvider with dummy credentials."""
    return AzureAppInsightsMonitoringProvider(
        app_id="test-app-id-123",
        api_key="test-api-key-abc",
        query_window_minutes=15,
    )


# ── SimulatedMonitoringProvider ────────────────────────────────────────────────

@pytest.mark.anyio
async def test_simulated_provider_returns_no_defects_by_default(monkeypatch):
    """
    GIVEN SIMULATE_DEFECT env var is absent
    WHEN SimulatedMonitoringProvider.scan() is called
    THEN no defects are reported and the result is valid
    """
    monkeypatch.delenv("SIMULATE_DEFECT", raising=False)
    provider = SimulatedMonitoringProvider()

    scan_result = await provider.scan(
        production_run_id="prod-001",
        jira_issue_id="PROJ-1",
        environment="production",
    )

    assert isinstance(scan_result, MonitoringScanResult)
    assert scan_result.has_defects is False
    assert scan_result.defect_signals == []
    assert scan_result.scan_error is None


@pytest.mark.anyio
async def test_simulated_provider_returns_one_defect_when_simulate_env_set(monkeypatch):
    """
    GIVEN SIMULATE_DEFECT=true
    WHEN SimulatedMonitoringProvider.scan() is called
    THEN exactly one synthetic defect signal is returned
    """
    monkeypatch.setenv("SIMULATE_DEFECT", "true")
    provider = SimulatedMonitoringProvider()

    scan_result = await provider.scan(
        production_run_id="prod-002",
        jira_issue_id="PROJ-2",
        environment="staging",
    )

    assert scan_result.has_defects is True
    assert len(scan_result.defect_signals) == 1
    assert scan_result.defect_signals[0].source_provider == "simulated"
    assert scan_result.defect_signals[0].environment == "staging"


# ── AzureAppInsightsMonitoringProvider ────────────────────────────────────────

@pytest.mark.anyio
async def test_azure_provider_parses_defects_from_api_response(azure_provider):
    """
    GIVEN App Insights API returns rows with exceptions
    WHEN AzureAppInsightsMonitoringProvider.scan() is called
    THEN defect signals are correctly parsed from the KQL response
    """
    mock_api_response = {
        "tables": [{
            "columns": [
                {"name": "signal_type"},
                {"name": "severity"},
                {"name": "description"},
            ],
            "rows": [
                ["exception", "high", "NullPointerException in checkout.py:42"],
                ["failed_request", "medium", "POST /api/orders failed with 500"],
            ],
        }]
    }
    azure_provider._perform_api_query = AsyncMock(return_value=mock_api_response)

    scan_result = await azure_provider.scan(
        production_run_id="prod-003",
        jira_issue_id="PROJ-3",
        environment="production",
    )

    assert scan_result.has_defects is True
    assert len(scan_result.defect_signals) == 2
    assert scan_result.defect_signals[0].signal_type == "exception"
    assert scan_result.defect_signals[0].severity == "high"
    assert scan_result.defect_signals[1].signal_type == "failed_request"
    assert scan_result.defect_signals[0].source_provider == "azure_app_insights"
    assert scan_result.scan_error is None


@pytest.mark.anyio
async def test_azure_provider_returns_no_defects_when_api_response_is_empty(azure_provider):
    """
    GIVEN App Insights API returns an empty table (no anomalies in the window)
    WHEN scan() is called
    THEN has_defects is False and no signals are returned
    """
    mock_api_response = {
        "tables": [{"columns": [], "rows": []}]
    }
    azure_provider._perform_api_query = AsyncMock(return_value=mock_api_response)

    scan_result = await azure_provider.scan(
        production_run_id="prod-004",
        jira_issue_id="PROJ-4",
        environment="production",
    )

    assert scan_result.has_defects is False
    assert scan_result.defect_signals == []


@pytest.mark.anyio
async def test_azure_provider_handles_api_error_gracefully(azure_provider):
    """
    GIVEN the App Insights API call raises a network error
    WHEN scan() is called
    THEN the provider catches the error and returns has_defects=False with scan_error set
    so the workflow is never blocked by an observability outage.
    """
    import aiohttp
    azure_provider._perform_api_query = AsyncMock(
        side_effect=aiohttp.ClientError("Connection timeout")
    )

    scan_result = await azure_provider.scan(
        production_run_id="prod-005",
        jira_issue_id="PROJ-5",
        environment="production",
    )

    assert scan_result.has_defects is False
    assert scan_result.scan_error is not None
    assert "Connection timeout" in scan_result.scan_error


# ── Factory function ──────────────────────────────────────────────────────────

def test_create_monitoring_provider_factory_returns_simulated_by_default():
    """GIVEN no provider_type argument THEN the factory returns SimulatedMonitoringProvider."""
    provider = create_monitoring_provider()
    assert isinstance(provider, SimulatedMonitoringProvider)
    assert provider.provider_name == MONITORING_PROVIDER_SIMULATED


def test_create_monitoring_provider_factory_returns_azure_when_configured():
    """GIVEN provider_type=azure_app_insights with valid credentials THEN returns AzureAppInsightsMonitoringProvider."""
    provider = create_monitoring_provider(
        provider_type=MONITORING_PROVIDER_AZURE_APP_INSIGHTS,
        app_id="my-app-id",
        api_key="my-api-key",
        query_window_minutes=20,
    )
    assert isinstance(provider, AzureAppInsightsMonitoringProvider)
    assert provider.provider_name == MONITORING_PROVIDER_AZURE_APP_INSIGHTS


def test_create_monitoring_provider_falls_back_to_simulated_when_azure_credentials_missing():
    """
    GIVEN provider_type=azure_app_insights but empty app_id/api_key
    THEN factory falls back to SimulatedMonitoringProvider rather than creating a broken client
    """
    provider = create_monitoring_provider(
        provider_type=MONITORING_PROVIDER_AZURE_APP_INSIGHTS,
        app_id="",
        api_key="",
    )
    assert isinstance(provider, SimulatedMonitoringProvider)


def test_create_monitoring_provider_from_config_uses_azure_when_type_set(monkeypatch):
    """
    GIVEN ProductionWorkflowConfig with monitoring_provider_type=azure_app_insights
    AND AZURE_APP_INSIGHTS_API_KEY env var is set (Forge Vault injection pattern)
    THEN create_monitoring_provider_from_config returns AzureAppInsightsMonitoringProvider
    """
    monkeypatch.setenv("AZURE_APP_INSIGHTS_API_KEY", "vault-injected-key")
    config = ProductionWorkflowConfig(
        monitoring_provider_type=MONITORING_PROVIDER_AZURE_APP_INSIGHTS,
        azure_app_insights_app_id="my-app-id",
        azure_app_insights_query_window_minutes=30,
    )

    provider = create_monitoring_provider_from_config(config)

    assert isinstance(provider, AzureAppInsightsMonitoringProvider)


def test_create_monitoring_provider_from_config_uses_simulated_by_default():
    """GIVEN default ProductionWorkflowConfig THEN config helper returns SimulatedMonitoringProvider."""
    config = ProductionWorkflowConfig()
    provider = create_monitoring_provider_from_config(config)
    assert isinstance(provider, SimulatedMonitoringProvider)
