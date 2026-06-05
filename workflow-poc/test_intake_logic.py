"""
Unit tests for ServiceNow intake and normalization logic.

These tests verify API fetch behavior, normalization quality, and error handling.
"""

import json
from pathlib import Path

import pytest

from integration_adapters import IntegrationModeError
from intake_logic import (
    ServiceNowApiError,
    ServiceNowApiClient,
    ServiceNowIntakeOrchestrator,
    ServiceNowTicketNotFoundError,
    TicketContentNormalizer,
)


class StubServiceNowApiClient:
    """Deterministic test stub for ServiceNow API responses."""

    def __init__(self, ticket_payload: dict | None = None, raised_error: Exception | None = None):
        self.ticket_payload = ticket_payload
        self.raised_error = raised_error

    def fetch_ticket(self, ticket_identifier: str) -> dict:
        del ticket_identifier
        if self.raised_error is not None:
            raise self.raised_error
        if self.ticket_payload is None:
            raise ServiceNowTicketNotFoundError("Ticket not found")
        return self.ticket_payload


def _load_sample_raw_ticket() -> dict:
    sample_file_path = Path(__file__).with_name("servicenow_sample_raw_ticket.json")
    return json.loads(sample_file_path.read_text(encoding="utf-8"))


def test_intake_orchestrator_fetches_and_normalizes_ticket():
    """GIVEN a raw ServiceNow payload WHEN processed THEN returns normalized internal schema."""
    raw_ticket_payload = _load_sample_raw_ticket()
    orchestrator = ServiceNowIntakeOrchestrator(
        api_client=StubServiceNowApiClient(ticket_payload=raw_ticket_payload)
    )

    normalized_ticket_data = orchestrator.fetch_and_normalize(ticket_identifier="INC0012456")

    assert normalized_ticket_data["title"]
    assert normalized_ticket_data["description"]
    assert normalized_ticket_data["category"]
    assert normalized_ticket_data["requester_name"] == "Maya Patel"
    assert normalized_ticket_data["additional_metadata"]["source_ticket_number"] == "INC0012456"


def test_normalizer_removes_ui_boilerplate_noise():
    """GIVEN noisy UI text WHEN normalized THEN boilerplate text is removed."""
    raw_ticket_payload = _load_sample_raw_ticket()
    normalizer = TicketContentNormalizer()

    normalized_ticket_data = normalizer.normalize_ticket(raw_ticket_payload)
    description_text = normalized_ticket_data["description"].lower()

    assert "submitted by:" not in description_text
    assert "state:" not in description_text
    assert "priority:" not in description_text
    assert "<div>" not in description_text


def test_intake_orchestrator_handles_missing_ticket_errors():
    """GIVEN missing ServiceNow ticket WHEN fetched THEN raises ticket-not-found error."""
    orchestrator = ServiceNowIntakeOrchestrator(
        api_client=StubServiceNowApiClient(raised_error=ServiceNowTicketNotFoundError("not found"))
    )

    with pytest.raises(ServiceNowTicketNotFoundError):
        orchestrator.fetch_and_normalize(ticket_identifier="INC404")


def test_intake_orchestrator_handles_api_failures():
    """GIVEN ServiceNow API failure WHEN fetched THEN surfaces ServiceNowApiError."""
    orchestrator = ServiceNowIntakeOrchestrator(
        api_client=StubServiceNowApiClient(raised_error=ServiceNowApiError("ServiceNow unavailable"))
    )

    with pytest.raises(ServiceNowApiError):
        orchestrator.fetch_and_normalize(ticket_identifier="INC500")


def test_servicenow_api_client_rejects_mcp_mode(monkeypatch):
    """GIVEN INTEGRATION_MODE=mcp WHEN REST ServiceNow client is created THEN IntegrationModeError is raised."""
    monkeypatch.setenv("INTEGRATION_MODE", "mcp")

    with pytest.raises(IntegrationModeError, match="ServiceNowApiClient uses direct REST calls"):
        ServiceNowApiClient(
            instance_url="https://example.service-now.com",
            username="service-now-user",
            password="service-now-password",
        )


