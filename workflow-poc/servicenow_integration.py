"""
ServiceNow inbound integration for webhook and polling ticket intake.

This module receives ServiceNow tickets, enforces authentication and request-size
security controls, transforms payloads into TicketState, and emits observability logs.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import os
from typing import Any, Optional

from agent_service import SecurityBoundary
from integration_adapters import create_service_now_record_client
from intake_logic import ServiceNowApiClient, TicketContentNormalizer
from schemas import NormalizedTicketData, TicketState, WorkflowStatus

logger = logging.getLogger(__name__)

SERVICENOW_WEBHOOK_SECRET_ENV_CANDIDATES = (
    "SERVICENOW_WEBHOOK_SECRET",
    "SERVICE_NOW_WEBHOOK_SECRET",
)
# Optional ServiceNow custom field that receives the Jira issue key on DOR-ready writeback.
# Set SERVICENOW_JIRA_LINK_FIELD to a field name (e.g. "u_jira_key") to enable the cross-reference.
SERVICENOW_JIRA_LINK_FIELD_ENV_NAME = "SERVICENOW_JIRA_LINK_FIELD"
SERVICE_NOW_READY_STATE_ENVIRONMENT_NAME = "SERVICE_NOW_READY_STATE"
DEFAULT_SERVICE_NOW_READY_STATE = "2"
SERVICE_NOW_REJECTED_STATE_ENVIRONMENT_NAME = "SERVICE_NOW_REJECTED_STATE"
# Default to ServiceNow's standard "Canceled" incident state (8). Canceling moves the
# incident out of the active=true poll, so an auto-rejected ticket stops being re-picked up.
DEFAULT_SERVICE_NOW_REJECTED_STATE = "8"


def _resolve_webhook_secret(candidate_secret: Optional[str]) -> Optional[str]:
    if candidate_secret:
        return candidate_secret
    for candidate_variable_name in SERVICENOW_WEBHOOK_SECRET_ENV_CANDIDATES:
        candidate_variable_value = os.getenv(candidate_variable_name)
        if candidate_variable_value:
            return candidate_variable_value
    return None


class ServiceNowInboundIntegration:
    """Handle ServiceNow webhook and polling intake into TicketState records."""

    def __init__(
        self,
        api_client: Optional[ServiceNowApiClient] = None,
        normalizer: Optional[TicketContentNormalizer] = None,
        security_boundary: Optional[SecurityBoundary] = None,
        webhook_secret: Optional[str] = None,
    ):
        self.api_client = api_client or create_service_now_record_client()
        self.normalizer = normalizer or TicketContentNormalizer()
        self.security_boundary = security_boundary or SecurityBoundary(max_request_size_bytes=1_000_000)
        self.webhook_secret = _resolve_webhook_secret(webhook_secret)

    def receive_webhook_ticket(
        self,
        webhook_payload: dict[str, Any],
        request_headers: dict[str, str],
    ) -> TicketState:
        """Authenticate and process inbound ServiceNow webhook payload."""
        self.security_boundary.validate_request_size(webhook_payload)
        self._authenticate_webhook_payload(webhook_payload, request_headers)
        ticket_state = self._transform_to_ticket_state(webhook_payload, intake_channel="webhook")
        logger.info(
            "ServiceNow ticket received via webhook",
            extra={
                "ticket_id": ticket_state.ticket_id,
                "source_system": ticket_state.source_system,
                "workflow_status": ticket_state.workflow_status,
            },
        )
        return ticket_state

    def poll_recent_tickets(self, limit: int = 10, query: str = "active=true") -> list[TicketState]:
        """Poll ServiceNow for recently active tickets and transform each into TicketState."""
        polled_ticket_payloads = self.api_client.fetch_recent_tickets(limit=limit, query=query)
        transformed_ticket_states: list[TicketState] = []
        for raw_ticket_payload in polled_ticket_payloads:
            ticket_state = self._transform_to_ticket_state(raw_ticket_payload, intake_channel="polling")
            transformed_ticket_states.append(ticket_state)
            logger.info(
                "ServiceNow ticket received via polling",
                extra={
                    "ticket_id": ticket_state.ticket_id,
                    "source_system": ticket_state.source_system,
                    "workflow_status": ticket_state.workflow_status,
                },
            )
        return transformed_ticket_states

    def _authenticate_webhook_payload(
        self,
        webhook_payload: dict[str, Any],
        request_headers: dict[str, str],
    ) -> None:
        if not self.webhook_secret:
            return
        provided_signature = (
            request_headers.get("X-ServiceNow-Signature")
            or request_headers.get("x-servicenow-signature")
            or ""
        ).strip()
        if not provided_signature:
            raise ValueError("Missing ServiceNow webhook signature.")

        payload_bytes = json.dumps(webhook_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        secret_bytes = self.webhook_secret.encode("utf-8")
        expected_signature = hmac.new(secret_bytes, payload_bytes, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(provided_signature, expected_signature):
            raise ValueError("Invalid ServiceNow webhook signature.")

    def _transform_to_ticket_state(
        self,
        raw_ticket_payload: dict[str, Any],
        intake_channel: str,
    ) -> TicketState:
        normalized_ticket_payload = self.normalizer.normalize_ticket(raw_ticket_payload)
        normalized_ticket_data = NormalizedTicketData.model_validate(normalized_ticket_payload)

        received_timestamp = datetime.now(timezone.utc).isoformat()
        ticket_identifier = str(
            raw_ticket_payload.get("number")
            or raw_ticket_payload.get("sys_id")
            or normalized_ticket_data.additional_metadata.get("source_ticket_number")
            or normalized_ticket_data.additional_metadata.get("source_ticket_id")
            or f"unknown-{hash(received_timestamp)}"
        )

        ticket_state = TicketState(
            ticket_id=ticket_identifier,
            raw_title=str(raw_ticket_payload.get("short_description") or normalized_ticket_data.title),
            raw_description=str(raw_ticket_payload.get("description") or normalized_ticket_data.description),
            source_system="ServiceNow",
            received_timestamp=received_timestamp,
            normalized_data=normalized_ticket_data,
            workflow_status=WorkflowStatus.INTAKE,
            created_timestamp=received_timestamp,
            updated_timestamp=received_timestamp,
        )
        ticket_state.audit_log.append(
            {
                "timestamp": received_timestamp,
                "event": "SERVICENOW_TICKET_RECEIVED",
                "details": f"Ticket received via {intake_channel} integration.",
            }
        )
        return ticket_state


class ServiceNowOutboundIntegration:
    """Write workflow decisions back to ServiceNow so ready tickets visibly move toward development."""

    def __init__(
        self,
        api_client: Optional[ServiceNowApiClient] = None,
        ready_state_value: Optional[str] = None,
        rejected_state_value: Optional[str] = None,
    ):
        self.api_client = api_client or create_service_now_record_client()
        self.ready_state_value = ready_state_value or os.getenv(
            SERVICE_NOW_READY_STATE_ENVIRONMENT_NAME,
            DEFAULT_SERVICE_NOW_READY_STATE,
        )
        self.rejected_state_value = rejected_state_value or os.getenv(
            SERVICE_NOW_REJECTED_STATE_ENVIRONMENT_NAME,
            DEFAULT_SERVICE_NOW_REJECTED_STATE,
        )

    def mark_ticket_ready_for_development(
        self,
        ticket_record_identifier: str,
        jira_issue_id: str,
        jira_issue_url: str | None,
    ) -> None:
        """Update the ServiceNow ticket atomically so comment and state never drift apart."""
        comment_lines = ["DOR Met, proceed to dev", f"Jira Issue: {jira_issue_id}"]
        if jira_issue_url:
            comment_lines.append(f"Jira URL: {jira_issue_url}")

        patch_payload: dict[str, Any] = {
            "comments": "\n".join(comment_lines),
            "state": self.ready_state_value,
        }

        # Write the Jira key into a dedicated SNow custom field when the operator configured one.
        snow_jira_link_field = os.getenv(SERVICENOW_JIRA_LINK_FIELD_ENV_NAME, "").strip()
        if snow_jira_link_field:
            patch_payload[snow_jira_link_field] = jira_issue_url or jira_issue_id

        self.api_client.patch_ticket_record(ticket_record_identifier, patch_payload)

    def mark_ticket_auto_rejected(
        self,
        ticket_record_identifier: str,
        rejection_reason: str,
    ) -> None:
        """Record an auto-rejection on the source ticket and move it to the rejected state.

        Used when the workflow gives up on a ticket (e.g. the Product Owner did not respond
        within the SLA). Moving the incident to a non-active state stops the runner from
        re-polling it and makes the terminal decision visible to the requester.
        """
        self.api_client.patch_ticket_record(
            ticket_record_identifier,
            {
                "comments": f"Workflow auto-rejected: {rejection_reason}",
                "state": self.rejected_state_value,
            },
        )
