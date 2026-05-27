"""
Notification adapters for workflow stop events.

The admin console uses these adapters to alert humans when a workflow pauses and to
translate human responses back into the workflow control plane.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Protocol

import requests

from admin_console_models import (
    WorkflowNotificationRouteDefinition,
    WorkflowResponseAction,
    WorkflowStopEvent,
    WorkflowStopResponse,
)


class WorkflowStopNotifier(Protocol):
    """Protocol for anything that can publish a workflow stop notification."""

    def publish_stop_event(
        self,
        stop_event: WorkflowStopEvent,
        notification_route: WorkflowNotificationRouteDefinition,
    ) -> str:
        """Send a stop event to a human-facing channel and return an external reference."""


@dataclass(frozen=True)
class NotificationDispatchResult:
    """Record what happened when a stop event was published."""

    external_reference: str
    route_name: str
    channel_type: str


def build_stop_message(stop_event: WorkflowStopEvent) -> str:
    """Build a concise human-readable stop message for Discord or other tools."""
    message_lines = [
        f"Workflow: {stop_event.workflow_name}",
        f"Stop reason: {stop_event.stop_reason}",
        f"Summary: {stop_event.stop_summary}",
    ]
    if stop_event.checkpoint_id:
        message_lines.append(f"Checkpoint: {stop_event.checkpoint_id}")
    if stop_event.payload:
        message_lines.append(f"Payload: {json.dumps(stop_event.payload, indent=2, sort_keys=True)}")
    message_lines.append("Reply with approve, reject, or modify and your notes.")
    return "\n".join(message_lines)


class DiscordWebhookNotifier:
    """Send workflow stop notifications to a Discord webhook."""

    def __init__(self, webhook_url: str, timeout_seconds: float = 10.0):
        self.webhook_url = webhook_url
        self.timeout_seconds = timeout_seconds

    def publish_stop_event(
        self,
        stop_event: WorkflowStopEvent,
        notification_route: WorkflowNotificationRouteDefinition,
    ) -> str:
        """Send a Discord message and return the webhook response marker."""
        del notification_route
        response = requests.post(
            self.webhook_url,
            json={"content": build_stop_message(stop_event)},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        return f"discord:{response.status_code}"


class ConsoleNotifier:
    """Print stop notifications to stdout for local development and tests."""

    def publish_stop_event(
        self,
        stop_event: WorkflowStopEvent,
        notification_route: WorkflowNotificationRouteDefinition,
    ) -> str:
        """Print the stop notification and return a deterministic reference."""
        print(f"[{notification_route.route_name}] {build_stop_message(stop_event)}")
        return f"console:{stop_event.stop_event_id}"


class NotificationDispatcher:
    """Dispatch stop events through the configured notification route."""

    def __init__(self, notifier: WorkflowStopNotifier):
        self.notifier = notifier

    def dispatch_stop_event(
        self,
        stop_event: WorkflowStopEvent,
        notification_route: WorkflowNotificationRouteDefinition,
    ) -> NotificationDispatchResult:
        """Publish one stop event and summarize the dispatch result."""
        external_reference = self.notifier.publish_stop_event(stop_event, notification_route)
        return NotificationDispatchResult(
            external_reference=external_reference,
            route_name=notification_route.route_name,
            channel_type=notification_route.channel_type,
        )


def build_stop_response(
    stop_event_id: str,
    responder_name: str,
    action: WorkflowResponseAction,
    notes: str,
) -> WorkflowStopResponse:
    """Create a normalized stop response record for persistence."""
    return WorkflowStopResponse(
        stop_event_id=stop_event_id,
        responder_name=responder_name,
        action=action,
        notes=notes,
    )