# ── create_incident tests ─────────────────────────────────────────────────────


def _make_rest_mode_client(monkeypatch) -> ServiceNowApiClient:
    """Build a ServiceNowApiClient in REST mode with fake credentials."""
    monkeypatch.setenv("INTEGRATION_MODE", "rest")
    return ServiceNowApiClient(
        instance_url="https://dev275188.service-now.com",
        username="admin",
        password="secret",
    )


def test_create_incident_sends_post_request_with_correct_payload(monkeypatch):
    """GIVEN valid incident fields WHEN create_incident called THEN POST is sent with correct JSON payload."""
    import urllib.request
    from unittest.mock import MagicMock, patch

    client = _make_rest_mode_client(monkeypatch)
    mock_created_record = {
        "sys_id": "abc123",
        "number": "INC0012345",
        "short_description": "Login page error",
    }

    with patch("intake_logic.request.urlopen") as mock_urlopen:
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps({"result": mock_created_record}).encode("utf-8")
        mock_response.__enter__ = lambda s: s
        mock_response.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_response

        result = client.create_incident(
            short_description="Login page error",
            description="Mobile login button unresponsive",
            priority_code="2",
            category="Software",
        )

    assert result["number"] == "INC0012345"
    assert result["sys_id"] == "abc123"

    posted_request = mock_urlopen.call_args[0][0]
    assert posted_request.method == "POST"
    posted_body = json.loads(posted_request.data.decode("utf-8"))
    assert posted_body["short_description"] == "Login page error"
    assert posted_body["description"] == "Mobile login button unresponsive"
    assert posted_body["priority"] == "2"
    assert posted_body["category"] == "Software"


def test_create_incident_uses_correct_table_endpoint(monkeypatch):
    """GIVEN a client with default table WHEN create_incident called THEN POST targets the incident table URL."""
    from unittest.mock import MagicMock, patch

    client = _make_rest_mode_client(monkeypatch)

    with patch("intake_logic.request.urlopen") as mock_urlopen:
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps({"result": {"number": "INC001", "sys_id": "x"}}).encode("utf-8")
        mock_response.__enter__ = lambda s: s
        mock_response.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_response

        client.create_incident(short_description="title", description="desc")

    posted_request = mock_urlopen.call_args[0][0]
    assert "/api/now/table/incident" in posted_request.full_url


def test_create_incident_raises_api_error_on_http_failure(monkeypatch):
    """GIVEN a 401 HTTP error WHEN create_incident called THEN ServiceNowApiError is raised."""
    from unittest.mock import patch
    from urllib.error import HTTPError

    client = _make_rest_mode_client(monkeypatch)

    with patch("intake_logic.request.urlopen", side_effect=HTTPError("url", 401, "Unauthorized", {}, None)):
        with pytest.raises(ServiceNowApiError, match="401"):
            client.create_incident(short_description="title", description="desc")


def test_create_incident_applies_default_priority_and_category(monkeypatch):
    """GIVEN a call with no optional fields WHEN create_incident called THEN defaults are sent in payload."""
    from unittest.mock import MagicMock, patch

    client = _make_rest_mode_client(monkeypatch)

    with patch("intake_logic.request.urlopen") as mock_urlopen:
        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps({"result": {"number": "INC002", "sys_id": "y"}}).encode("utf-8")
        mock_response.__enter__ = lambda s: s
        mock_response.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_response

        client.create_incident(short_description="Quick bug report", description="Something broke")

    posted_body = json.loads(mock_urlopen.call_args[0][0].data.decode("utf-8"))
    assert posted_body["priority"] == "3"  # Medium default
    assert posted_body["category"] == "software"  # Default
