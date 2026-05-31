"""
Tests for ServiceNow webhook/polling integration and TicketState transformation.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

import pytest

from intake_logic import TicketContentNormalizer
from servicenow_integration import ServiceNowInboundIntegration, ServiceNowOutboundIntegration


class PollingApiClientStub:
    """Stub API client for deterministic polling tests."""

    def __init__(self, ticket_payloads: list[dict]):
        self.ticket_payloads = ticket_payloads

    def fetch_recent_tickets(self, limit: int = 10, query: str = "active=true") -> list[dict]:
        del limit, query
        return self.ticket_payloads


class OutboundApiClientStub:
    """Stub API client that records outbound ServiceNow mutations."""

    def __init__(self):
        self.field_updates: list[tuple[str, dict]] = []

    def patch_ticket_record(self, ticket_record_identifier: str, field_updates: dict) -> dict:
        self.field_updates.append((ticket_record_identifier, field_updates))
        return {"sys_id": ticket_record_identifier, **field_updates}


def _load_servicenow_samples() -> dict:
    sample_file_path = Path(__file__).with_name("servicenow_integration_sample_tickets.json")
    return json.loads(sample_file_path.read_text(encoding="utf-8"))


def _create_signature(payload: dict, secret: str) -> str:
    payload_bytes = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()


def test_webhook_receives_and_transforms_ticket_to_ticket_state():
    """GIVEN webhook payload WHEN processed THEN TicketState is returned with normalized data."""
    sample_payload = _load_servicenow_samples()
    webhook_ticket_payload = sample_payload["webhook_ticket"]
    webhook_secret = "integration-secret"
    webhook_signature = _create_signature(webhook_ticket_payload, webhook_secret)

    integration_handler = ServiceNowInboundIntegration(
        api_client=PollingApiClientStub([]),
        normalizer=TicketContentNormalizer(),
        webhook_secret=webhook_secret,
    )

    ticket_state = integration_handler.receive_webhook_ticket(
        webhook_payload=webhook_ticket_payload,
        request_headers={"X-ServiceNow-Signature": webhook_signature},
    )

    assert ticket_state.ticket_id == "INC0099001"
    assert ticket_state.source_system == "ServiceNow"
    assert ticket_state.normalized_data is not None
    assert ticket_state.normalized_data.requester_name == "Kara Singh"
    assert ticket_state.audit_log[-1]["event"] == "SERVICENOW_TICKET_RECEIVED"


def test_webhook_rejects_invalid_signature():
    """GIVEN webhook secret configured WHEN signature invalid THEN request is rejected."""
    sample_payload = _load_servicenow_samples()
    webhook_ticket_payload = sample_payload["webhook_ticket"]

    integration_handler = ServiceNowInboundIntegration(
        api_client=PollingApiClientStub([]),
        webhook_secret="integration-secret",
    )

    with pytest.raises(ValueError, match="Invalid ServiceNow webhook signature"):
        integration_handler.receive_webhook_ticket(
            webhook_payload=webhook_ticket_payload,
            request_headers={"X-ServiceNow-Signature": "bad-signature"},
        )


def test_polling_receives_tickets_and_transforms_to_ticket_state():
    """GIVEN polling payloads WHEN processed THEN each ticket becomes a TicketState object."""
    sample_payload = _load_servicenow_samples()
    polling_ticket_payloads = sample_payload["polling_tickets"]
    integration_handler = ServiceNowInboundIntegration(
        api_client=PollingApiClientStub(polling_ticket_payloads),
        normalizer=TicketContentNormalizer(),
        webhook_secret=None,
    )

    ticket_states = integration_handler.poll_recent_tickets(limit=5, query="active=true")

    assert len(ticket_states) == 2
    assert ticket_states[0].ticket_id == "INC0099002"
    assert ticket_states[1].ticket_id == "INC0099003"
    assert all(ticket_state.normalized_data is not None for ticket_state in ticket_states)


def test_integration_logs_ticket_arrival_for_observability(caplog):
    """GIVEN inbound webhook WHEN processed THEN arrival log entry is emitted."""
    sample_payload = _load_servicenow_samples()
    webhook_ticket_payload = sample_payload["webhook_ticket"]
    webhook_secret = "integration-secret"
    webhook_signature = _create_signature(webhook_ticket_payload, webhook_secret)
    integration_handler = ServiceNowInboundIntegration(
        api_client=PollingApiClientStub([]),
        webhook_secret=webhook_secret,
    )

    with caplog.at_level("INFO"):
        integration_handler.receive_webhook_ticket(
            webhook_payload=webhook_ticket_payload,
            request_headers={"X-ServiceNow-Signature": webhook_signature},
        )

    assert "ServiceNow ticket received via webhook" in caplog.text


def test_end_to_end_with_sample_servicenow_tickets():
    """GIVEN sample webhook and polling tickets WHEN processed THEN both channels succeed."""
    sample_payload = _load_servicenow_samples()
    integration_handler = ServiceNowInboundIntegration(
        api_client=PollingApiClientStub(sample_payload["polling_tickets"]),
        webhook_secret="integration-secret",
    )
    webhook_signature = _create_signature(
        sample_payload["webhook_ticket"],
        "integration-secret",
    )

    webhook_ticket_state = integration_handler.receive_webhook_ticket(
        webhook_payload=sample_payload["webhook_ticket"],
        request_headers={"X-ServiceNow-Signature": webhook_signature},
    )
    polled_ticket_states = integration_handler.poll_recent_tickets(limit=10)

    assert webhook_ticket_state.ticket_id.startswith("INC")
    assert len(polled_ticket_states) == 2
    assert all(ticket_state.workflow_status == "INTAKE" for ticket_state in polled_ticket_states)


def test_outbound_integration_marks_ticket_ready_for_development():
    """GIVEN a ready ticket WHEN write-back runs THEN ServiceNow gets the DOR-met comment and working state update."""
    outbound_api_client = OutboundApiClientStub()
    outbound_integration = ServiceNowOutboundIntegration(api_client=outbound_api_client)

    outbound_integration.mark_ticket_ready_for_development(
        ticket_record_identifier="sys-id-123",
        jira_issue_id="SBRO-456",
        jira_issue_url="https://example.atlassian.net/browse/SBRO-456",
    )

    assert outbound_api_client.field_updates == [
        (
            "sys-id-123",
            {
                "comments": "DOR Met, proceed to dev\nJira Issue: SBRO-456\nJira URL: https://example.atlassian.net/browse/SBRO-456",
                "state": "2",
            },
        )
    ]


def test_outbound_integration_marks_ticket_auto_rejected():
    """GIVEN an auto-rejected ticket WHEN write-back runs THEN ServiceNow gets the rejection
    comment and is moved to the configured rejected (non-active) state so it leaves the poll."""
    outbound_api_client = OutboundApiClientStub()
    outbound_integration = ServiceNowOutboundIntegration(
        api_client=outbound_api_client, rejected_state_value="8"
    )

    outbound_integration.mark_ticket_auto_rejected(
        ticket_record_identifier="sys-id-789",
        rejection_reason="No Product Owner response within the configured 300-minute SLA.",
    )

    assert outbound_api_client.field_updates == [
        (
            "sys-id-789",
            {
                "comments": "Workflow auto-rejected: No Product Owner response within the configured 300-minute SLA.",
                "state": "8",
            },
        )
    ]


# ── SERVICENOW_JIRA_LINK_FIELD cross-reference ─────────────────────────────────

def test_mark_ready_writes_jira_url_to_custom_snow_field_when_env_var_set(monkeypatch):
    """GIVEN SERVICENOW_JIRA_LINK_FIELD=u_jira_key WHEN marking ready THEN the custom field
    receives the Jira URL alongside the standard comments and state fields."""
    monkeypatch.setenv("SERVICENOW_JIRA_LINK_FIELD", "u_jira_key")
    outbound_api_client = OutboundApiClientStub()
    outbound_integration = ServiceNowOutboundIntegration(api_client=outbound_api_client)

    outbound_integration.mark_ticket_ready_for_development(
        ticket_record_identifier="sys-id-abc",
        jira_issue_id="SDLC-123",
        jira_issue_url="https://example.atlassian.net/browse/SDLC-123",
    )

    assert len(outbound_api_client.field_updates) == 1
    _sys_id, patch_payload = outbound_api_client.field_updates[0]
    assert "u_jira_key" in patch_payload
    assert patch_payload["u_jira_key"] == "https://example.atlassian.net/browse/SDLC-123"


def test_mark_ready_uses_issue_id_as_fallback_when_url_is_none(monkeypatch):
    """GIVEN SERVICENOW_JIRA_LINK_FIELD set and no Jira URL WHEN marking ready THEN
    the custom field falls back to the issue ID."""
    monkeypatch.setenv("SERVICENOW_JIRA_LINK_FIELD", "u_jira_key")
    outbound_api_client = OutboundApiClientStub()
    outbound_integration = ServiceNowOutboundIntegration(api_client=outbound_api_client)

    outbound_integration.mark_ticket_ready_for_development(
        ticket_record_identifier="sys-id-abc",
        jira_issue_id="SDLC-456",
        jira_issue_url=None,
    )

    _sys_id, patch_payload = outbound_api_client.field_updates[0]
    assert patch_payload["u_jira_key"] == "SDLC-456"


def test_mark_ready_does_not_add_custom_field_when_env_var_absent(monkeypatch):
    """GIVEN SERVICENOW_JIRA_LINK_FIELD not set WHEN marking ready THEN the patch payload
    contains only comments and state — no extra custom field."""
    monkeypatch.delenv("SERVICENOW_JIRA_LINK_FIELD", raising=False)
    outbound_api_client = OutboundApiClientStub()
    outbound_integration = ServiceNowOutboundIntegration(api_client=outbound_api_client)

    outbound_integration.mark_ticket_ready_for_development(
        ticket_record_identifier="sys-id-abc",
        jira_issue_id="SDLC-789",
        jira_issue_url="https://example.atlassian.net/browse/SDLC-789",
    )

    _sys_id, patch_payload = outbound_api_client.field_updates[0]
    assert set(patch_payload.keys()) == {"comments", "state"}
