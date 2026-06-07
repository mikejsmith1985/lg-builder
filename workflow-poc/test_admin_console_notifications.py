"""
Tests for admin-console notification adapters.
"""

from __future__ import annotations

import json
import logging

import pytest

from admin_console_models import WorkflowNotificationRouteDefinition, WorkflowStopEvent, WorkflowResponseAction
import admin_console_notifications
from admin_console_notifications import (
    ADMIN_CONSOLE_BASE_URL,
    ConsoleNotifier,
    DiscordWebhookNotifier,
    MultiChannelNotifier,
    NotificationDispatcher,
    NotifierFactory,
    PLATFORM_DISCORD,
    PLATFORM_DISCORD_WEBHOOK,
    PLATFORM_SLACK,
    PLATFORM_SLACK_WEBHOOK,
    PLATFORM_TEAMS,
    PLATFORM_TEAMS_WEBHOOK,
    PLATFORM_WEBEX,
    PLATFORM_WEBEX_WEBHOOK,
    SlackWebhookNotifier,
    TeamsWebhookNotifier,
    WebexWebhookNotifier,
    build_stop_message,
    build_stop_response,
)


# ── Shared test fixtures ───────────────────────────────────────────────────────


class _FakeResponse:
    """Minimal response object for webhook tests."""

    def __init__(self, status_code: int):
        self.status_code = status_code

    def raise_for_status(self) -> None:
        return None


class _FakeCheckpoint:
    """Minimal WorkflowCheckpoint-compatible object for unit tests.

    Using a plain class avoids importing hitl_coordinator in test scope and
    verifies that the notifiers work via duck-typing as the Protocol requires.
    """

    def __init__(
        self,
        checkpoint_id: str = "cp_test_001",
        task_name: str = "intake_task",
        agent_role: str = "IntakeAgent",
        task_output: str = "Ticket processed.",
        timestamp: str = "2024-01-15T10:30:00",
        approval_status: str = "pending",
    ):
        self.checkpoint_id = checkpoint_id
        self.task_name = task_name
        self.agent_role = agent_role
        self.task_output = task_output
        self.timestamp = timestamp
        self.approval_status = approval_status
        self.requires_human_approval = True


# ── Existing tests (preserved) ────────────────────────────────────────────────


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


def test_discord_checkpoint_message_includes_gap_questions_and_reply_template():
    """GIVEN checkpoint JSON WHEN a Discord message is built THEN the PO questions appear in the text."""
    checkpoint_state = {
        "po_questions": [
            "What is the target launch date?",
            "Which acceptance criteria must the PO confirm?",
        ]
    }
    checkpoint = _FakeCheckpoint(task_output=json.dumps(checkpoint_state))

    message_text = admin_console_notifications._build_discord_checkpoint_message(checkpoint)

    assert "Hi team" in message_text
    # All questions are shown as a flat numbered list — no "Question 1 of N" framing.
    assert "1. What is the target launch date?" in message_text
    assert "2. Which acceptance criteria must the PO confirm?" in message_text
    assert "Question 1 of 2" not in message_text
    assert "checkpoint:" in message_text.lower()
    # The message now invites natural language replies instead of keyword commands.
    assert "Reply naturally" in message_text


def test_production_verification_checkpoint_uses_structured_parseable_format():
    """GIVEN the production-verify checkpoint (task_name 'production_waiting_verify') WHEN a Discord
    message is built THEN it uses the structured 'HITL Checkpoint' format with a parseable Stage token
    and verification reply instructions — NOT the free-text intake format the SimHITL bots cannot parse."""
    checkpoint = _FakeCheckpoint(
        checkpoint_id="production_waiting_verify_20260601_120000_000001",
        task_name="production_waiting_verify",
        agent_role="ProductionWorkflowOrchestrator",
        task_output=json.dumps({}),
    )

    message_text = admin_console_notifications._build_discord_checkpoint_message(checkpoint)

    assert "HITL Checkpoint" in message_text
    assert "Stage: `production_waiting_verify`" in message_text
    assert "Checkpoint: `production_waiting_verify_20260601_120000_000001`" in message_text
    # Verification-specific reply instructions, and NOT the intake "Workflow paused" / "Reply naturally" text.
    assert "verified" in message_text
    assert "issue_found" in message_text
    assert "Workflow paused" not in message_text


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


