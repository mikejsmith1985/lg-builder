"""
Tests for the repo-owned ServiceNow MCP server.
"""

from __future__ import annotations

from mcp_servicenow_server import (
    servicenow_add_comment,
    servicenow_fetch_recent_tickets,
    servicenow_fetch_ticket,
    servicenow_patch_ticket_record,
)


def test_servicenow_fetch_ticket_returns_raw_and_normalized_payloads(monkeypatch):
    """GIVEN a ServiceNow ticket WHEN the MCP tool fetches it THEN raw and normalized payloads are returned."""

    class StubServiceNowApiClient:
        def fetch_ticket(self, ticket_identifier: str):
            assert ticket_identifier == "INC0001"
            return {"number": "INC0001", "short_description": "Test ticket"}

    class StubTicketNormalizer:
        def normalize_ticket(self, raw_ticket_payload):
            assert raw_ticket_payload["number"] == "INC0001"
            return {"title": "Test ticket", "description": "Normalized"}

    monkeypatch.setattr("mcp_servicenow_server.create_service_now_api_client", lambda: StubServiceNowApiClient())
    monkeypatch.setattr("mcp_servicenow_server.create_ticket_normalizer", lambda: StubTicketNormalizer())

    tool_response = servicenow_fetch_ticket("INC0001")

    assert tool_response["raw_ticket_payload"]["number"] == "INC0001"
    assert tool_response["normalized_ticket_payload"]["title"] == "Test ticket"


def test_servicenow_fetch_recent_tickets_delegates_to_api_client(monkeypatch):
    """GIVEN recent ticket polling WHEN the MCP tool runs THEN the underlying ServiceNow client is used."""

    class StubServiceNowApiClient:
        def fetch_recent_tickets(self, limit: int = 10, query: str = "active=true"):
            assert limit == 5
            assert query == "active=true"
            return [{"number": "INC0001"}]

    monkeypatch.setattr("mcp_servicenow_server.create_service_now_api_client", lambda: StubServiceNowApiClient())

    tool_response = servicenow_fetch_recent_tickets(limit=5)

    assert tool_response == [{"number": "INC0001"}]


def test_servicenow_patch_ticket_record_delegates_to_api_client(monkeypatch):
    """GIVEN a write-back request WHEN the MCP tool runs THEN the ServiceNow patch operation is used."""

    class StubServiceNowApiClient:
        def patch_ticket_record(self, ticket_record_identifier: str, field_updates: dict):
            assert ticket_record_identifier == "record-1"
            assert field_updates == {"state": "2"}
            return {"result": "updated"}

    monkeypatch.setattr("mcp_servicenow_server.create_service_now_api_client", lambda: StubServiceNowApiClient())

    tool_response = servicenow_patch_ticket_record("record-1", {"state": "2"})

    assert tool_response == {"result": "updated"}


def test_servicenow_add_comment_delegates_to_api_client(monkeypatch):
    """GIVEN a comment WHEN the MCP tool posts it THEN the ServiceNow add_comment is called."""
    calls: list[tuple[str, str]] = []

    class StubServiceNowApiClient:
        def add_comment(self, ticket_record_identifier: str, comment_text: str) -> None:
            calls.append((ticket_record_identifier, comment_text))

    monkeypatch.setattr("mcp_servicenow_server.create_service_now_api_client", lambda: StubServiceNowApiClient())

    tool_response = servicenow_add_comment("record-1", "Jira issue SBRO-10 moved to In Progress.")

    assert calls == [("record-1", "Jira issue SBRO-10 moved to In Progress.")]
    assert tool_response["ticket_record_identifier"] == "record-1"
    assert tool_response["status"] == "commented"
