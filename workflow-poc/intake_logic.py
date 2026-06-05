"""
ServiceNow intake and normalization logic for SDLC workflow intake.

This module fetches raw ServiceNow tickets through the REST API and normalizes
them into the internal schema expected by downstream agents.
"""

from __future__ import annotations

import base64
import json
import os
import re
from typing import Any, Optional
from urllib import error, parse, request

from integration_adapters import create_service_now_record_client, ensure_rest_mode_for_direct_client


DEFAULT_SERVICENOW_TABLE = "incident"
DEFAULT_SERVICENOW_REQUEST_TIMEOUT_SECONDS = 20
SERVICENOW_INSTANCE_URL_CANDIDATES = (
    "SNOW_DEV_ADMIN_URL",
    "SERVICE_NOW_INSTANCE_URL",
    "SERVICENOW_DEV_URL",
)
SERVICENOW_USERNAME_CANDIDATES = (
    "SNOW_DEV_ADMIN_USERNAME",
    "SERVICE_NOW_USERNAME",
    "SERVICENOW_DEV_USERNAME",
)
SERVICENOW_PASSWORD_CANDIDATES = (
    "SNOW_DEV_ADMIN_PASSWORD",
    "SERVICE_NOW_PASSWORD",
    "SERVICENOW_DEV_PASSWORD",
)
BOILERPLATE_LINE_PREFIXES = (
    "submitted by:",
    "state:",
    "priority:",
    "updated:",
)


class ServiceNowApiError(RuntimeError):
    """Raised when ServiceNow API communication fails."""


class ServiceNowTicketNotFoundError(ServiceNowApiError):
    """Raised when ServiceNow ticket lookup returns no record."""


def _get_first_non_empty_environment_value(variable_names: tuple[str, ...]) -> Optional[str]:
    for variable_name in variable_names:
        variable_value = os.getenv(variable_name)
        if variable_value:
            return variable_value
    return None


def _extract_instance_base_url(instance_value: str) -> str:
    if "/login.do" in instance_value:
        parsed_url = parse.urlparse(instance_value)
        if parsed_url.scheme and parsed_url.netloc:
            return f"{parsed_url.scheme}://{parsed_url.netloc}"
    return instance_value.rstrip("/")


