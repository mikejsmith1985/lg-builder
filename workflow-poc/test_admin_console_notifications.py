"""
Tests for admin-console notification adapters.
"""

from __future__ import annotations

from admin_console_models import WorkflowNotificationRouteDefinition, WorkflowStopEvent, WorkflowResponseAction
from admin_console_notifications import (
    ConsoleNotifier,
    DiscordWebhookNotifier,
    NotificationDispatcher,
    build_stop_message,
    build_stop_response,
)


class _FakeResponse:
    """Minimal response object for webhook tests."""

    def __init__(self, status_code: int):
        self.status_code = status_code

    def raise_for_status(self) -> None:
        return None


def test_build_stop_message_includes_checkpoint_and_reply_instructions():
    """GIVEN stop event data WHEN message is built THEN it includes the important operator context."""
    stop_event = WorkflowStopEvent(
        workflow_name="default",
        stop_reason="waiting_for_review",
        stop_summary="The workflow paused for human input.",
        checkpoint_id="checkpoint_123",
    )

    stop_message = build_stop_message(stop_event)

    assert "workflow: default".lower() in stop_message.lower()
    assert "checkpoint_123" in stop_message
    assert "approve, reject, or modify" in stop_message.lower()


def test_console_notifier_returns_deterministic_reference():
    """GIVEN a stop event WHEN the console notifier runs THEN it returns a stable local reference."""
    notifier = ConsoleNotifier()
    stop_event = WorkflowStopEvent(
        workflow_name="default",
        stop_reason="waiting_for_review",
        stop_summary="Paused for human review.",
    )
    route_definition = WorkflowNotificationRouteDefinition(
        route_name="console",
        channel_type="console",
        destination="stdout",
    )

    external_reference = notifier.publish_stop_event(stop_event, route_definition)

    assert external_reference.startswith("console:")


def test_dispatcher_wraps_publisher_result():
    """GIVEN a notification publisher WHEN a stop event is dispatched THEN the result is summarized."""
    class _StubNotifier:
        def publish_stop_event(self, stop_event, notification_route):
            del stop_event, notification_route
            return "stub:123"

    dispatcher = NotificationDispatcher(_StubNotifier())
    route_definition = WorkflowNotificationRouteDefinition(
        route_name="discord",
        channel_type="discord_webhook",
        destination="https://example.invalid/webhook",
    )

    dispatch_result = dispatcher.dispatch_stop_event(
        WorkflowStopEvent(workflow_name="default", stop_reason="waiting", stop_summary="Paused"),
        route_definition,
    )

    assert dispatch_result.external_reference == "stub:123"
    assert dispatch_result.route_name == "discord"


def test_discord_webhook_notifier_posts_stop_message(monkeypatch):
    """GIVEN a Discord webhook WHEN a stop event is published THEN the webhook receives a message payload."""
    posted_payloads = []

    def fake_post(webhook_url, json, timeout):
        posted_payloads.append({"webhook_url": webhook_url, "json": json, "timeout": timeout})
        return _FakeResponse(status_code=204)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)

    notifier = DiscordWebhookNotifier("https://discord.invalid/webhook")
    route_definition = WorkflowNotificationRouteDefinition(
        route_name="discord",
        channel_type="discord_webhook",
        destination="https://discord.invalid/webhook",
    )
    stop_event = WorkflowStopEvent(
        workflow_name="default",
        stop_reason="waiting_for_review",
        stop_summary="Human response required.",
    )

    external_reference = notifier.publish_stop_event(stop_event, route_definition)

    assert external_reference == "discord:204"
    assert posted_payloads[0]["webhook_url"] == "https://discord.invalid/webhook"
    assert "Human response required." in posted_payloads[0]["json"]["content"]


def test_build_stop_response_preserves_requested_action():
    """GIVEN a stop response WHEN constructed THEN the requested action is preserved."""
    stop_response = build_stop_response(
        stop_event_id="stop_123",
        responder_name="operator",
        action=WorkflowResponseAction.REJECT,
        notes="Please rethink the scope.",
    )

    assert stop_response.action == WorkflowResponseAction.REJECT
    assert stop_response.to_dict()["action"] == "reject"