# ── TeamsWebhookNotifier tests ─────────────────────────────────────────────────


def test_teams_notifier_sends_message_card_type(monkeypatch):
    """GIVEN a Teams webhook WHEN a checkpoint is created THEN the payload uses @type MessageCard."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    notifier = TeamsWebhookNotifier("https://teams.invalid/webhook")

    notifier.notify_checkpoint_created(_FakeCheckpoint())

    assert posted_payloads[0]["@type"] == "MessageCard"


def test_teams_notifier_includes_checkpoint_id_in_facts(monkeypatch):
    """GIVEN a checkpoint WHEN Teams notifier fires THEN checkpoint ID appears in the facts list."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    checkpoint = _FakeCheckpoint(checkpoint_id="cp_abc_123")
    notifier = TeamsWebhookNotifier("https://teams.invalid/webhook")

    notifier.notify_checkpoint_created(checkpoint)

    facts = posted_payloads[0]["sections"][0]["facts"]
    fact_values = [fact["value"] for fact in facts]
    assert "cp_abc_123" in fact_values


# ── MultiChannelNotifier restart-dedup tests ──────────────────────────────────


class _FakeNotifier:
    """Test double that records every checkpoint it was asked to notify."""

    def __init__(self):
        self.notified_checkpoint_ids: list[str] = []

    def notify_checkpoint_created(self, checkpoint) -> None:
        self.notified_checkpoint_ids.append(str(checkpoint.checkpoint_id))


def test_multichannel_notifier_seeds_cooldown_and_suppresses_restart_duplicate():
    """GIVEN a pending checkpoint ID seeded at startup WHEN notify fires for the same ID
    THEN the notification is suppressed — preventing restart-triggered duplicates.
    """
    fake_notifier = _FakeNotifier()
    notifier = MultiChannelNotifier(
        notifiers=[fake_notifier],
        duplicate_checkpoint_cooldown_seconds=120.0,
        seeded_checkpoint_ids=["cp_restart_001"],
    )

    notifier.notify_checkpoint_created(_FakeCheckpoint(checkpoint_id="cp_restart_001"))

    assert fake_notifier.notified_checkpoint_ids == [], (
        "Expected the seeded checkpoint to be suppressed on restart, but it was re-dispatched."
    )


def test_multichannel_notifier_allows_unseeded_checkpoints_through():
    """GIVEN no seeded checkpoint IDs WHEN a new checkpoint arrives THEN it is dispatched normally."""
    fake_notifier = _FakeNotifier()
    notifier = MultiChannelNotifier(
        notifiers=[fake_notifier],
        duplicate_checkpoint_cooldown_seconds=120.0,
        seeded_checkpoint_ids=[],
    )

    notifier.notify_checkpoint_created(_FakeCheckpoint(checkpoint_id="cp_brand_new"))

    assert fake_notifier.notified_checkpoint_ids == ["cp_brand_new"]


def test_multichannel_notifier_seeds_only_named_ids_not_all_checkpoints():
    """GIVEN seeded IDs for cp_A only WHEN cp_B arrives THEN cp_B is dispatched but cp_A is not."""
    fake_notifier = _FakeNotifier()
    notifier = MultiChannelNotifier(
        notifiers=[fake_notifier],
        duplicate_checkpoint_cooldown_seconds=120.0,
        seeded_checkpoint_ids=["cp_A"],
    )

    notifier.notify_checkpoint_created(_FakeCheckpoint(checkpoint_id="cp_A"))
    notifier.notify_checkpoint_created(_FakeCheckpoint(checkpoint_id="cp_B"))

    assert fake_notifier.notified_checkpoint_ids == ["cp_B"], (
        "cp_A should be suppressed (seeded); cp_B should pass through (not seeded)."
    )