class ServiceNowApiClient:
    """REST client for interacting with ServiceNow ticket records through the Table API."""

    def __init__(
        self,
        instance_url: Optional[str] = None,
        username: Optional[str] = None,
        password: Optional[str] = None,
        table_name: str = DEFAULT_SERVICENOW_TABLE,
    ):
        ensure_rest_mode_for_direct_client("ServiceNowApiClient")
        configured_instance_url = instance_url or _get_first_non_empty_environment_value(
            SERVICENOW_INSTANCE_URL_CANDIDATES
        )
        configured_username = username or _get_first_non_empty_environment_value(
            SERVICENOW_USERNAME_CANDIDATES
        )
        configured_password = password or _get_first_non_empty_environment_value(
            SERVICENOW_PASSWORD_CANDIDATES
        )

        if not configured_instance_url:
            raise ServiceNowApiError("ServiceNow instance URL is not configured in environment.")
        if not configured_username or not configured_password:
            raise ServiceNowApiError("ServiceNow credentials are not configured in environment.")

        self.instance_base_url = _extract_instance_base_url(configured_instance_url)
        self.username = configured_username
        self.password = configured_password
        self.table_name = table_name

    def fetch_ticket(self, ticket_identifier: str) -> dict[str, Any]:
        ticket_query = parse.quote_plus(f"number={ticket_identifier}^ORsys_id={ticket_identifier}")
        endpoint_url = (
            f"{self.instance_base_url}/api/now/table/{self.table_name}"
            f"?sysparm_query={ticket_query}&sysparm_limit=1"
        )

        request_headers = self._build_headers()
        http_request = request.Request(endpoint_url, headers=request_headers, method="GET")

        try:
            with request.urlopen(http_request, timeout=DEFAULT_SERVICENOW_REQUEST_TIMEOUT_SECONDS) as response:
                response_payload = response.read().decode("utf-8")
        except error.HTTPError as http_error:
            if http_error.code == 404:
                raise ServiceNowTicketNotFoundError(f"Ticket '{ticket_identifier}' was not found.") from http_error
            raise ServiceNowApiError(
                f"ServiceNow API request failed with status {http_error.code}."
            ) from http_error
        except error.URLError as url_error:
            raise ServiceNowApiError(f"ServiceNow API connection failed: {url_error.reason}") from url_error

        parsed_response = json.loads(response_payload)
        result_items = parsed_response.get("result", [])
        if not result_items:
            raise ServiceNowTicketNotFoundError(f"Ticket '{ticket_identifier}' was not found.")
        return result_items[0]

    def fetch_recent_tickets(self, limit: int = 10, query: str = "active=true") -> list[dict[str, Any]]:
        encoded_query = parse.quote_plus(query)
        endpoint_url = (
            f"{self.instance_base_url}/api/now/table/{self.table_name}"
            f"?sysparm_query={encoded_query}&sysparm_limit={limit}"
        )
        request_headers = self._build_headers()
        http_request = request.Request(endpoint_url, headers=request_headers, method="GET")

        try:
            with request.urlopen(http_request, timeout=DEFAULT_SERVICENOW_REQUEST_TIMEOUT_SECONDS) as response:
                response_payload = response.read().decode("utf-8")
        except error.HTTPError as http_error:
            raise ServiceNowApiError(
                f"ServiceNow recent-ticket request failed with status {http_error.code}."
            ) from http_error
        except error.URLError as url_error:
            raise ServiceNowApiError(
                f"ServiceNow recent-ticket connection failed: {url_error.reason}"
            ) from url_error

        parsed_response = json.loads(response_payload)
        return parsed_response.get("result", [])

    def patch_ticket_record(self, ticket_record_identifier: str, field_updates: dict[str, Any]) -> dict[str, Any]:
        """Patch one ServiceNow ticket record so workflow state can be written back after DOR passes."""
        encoded_ticket_identifier = parse.quote(ticket_record_identifier, safe="")
        endpoint_url = f"{self.instance_base_url}/api/now/table/{self.table_name}/{encoded_ticket_identifier}"
        request_headers = self._build_headers()
        request_body = json.dumps(field_updates).encode("utf-8")
        http_request = request.Request(endpoint_url, headers=request_headers, data=request_body, method="PATCH")

        try:
            with request.urlopen(http_request, timeout=DEFAULT_SERVICENOW_REQUEST_TIMEOUT_SECONDS) as response:
                response_payload = response.read().decode("utf-8")
        except error.HTTPError as http_error:
            raise ServiceNowApiError(
                f"ServiceNow ticket update failed with status {http_error.code}."
            ) from http_error
        except error.URLError as url_error:
            raise ServiceNowApiError(f"ServiceNow ticket update connection failed: {url_error.reason}") from url_error

        parsed_response = json.loads(response_payload)
        return parsed_response.get("result", {})

    def create_incident(
        self,
        short_description: str,
        description: str = "",
        priority_code: str = "3",
        category: str = "software",
    ) -> dict[str, Any]:
        """Create a new ServiceNow incident record and return the raw API result including number and sys_id."""
        endpoint_url = f"{self.instance_base_url}/api/now/table/{self.table_name}"
        request_headers = self._build_headers()
        incident_payload = {
            "short_description": short_description,
            "description": description,
            "priority": priority_code,
            "category": category,
        }
        request_body = json.dumps(incident_payload).encode("utf-8")
        http_request = request.Request(
            endpoint_url, headers=request_headers, data=request_body, method="POST"
        )

        try:
            with request.urlopen(http_request, timeout=DEFAULT_SERVICENOW_REQUEST_TIMEOUT_SECONDS) as response:
                response_payload = response.read().decode("utf-8")
        except error.HTTPError as http_error:
            raise ServiceNowApiError(
                f"ServiceNow incident creation failed with status {http_error.code}."
            ) from http_error
        except error.URLError as url_error:
            raise ServiceNowApiError(
                f"ServiceNow incident creation connection failed: {url_error.reason}"
            ) from url_error

        parsed_response = json.loads(response_payload)
        return parsed_response.get("result", {})

    def add_comment(self, ticket_record_identifier: str, comment_text: str) -> None:
        """Add a visible comment to a ServiceNow ticket so the requester sees the DOR decision."""
        self.patch_ticket_record(ticket_record_identifier, {"comments": comment_text})

    def _build_headers(self) -> dict[str, str]:
        credentials_bytes = f"{self.username}:{self.password}".encode("utf-8")
        encoded_credentials = base64.b64encode(credentials_bytes).decode("ascii")
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Basic {encoded_credentials}",
        }


