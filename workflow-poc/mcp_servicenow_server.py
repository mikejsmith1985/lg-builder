"""
Expose the workflow's ServiceNow read and write operations through a local MCP server.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from intake_logic import ServiceNowApiClient, TicketContentNormalizer


mcp = FastMCP("DBAI ServiceNow MCP Server", json_response=True)


def create_service_now_api_client() -> ServiceNowApiClient:
    """Create the REST-backed ServiceNow client used behind the MCP boundary."""
    return ServiceNowApiClient()


def create_ticket_normalizer() -> TicketContentNormalizer:
    """Create the workflow normalizer used to shape raw ServiceNow payloads."""
    return TicketContentNormalizer()


@mcp.tool()
def servicenow_fetch_ticket(ticket_identifier: str) -> dict[str, Any]:
    """Fetch one ServiceNow ticket and return both raw and normalized payloads."""
    service_now_api_client = create_service_now_api_client()
    raw_ticket_payload = service_now_api_client.fetch_ticket(ticket_identifier)
    normalized_ticket_payload = create_ticket_normalizer().normalize_ticket(raw_ticket_payload)
    return {
        "raw_ticket_payload": raw_ticket_payload,
        "normalized_ticket_payload": normalized_ticket_payload,
    }


@mcp.tool()
def servicenow_fetch_recent_tickets(limit: int = 10, query: str = "active=true") -> list[dict[str, Any]]:
    """Fetch recently active ServiceNow tickets for the continuous runner poll loop."""
    service_now_api_client = create_service_now_api_client()
    return service_now_api_client.fetch_recent_tickets(limit=limit, query=query)


@mcp.tool()
def servicenow_patch_ticket_record(ticket_record_identifier: str, field_updates: dict[str, Any]) -> dict[str, Any]:
    """Patch a ServiceNow ticket record so write-back can occur through MCP."""
    service_now_api_client = create_service_now_api_client()
    return service_now_api_client.patch_ticket_record(ticket_record_identifier, field_updates)


@mcp.tool()
def servicenow_create_incident(
    short_description: str,
    description: str = "",
    priority_code: str = "3",
    category: str = "software",
) -> dict[str, Any]:
    """
    Create a new ServiceNow incident record and return the created record.

    priority_code maps to ServiceNow's priority field: "1"=Critical, "2"=High,
    "3"=Medium (default), "4"=Low. Returns the raw record including number and sys_id.
    """
    service_now_api_client = create_service_now_api_client()
    return service_now_api_client.create_incident(
        short_description=short_description,
        description=description,
        priority_code=priority_code,
        category=category,
    )


@mcp.tool()
def servicenow_add_comment(ticket_record_identifier: str, comment_text: str) -> dict[str, Any]:
    """Add a visible work-note comment to a ServiceNow record.

    Delegates to patch_ticket_record with the 'comments' field, which is the
    standard ServiceNow REST API pattern for adding a work note visible to
    the requester without changing any other field values.
    """
    service_now_api_client = create_service_now_api_client()
    service_now_api_client.add_comment(ticket_record_identifier, comment_text)
    return {"ticket_record_identifier": ticket_record_identifier, "status": "commented"}


if __name__ == "__main__":
    mcp.run(transport="stdio")