def test_multichannel_notifier_works_without_seeded_ids_parameter():
    """GIVEN no seeded_checkpoint_ids kwarg WHEN MultiChannelNotifier is created
    THEN it behaves exactly as before — backward-compatible default.
    """
    fake_notifier = _FakeNotifier()
    notifier = MultiChannelNotifier(notifiers=[fake_notifier])

    notifier.notify_checkpoint_created(_FakeCheckpoint(checkpoint_id="cp_legacy"))

    assert fake_notifier.notified_checkpoint_ids == ["cp_legacy"]


def test_discord_webhook_notifier_posts_username_override(monkeypatch):
    """GIVEN a DiscordWebhookNotifier WHEN a checkpoint notification is posted
    THEN the payload includes username='DBAI Workflow' so it overrides the webhook's
    configured display name (prevents GithubLink or other wrong identities appearing).
    """
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    notifier = DiscordWebhookNotifier("https://discord.invalid/webhook")

    notifier.notify_checkpoint_created(_FakeCheckpoint())

    assert len(posted_payloads) == 1
    assert posted_payloads[0].get("username") == "DBAI Workflow", (
        "Expected 'username' override in Discord webhook payload to prevent GithubLink identity."
    )


def test_teams_notifier_includes_admin_console_action_button(monkeypatch):
    """GIVEN a checkpoint WHEN Teams notifier fires THEN payload includes an OpenUri action for the admin console."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    notifier = TeamsWebhookNotifier("https://teams.invalid/webhook")

    notifier.notify_checkpoint_created(_FakeCheckpoint())

    actions = posted_payloads[0]["potentialAction"]
    assert any(action["@type"] == "OpenUri" for action in actions)
    all_targets = [target["uri"] for action in actions for target in action.get("targets", [])]
    assert ADMIN_CONSOLE_BASE_URL in all_targets


def test_teams_notifier_includes_task_name_and_agent_role(monkeypatch):
    """GIVEN a checkpoint WHEN Teams notifier fires THEN the task name and agent role appear in the card."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    checkpoint = _FakeCheckpoint(task_name="gap_analysis_task", agent_role="GapAgent")
    notifier = TeamsWebhookNotifier("https://teams.invalid/webhook")

    notifier.notify_checkpoint_created(checkpoint)

    card_text = str(posted_payloads[0])
    assert "gap_analysis_task" in card_text
    assert "GapAgent" in card_text


# ── SlackWebhookNotifier tests ─────────────────────────────────────────────────


def test_slack_notifier_sends_blocks_format(monkeypatch):
    """GIVEN a Slack webhook WHEN a checkpoint is created THEN the payload uses Slack Block Kit format."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    notifier = SlackWebhookNotifier("https://slack.invalid/webhook")

    notifier.notify_checkpoint_created(_FakeCheckpoint())

    assert "blocks" in posted_payloads[0]
    assert isinstance(posted_payloads[0]["blocks"], list)


def test_slack_notifier_includes_review_button(monkeypatch):
    """GIVEN a checkpoint WHEN Slack notifier fires THEN an actions block with a review button is included."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    notifier = SlackWebhookNotifier("https://slack.invalid/webhook")

    notifier.notify_checkpoint_created(_FakeCheckpoint())

    blocks = posted_payloads[0]["blocks"]
    action_blocks = [block for block in blocks if block.get("type") == "actions"]
    assert action_blocks, "Expected at least one actions block"
    button_elements = [
        element
        for block in action_blocks
        for element in block.get("elements", [])
        if element.get("type") == "button"
    ]
    assert button_elements, "Expected at least one button element in actions block"


def test_slack_notifier_review_button_links_to_admin_console(monkeypatch):
    """GIVEN a checkpoint WHEN Slack notifier fires THEN the review button URL points to the admin console."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    notifier = SlackWebhookNotifier("https://slack.invalid/webhook")

    notifier.notify_checkpoint_created(_FakeCheckpoint())

    blocks = posted_payloads[0]["blocks"]
    button_urls = [
        element.get("url")
        for block in blocks
        if block.get("type") == "actions"
        for element in block.get("elements", [])
    ]
    assert ADMIN_CONSOLE_BASE_URL in button_urls


def test_slack_notifier_includes_workflow_name_in_section(monkeypatch):
    """GIVEN a checkpoint WHEN Slack notifier fires THEN the task name appears in a section field."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    checkpoint = _FakeCheckpoint(task_name="validator_task")
    notifier = SlackWebhookNotifier("https://slack.invalid/webhook")

    notifier.notify_checkpoint_created(checkpoint)

    payload_text = str(posted_payloads[0])
    assert "validator_task" in payload_text