class TicketContentNormalizer:
    """Normalize raw ServiceNow payloads into the workflow's internal schema."""

    def normalize_ticket(
        self,
        raw_ticket_payload: dict[str, Any],
        selected_fields: list[dict[str, str]] | None = None,
        display_field_names: list[str] | None = None,
    ) -> dict[str, Any]:
        if selected_fields:
            # Build title from the first display field (or first selected field if no display list).
            title_field = None
            if display_field_names:
                title_field = display_field_names[0]
            else:
                title_field = selected_fields[0]["field_name"]
            title_raw = str(raw_ticket_payload.get(title_field) or raw_ticket_payload.get("number") or "").strip()
            normalized_title = title_raw if title_raw else "Untitled ServiceNow Ticket"

            # Build description by concatenating all selected fields.
            parts = []
            for field_entry in selected_fields:
                fn = field_entry.get("field_name", "")
                fl = field_entry.get("field_label", fn)
                raw_val = str(raw_ticket_payload.get(fn) or "(not set)")
                cleaned = self._clean_description(raw_val)
                parts.append(f"{fl}: {cleaned}")
            normalized_description = "\n".join(parts)
        else:
            normalized_title = self._resolve_title(raw_ticket_payload)
            normalized_description = self._clean_description(
                str(raw_ticket_payload.get("description") or raw_ticket_payload.get("short_description") or "")
            )

        requester_name = self._resolve_requester_name(raw_ticket_payload)
        requester_role = self._resolve_requester_role(raw_ticket_payload)

        return {
            "title": normalized_title,
            "description": normalized_description,
            "priority": self._normalize_priority(raw_ticket_payload.get("priority")),
            "category": str(raw_ticket_payload.get("category") or "uncategorized"),
            "requester_name": requester_name,
            "requester_role": requester_role,
            "additional_metadata": {
                "source_ticket_id": raw_ticket_payload.get("sys_id"),
                "source_ticket_number": raw_ticket_payload.get("number"),
                "source": "ServiceNow",
            },
        }

    def _resolve_title(self, raw_ticket_payload: dict[str, Any]) -> str:
        short_description = str(raw_ticket_payload.get("short_description") or "").strip()
        ticket_number = str(raw_ticket_payload.get("number") or "").strip()
        if short_description:
            return short_description
        if ticket_number:
            return f"Ticket {ticket_number}"
        return "Untitled ServiceNow Ticket"

    def _resolve_requester_name(self, raw_ticket_payload: dict[str, Any]) -> str:
        caller_payload = raw_ticket_payload.get("caller_id") or {}
        opened_by_payload = raw_ticket_payload.get("opened_by") or {}
        return str(
            caller_payload.get("display_value")
            or opened_by_payload.get("display_value")
            or "Unknown Requester"
        )

    def _resolve_requester_role(self, raw_ticket_payload: dict[str, Any]) -> str:
        return str(raw_ticket_payload.get("u_requester_role") or "Unspecified")

    def _normalize_priority(self, raw_priority_value: Any) -> str:
        priority_mapping = {
            "1": "Critical",
            "2": "High",
            "3": "Medium",
            "4": "Low",
            "5": "Planning",
        }
        normalized_priority = str(raw_priority_value or "").strip()
        return priority_mapping.get(normalized_priority, "Medium")

    def _clean_description(self, description_text: str) -> str:
        without_html = re.sub(r"<[^>]+>", " ", description_text)
        normalized_lines = [line.strip() for line in without_html.splitlines() if line.strip()]
        filtered_lines = [
            line
            for line in normalized_lines
            if not line.lower().startswith(BOILERPLATE_LINE_PREFIXES)
        ]
        return " ".join(filtered_lines).strip()


class ServiceNowIntakeOrchestrator:
    """Orchestrates ticket fetch and normalization for intake processing."""

    def __init__(
        self,
        api_client: Optional[ServiceNowApiClient] = None,
        normalizer: Optional[TicketContentNormalizer] = None,
    ):
        self.api_client = api_client
        self.normalizer = normalizer or TicketContentNormalizer()

    def fetch_and_normalize(self, ticket_identifier: str) -> dict[str, Any]:
        active_api_client = self.api_client or create_service_now_record_client()
        raw_ticket_payload = active_api_client.fetch_ticket(ticket_identifier)
        return self.normalizer.normalize_ticket(raw_ticket_payload)
