"""
Unit tests for the production monitoring watcher (production_monitoring_trigger.py).

The watcher scans a monitoring provider and raises a ServiceNow incident per NEW defect (so the
defect re-enters the existing intake -> SDLC workflow). Tests inject a fake provider + fake
ServiceNow client, so no network/credentials are needed; they verify clean-scan no-op, incident
creation with severity->priority mapping, cross-cycle dedup, and is_enabled gating.
"""

from __future__ import annotations

import pytest

import intake_logic
from monitoring_providers import DefectSignal, MonitoringScanResult
from production_monitoring_trigger import ProductionMonitoringTrigger, SQLiteRaisedDefectRegistry


class _FakeProvider:
    def __init__(self, result: MonitoringScanResult) -> None:
        self._result = result

    async def scan(self, production_run_id, jira_issue_id, environment):
        return self._result


class _FakeSnowClient:
    created: list[dict] = []

    def __init__(self, **kwargs):
        pass

    def create_incident(self, short_description, description="", priority_code="3", category="software"):
        number = f"INC{len(_FakeSnowClient.created) + 1:07d}"
        _FakeSnowClient.created.append({"short": short_description, "priority": priority_code})
        return {"number": number, "sys_id": "sid"}


@pytest.fixture(autouse=True)
def _patch_snow(monkeypatch):
    _FakeSnowClient.created = []
    monkeypatch.setattr(intake_logic, "ServiceNowApiClient", _FakeSnowClient)


def _registry(tmp_path) -> SQLiteRaisedDefectRegistry:
    return SQLiteRaisedDefectRegistry(str(tmp_path / "workflow_state.sqlite3"))


def _defect_result() -> MonitoringScanResult:
    signal = DefectSignal(
        signal_type="failed_request",
        severity="high",
        description="GET /hello failed with 500",
        environment="production",
        source_provider="azure_app_insights",
    )
    return MonitoringScanResult(has_defects=True, defect_signals=[signal])


def _trigger(tmp_path, provider, **overrides):
    kwargs = dict(
        monitoring_provider=provider,
        raised_defect_registry=_registry(tmp_path),
        snow_instance_url="https://example.service-now.com",
        snow_username="u",
        snow_password="p",
        is_active=True,
    )
    kwargs.update(overrides)
    return ProductionMonitoringTrigger(**kwargs)


@pytest.mark.asyncio
async def test_clean_scan_raises_no_incident(tmp_path):
    trigger = _trigger(tmp_path, _FakeProvider(MonitoringScanResult(has_defects=False)))
    assert await trigger.run_cycle() == []
    assert _FakeSnowClient.created == []


@pytest.mark.asyncio
async def test_defect_raises_incident_with_priority_and_dedupes(tmp_path):
    registry = _registry(tmp_path)
    trigger = ProductionMonitoringTrigger(
        monitoring_provider=_FakeProvider(_defect_result()),
        raised_defect_registry=registry,
        snow_instance_url="https://example.service-now.com",
        snow_username="u",
        snow_password="p",
        is_active=True,
    )
    first = await trigger.run_cycle()
    assert len(first) == 1
    assert len(_FakeSnowClient.created) == 1
    assert _FakeSnowClient.created[0]["priority"] == "2"  # high -> 2

    # Same defect next cycle → de-duplicated, no second incident.
    second = await trigger.run_cycle()
    assert second == []
    assert len(_FakeSnowClient.created) == 1


@pytest.mark.asyncio
async def test_scan_error_raises_nothing(tmp_path):
    trigger = _trigger(
        tmp_path, _FakeProvider(MonitoringScanResult(has_defects=False, scan_error="App Insights 503"))
    )
    assert await trigger.run_cycle() == []
    assert _FakeSnowClient.created == []


def test_is_enabled_requires_active_and_snow(tmp_path):
    provider = _FakeProvider(MonitoringScanResult(has_defects=False))
    assert _trigger(tmp_path, provider, is_active=True).is_enabled() is True
    assert _trigger(tmp_path, provider, is_active=False).is_enabled() is False
    assert _trigger(tmp_path, provider, snow_instance_url=None).is_enabled() is False


def test_registry_dedup_persists(tmp_path):
    registry = _registry(tmp_path)
    assert registry.is_raised("sig1") is False
    registry.record_raised("sig1", "INC0000001")
    assert registry.is_raised("sig1") is True
    # Idempotent re-record is a no-op (no error).
    registry.record_raised("sig1", "INC0000001")
    assert registry.is_raised("sig1") is True