# ── WebexWebhookNotifier tests ─────────────────────────────────────────────────


def test_webex_notifier_sends_both_text_and_markdown_fields(monkeypatch):
    """GIVEN a Webex webhook WHEN a checkpoint is created THEN the payload includes both text and markdown."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    notifier = WebexWebhookNotifier("https://webex.invalid/webhook")

    notifier.notify_checkpoint_created(_FakeCheckpoint())

    assert "text" in posted_payloads[0]
    assert "markdown" in posted_payloads[0]


def test_webex_notifier_markdown_includes_checkpoint_id(monkeypatch):
    """GIVEN a checkpoint WHEN Webex notifier fires THEN the checkpoint ID appears in the markdown field."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    checkpoint = _FakeCheckpoint(checkpoint_id="cp_xyz_789")
    notifier = WebexWebhookNotifier("https://webex.invalid/webhook")

    notifier.notify_checkpoint_created(checkpoint)

    assert "cp_xyz_789" in posted_payloads[0]["markdown"]


def test_webex_notifier_includes_admin_console_link_in_markdown(monkeypatch):
    """GIVEN a checkpoint WHEN Webex notifier fires THEN the admin console URL appears in the markdown field."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=200)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    notifier = WebexWebhookNotifier("https://webex.invalid/webhook")

    notifier.notify_checkpoint_created(_FakeCheckpoint())

    assert ADMIN_CONSOLE_BASE_URL in posted_payloads[0]["markdown"]


# ── MultiChannelNotifier tests ─────────────────────────────────────────────────


def test_multi_channel_notifier_calls_all_notifiers():
    """GIVEN multiple notifiers WHEN a checkpoint is created THEN every notifier receives it."""
    received_by_first = []
    received_by_second = []

    class _TrackingNotifier:
        def __init__(self, tracker: list):
            self._tracker = tracker

        def notify_checkpoint_created(self, checkpoint):
            self._tracker.append(checkpoint.checkpoint_id)

    multi_notifier = MultiChannelNotifier([
        _TrackingNotifier(received_by_first),
        _TrackingNotifier(received_by_second),
    ])
    checkpoint = _FakeCheckpoint(checkpoint_id="cp_fan_out")

    multi_notifier.notify_checkpoint_created(checkpoint)

    assert received_by_first == ["cp_fan_out"]
    assert received_by_second == ["cp_fan_out"]


def test_multi_channel_notifier_continues_after_one_failure():
    """GIVEN one broken notifier WHEN a checkpoint is created THEN subsequent notifiers still run."""
    received_by_good_notifier = []

    class _BrokenNotifier:
        def notify_checkpoint_created(self, checkpoint):
            raise RuntimeError("Simulated webhook timeout")

    class _HealthyNotifier:
        def notify_checkpoint_created(self, checkpoint):
            received_by_good_notifier.append(checkpoint.checkpoint_id)

    multi_notifier = MultiChannelNotifier([_BrokenNotifier(), _HealthyNotifier()])

    # Should not raise — failures are swallowed and logged
    multi_notifier.notify_checkpoint_created(_FakeCheckpoint(checkpoint_id="cp_resilience"))

    assert received_by_good_notifier == ["cp_resilience"]


def test_multi_channel_notifier_logs_warning_on_failure(caplog):
    """GIVEN a failing notifier WHEN fan-out runs THEN a warning is logged with the failure details."""

    class _BrokenNotifier:
        def notify_checkpoint_created(self, checkpoint):
            raise ConnectionError("Network unreachable")

    multi_notifier = MultiChannelNotifier([_BrokenNotifier()])

    with caplog.at_level(logging.WARNING, logger="admin_console_notifications"):
        multi_notifier.notify_checkpoint_created(_FakeCheckpoint(checkpoint_id="cp_log_check"))

    warning_messages = [record.message for record in caplog.records if record.levelno == logging.WARNING]
    assert any("cp_log_check" in message for message in warning_messages)


def test_multi_channel_notifier_logs_info_on_success(caplog):
    """GIVEN a healthy notifier WHEN fan-out succeeds THEN an info log records the delivery."""

    class _HealthyNotifier:
        def notify_checkpoint_created(self, checkpoint):
            pass  # successful no-op

    multi_notifier = MultiChannelNotifier([_HealthyNotifier()])

    with caplog.at_level(logging.INFO, logger="admin_console_notifications"):
        multi_notifier.notify_checkpoint_created(_FakeCheckpoint(checkpoint_id="cp_success_log"))

    info_messages = [record.message for record in caplog.records if record.levelno == logging.INFO]
    assert any("cp_success_log" in message for message in info_messages)


# ── NotifierFactory tests ──────────────────────────────────────────────────────


def test_notifier_factory_creates_teams_notifier_for_bare_name():
    """GIVEN platform='teams' WHEN factory is called THEN a TeamsWebhookNotifier is returned."""
    notifier = NotifierFactory.create_notifier(PLATFORM_TEAMS, "https://teams.invalid/hook")
    assert isinstance(notifier, TeamsWebhookNotifier)


def test_notifier_factory_creates_teams_notifier_for_webhook_variant():
    """GIVEN platform='teams_webhook' WHEN factory is called THEN a TeamsWebhookNotifier is returned."""
    notifier = NotifierFactory.create_notifier(PLATFORM_TEAMS_WEBHOOK, "https://teams.invalid/hook")
    assert isinstance(notifier, TeamsWebhookNotifier)


def test_notifier_factory_creates_slack_notifier_for_bare_name():
    """GIVEN platform='slack' WHEN factory is called THEN a SlackWebhookNotifier is returned."""
    notifier = NotifierFactory.create_notifier(PLATFORM_SLACK, "https://hooks.slack.invalid/hook")
    assert isinstance(notifier, SlackWebhookNotifier)


def test_notifier_factory_creates_slack_notifier_for_webhook_variant():
    """GIVEN platform='slack_webhook' WHEN factory is called THEN a SlackWebhookNotifier is returned."""
    notifier = NotifierFactory.create_notifier(PLATFORM_SLACK_WEBHOOK, "https://hooks.slack.invalid/hook")
    assert isinstance(notifier, SlackWebhookNotifier)


def test_notifier_factory_creates_webex_notifier_for_bare_name():
    """GIVEN platform='webex' WHEN factory is called THEN a WebexWebhookNotifier is returned."""
    notifier = NotifierFactory.create_notifier(PLATFORM_WEBEX, "https://webexapis.invalid/hook")
    assert isinstance(notifier, WebexWebhookNotifier)


def test_notifier_factory_creates_webex_notifier_for_webhook_variant():
    """GIVEN platform='webex_webhook' WHEN factory is called THEN a WebexWebhookNotifier is returned."""
    notifier = NotifierFactory.create_notifier(PLATFORM_WEBEX_WEBHOOK, "https://webexapis.invalid/hook")
    assert isinstance(notifier, WebexWebhookNotifier)


def test_notifier_factory_creates_discord_notifier_for_bare_name():
    """GIVEN platform='discord' WHEN factory is called THEN a DiscordWebhookNotifier is returned."""
    notifier = NotifierFactory.create_notifier(PLATFORM_DISCORD, "https://discord.invalid/hook")
    assert isinstance(notifier, DiscordWebhookNotifier)


def test_notifier_factory_creates_discord_notifier_for_webhook_variant():
    """GIVEN platform='discord_webhook' WHEN factory is called THEN a DiscordWebhookNotifier is returned."""
    notifier = NotifierFactory.create_notifier(PLATFORM_DISCORD_WEBHOOK, "https://discord.invalid/hook")
    assert isinstance(notifier, DiscordWebhookNotifier)


def test_notifier_factory_raises_value_error_for_unknown_platform():
    """GIVEN an unrecognised platform name WHEN factory is called THEN ValueError is raised with a hint."""
    with pytest.raises(ValueError, match="Unsupported notification platform"):
        NotifierFactory.create_notifier("pagerduty", "https://pagerduty.invalid/hook")


# ── ConsoleNotifier HITL adapter tests ────────────────────────────────────────


def test_console_notifier_prints_checkpoint_info(capsys):
    """GIVEN a checkpoint WHEN ConsoleNotifier.notify_checkpoint_created runs THEN it prints checkpoint info."""
    notifier = ConsoleNotifier()
    checkpoint = _FakeCheckpoint(checkpoint_id="cp_console_test", task_name="test_task")

    notifier.notify_checkpoint_created(checkpoint)

    captured_output = capsys.readouterr().out
    assert "cp_console_test" in captured_output
    assert "test_task" in captured_output


# ── DiscordWebhookNotifier HITL adapter tests ─────────────────────────────────


def test_discord_notifier_posts_checkpoint_message(monkeypatch):
    """GIVEN a Discord webhook WHEN notify_checkpoint_created runs THEN a checkpoint message is posted."""
    posted_payloads = []

    def fake_post(url, json, timeout):
        posted_payloads.append(json)
        return _FakeResponse(status_code=204)

    monkeypatch.setattr("admin_console_notifications.requests.post", fake_post)
    checkpoint = _FakeCheckpoint(checkpoint_id="cp_discord_hitl", task_name="jira_creation_task")
    notifier = DiscordWebhookNotifier("https://discord.invalid/webhook")

    notifier.notify_checkpoint_created(checkpoint)

    assert posted_payloads, "Expected at least one POST to the Discord webhook"
    assert "cp_discord_hitl" in posted_payloads[0]["content"]
    assert "jira_creation_task" in posted_payloads[0]["content"]


def test_multi_channel_notifier_suppresses_duplicate_checkpoint_notifications_within_cooldown():
    """GIVEN a repeated checkpoint WHEN cooldown has not expired THEN duplicate notification is skipped."""
    notified_checkpoint_ids: list[str] = []

    class _RecorderNotifier:
        def notify_checkpoint_created(self, checkpoint):
            notified_checkpoint_ids.append(checkpoint.checkpoint_id)

    multi_notifier = MultiChannelNotifier(
        notifiers=[_RecorderNotifier()],
        duplicate_checkpoint_cooldown_seconds=120,
    )
    checkpoint = _FakeCheckpoint(checkpoint_id="cp_duplicate_guard")

    multi_notifier.notify_checkpoint_created(checkpoint)
    multi_notifier.notify_checkpoint_created(checkpoint)

    assert notified_checkpoint_ids == ["cp_duplicate_guard"]


# ── Escalation notification methods ────────────────────────────────────────────

from admin_console_notifications import (  # noqa: E402
    DISCORD_ESCALATION_WEBHOOK_URL_ENV_NAME,
    build_escalation_notifier_from_environment,
)


def test_discord_notifier_notify_checkpoint_escalated_posts_to_webhook(monkeypatch):
    """GIVEN a DiscordWebhookNotifier WHEN notify_checkpoint_escalated is called
    THEN it POSTs an @here-prefixed escalation message to the webhook URL."""
    posted: list[dict] = []

    def _fake_post(url, json=None, timeout=None):
        posted.append({"url": url, "body": json})

        class _Resp:
            status_code = 204
            def raise_for_status(self): pass

        return _Resp()

    monkeypatch.setattr("admin_console_notifications.requests.post", _fake_post)
    notifier = DiscordWebhookNotifier(webhook_url="https://discord.com/api/webhooks/fake/url")

    notifier.notify_checkpoint_escalated(
        checkpoint_id="cp_escalation_test",
        ticket_id="INC0099001",
        task_name="HITL Review",
        elapsed_minutes=75,
        escalation_sla_minutes=120,
    )

    assert len(posted) == 1
    content = posted[0]["body"]["content"]
    assert "INC0099001" in content
    assert "75" in content or "escalat" in content.lower()


def test_discord_notifier_notify_checkpoint_auto_rejected_posts_to_webhook(monkeypatch):
    """GIVEN a DiscordWebhookNotifier WHEN notify_checkpoint_auto_rejected is called
    THEN it POSTs a final auto-rejected message to the webhook URL."""
    posted: list[dict] = []

    def _fake_post(url, json=None, timeout=None):
        posted.append({"url": url, "body": json})

        class _Resp:
            status_code = 204
            def raise_for_status(self): pass

        return _Resp()

    monkeypatch.setattr("admin_console_notifications.requests.post", _fake_post)
    notifier = DiscordWebhookNotifier(webhook_url="https://discord.com/api/webhooks/fake/url")

    notifier.notify_checkpoint_auto_rejected(
        checkpoint_id="cp_timeout_test",
        ticket_id="INC0099002",
        total_minutes=300,
    )

    assert len(posted) == 1
    content = posted[0]["body"]["content"]
    assert "INC0099002" in content


def test_escalation_question_block_includes_ticket_context_and_questions():
    """GIVEN a raw checkpoint file payload with ticket context + PO questions WHEN the escalation
    question block is built THEN the ticket title and every question appear so a reviewer can answer."""
    checkpoint_payload = {
        "approval_status": "pending",
        "task_output": json.dumps(
            {
                "ticket_id": "INC0012345",
                "raw_title": "Add CSV export to the reporting page",
                "raw_description": "Users want to download the current report as CSV.",
                "po_questions": [
                    "Which columns should the CSV include?",
                    "Should the export respect the active filters?",
                ],
            }
        ),
    }

    block = admin_console_notifications.build_escalation_question_block(checkpoint_payload)

    assert "INC0012345" in block
    assert "Add CSV export to the reporting page" in block
    assert "1. Which columns should the CSV include?" in block
    assert "2. Should the export respect the active filters?" in block


def test_escalation_question_block_empty_when_no_context():
    """GIVEN a checkpoint payload with no ticket context WHEN the block is built THEN it is empty
    so the escalation alert falls back to the plain overdue notice."""
    assert admin_console_notifications.build_escalation_question_block({"approval_status": "pending"}) == ""


def test_escalation_message_embeds_question_block_and_reply_affordance(monkeypatch):
    """GIVEN a question block WHEN notify_checkpoint_escalated fires THEN the posted message contains
    the questions AND a reply-here instruction referencing the checkpoint id (so the escalation
    channel is self-serviceable, not just a pointer to the console)."""
    posted: list[dict] = []

    def _fake_post(url, json=None, timeout=None):
        posted.append({"url": url, "body": json})

        class _Resp:
            status_code = 204
            def raise_for_status(self): pass

        return _Resp()

    monkeypatch.setattr("admin_console_notifications.requests.post", _fake_post)
    notifier = DiscordWebhookNotifier(webhook_url="https://discord.com/api/webhooks/fake/url")

    notifier.notify_checkpoint_escalated(
        checkpoint_id="waiting_po_input_001",
        ticket_id="INC0099001",
        task_name="HITL Review",
        elapsed_minutes=1,
        escalation_sla_minutes=2,
        question_block="📋 **Ticket:** INC0099001 — Add CSV export\n**Questions awaiting an answer:**\n1. Which columns?",
    )

    content = posted[0]["body"]["content"]
    assert "SLA ESCALATION" in content
    assert "1. Which columns?" in content                 # the actual question is inline
    assert "reply to this message" in content.lower()     # self-serviceable affordance
    assert "waiting_po_input_001" in content              # reply-correlation id is shown


def test_escalation_message_falls_back_to_plain_notice_without_question_block(monkeypatch):
    """GIVEN no question block WHEN escalation fires THEN the message still posts with the banner."""
    posted: list[dict] = []

    def _fake_post(url, json=None, timeout=None):
        posted.append(json)

        class _Resp:
            status_code = 204
            def raise_for_status(self): pass

        return _Resp()

    monkeypatch.setattr("admin_console_notifications.requests.post", _fake_post)
    notifier = DiscordWebhookNotifier(webhook_url="https://discord.com/api/webhooks/fake/url")

    notifier.notify_checkpoint_escalated(
        checkpoint_id="cp_no_ctx",
        ticket_id="INC0099003",
        task_name="HITL Review",
        elapsed_minutes=1,
        escalation_sla_minutes=2,
    )

    content = posted[0]["content"]
    assert "SLA ESCALATION" in content
    assert "INC0099003" in content


def test_escalation_message_splits_across_messages_without_dropping_questions(monkeypatch):
    """GIVEN a question block too long for a single Discord message WHEN escalation fires THEN it
    is SPLIT across multiple POSTs that together contain every question — never truncated to a
    'see the console' pointer (which would re-introduce the context switch)."""
    posted: list[dict] = []

    def _fake_post(url, json=None, timeout=None):
        posted.append(json)

        class _Resp:
            status_code = 204
            def raise_for_status(self): pass

        return _Resp()

    monkeypatch.setattr("admin_console_notifications.requests.post", _fake_post)
    notifier = DiscordWebhookNotifier(webhook_url="https://discord.com/api/webhooks/fake/url")

    # 12 long questions — comfortably exceeds the single-message limit.
    questions = [f"{i}. " + ("Please clarify requirement detail " * 12).strip() for i in range(1, 13)]
    long_block = "📋 **Ticket:** INC0099009 — Big feature\n**Questions awaiting an answer:**\n" + "\n".join(questions)

    notifier.notify_checkpoint_escalated(
        checkpoint_id="cp_long",
        ticket_id="INC0099009",
        task_name="HITL Review",
        elapsed_minutes=1,
        escalation_sla_minutes=2,
        question_block=long_block,
    )

    assert len(posted) > 1, "Expected the long message to be split across multiple posts"
    combined = "\n".join(p["content"] for p in posted)
    # Every Discord message stays within the hard limit.
    assert all(len(p["content"]) <= 2000 for p in posted)
    # Every question survives — nothing is dropped.
    for question in questions:
        assert question in combined
    # The drop-to-console fallback text must NOT appear.
    assert "message too long to inline" not in combined
    # Reply affordance + checkpoint id still present for correlation.
    assert "reply to this message" in combined.lower()
    assert "cp_long" in combined


def test_console_notifier_escalation_methods_do_not_raise():
    """GIVEN a ConsoleNotifier WHEN escalation methods are called THEN they run without error."""
    notifier = ConsoleNotifier()
    notifier.notify_checkpoint_escalated(
        checkpoint_id="cp_console", ticket_id="INC0000001",
        task_name="Test", elapsed_minutes=61, escalation_sla_minutes=240,
        question_block="📋 **Ticket:** INC0000001 — Demo",
    )
    notifier.notify_checkpoint_auto_rejected(
        checkpoint_id="cp_console", ticket_id="INC0000001", total_minutes=300,
    )


def test_build_escalation_notifier_from_environment_returns_none_when_env_var_absent(monkeypatch):
    """GIVEN DISCORD_ESCALATION_WEBHOOK_URL not set WHEN building THEN returns None."""
    monkeypatch.delenv(DISCORD_ESCALATION_WEBHOOK_URL_ENV_NAME, raising=False)
    assert build_escalation_notifier_from_environment() is None


def test_build_escalation_notifier_from_environment_returns_notifier_when_env_var_set(monkeypatch):
    """GIVEN DISCORD_ESCALATION_WEBHOOK_URL set WHEN building THEN returns DiscordWebhookNotifier."""
    monkeypatch.setenv(DISCORD_ESCALATION_WEBHOOK_URL_ENV_NAME, "https://discord.com/api/webhooks/esc/token")
    notifier = build_escalation_notifier_from_environment()
    assert isinstance(notifier, DiscordWebhookNotifier)
    assert notifier.webhook_url == "https://discord.com/api/webhooks/esc/token"
