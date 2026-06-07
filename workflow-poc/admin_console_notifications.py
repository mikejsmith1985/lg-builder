"""
Notification adapters for workflow stop events and HITL checkpoints.

The admin console uses these adapters to alert humans when a workflow pauses and to
translate human responses back into the workflow control plane.

Concrete notifier classes implement two complementary protocols:
  - WorkflowStopNotifier  — publish admin-console WorkflowStopEvent records
  - HITLNotificationAdapter — deliver checkpoint notifications from the HITL coordinator

Each platform (Discord, Teams, Slack, Webex) builds its own message format because
the APIs are not interchangeable: Teams uses MessageCard JSON, Slack uses Block Kit,
Webex uses text/markdown, and Discord uses a plain-text content field.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import os
import time
from typing import TYPE_CHECKING, Any, Protocol

import requests

if TYPE_CHECKING:
    # Imported only for static analysis — at runtime the HITLNotificationAdapter
    # protocol is satisfied structurally (duck typing), so no runtime import is needed.
    from hitl_coordinator import HITLNotificationAdapter, WorkflowCheckpoint

logger = logging.getLogger(__name__)


# ── Platform name constants ────────────────────────────────────────────────────
# These match the channel_type values stored in WorkflowNotificationRouteDefinition.
# Both bare names ("teams") and the webhook-qualified variants ("teams_webhook") are
# accepted so that admin-console-created routes and manually constructed ones both work.
PLATFORM_DISCORD = "discord"
PLATFORM_DISCORD_WEBHOOK = "discord_webhook"
PLATFORM_TEAMS = "teams"
PLATFORM_TEAMS_WEBHOOK = "teams_webhook"
PLATFORM_SLACK = "slack"
PLATFORM_SLACK_WEBHOOK = "slack_webhook"
PLATFORM_WEBEX = "webex"
PLATFORM_WEBEX_WEBHOOK = "webex_webhook"

# The local admin console URL embedded in every notification action button so operators
# can jump directly to the approval UI without hunting for the address.
ADMIN_CONSOLE_BASE_URL = "http://localhost:3000"

# Default HTTP timeout for all outbound webhook POST calls.
WEBHOOK_REQUEST_TIMEOUT_SECONDS = 10.0
DEFAULT_DUPLICATE_CHECKPOINT_COOLDOWN_SECONDS = 120.0

# Optional escalation webhook — when set, SLA tier-1 and auto-reject events are posted here
# in addition to the primary channel. This allows operators to configure a dedicated alert
# channel that cuts through noise (e.g. a #sla-alerts Discord channel).
DISCORD_ESCALATION_WEBHOOK_URL_ENV_NAME = "DISCORD_ESCALATION_WEBHOOK_URL"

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
    """Send workflow stop events and HITL checkpoints to a Discord webhook.

    Implements both WorkflowStopNotifier (for admin-console stop events) and
    HITLNotificationAdapter (for HITL coordinator checkpoint notifications) so a
    single webhook URL covers both notification paths.
    """

    def __init__(self, webhook_url: str, timeout_seconds: float = WEBHOOK_REQUEST_TIMEOUT_SECONDS):
        self.webhook_url = webhook_url
        self.timeout_seconds = timeout_seconds

    # Override the webhook's configured display name so all messages appear as "DBAI Workflow"
    # regardless of what name the webhook was given when it was created in Discord. Without
    # this, a webhook created under a different bot (e.g. "GithubLink") would post all
    # workflow notifications under that bot's identity.
    _DISCORD_DISPLAY_NAME = "DBAI Workflow"

    def publish_stop_event(
        self,
        stop_event: WorkflowStopEvent,
        notification_route: WorkflowNotificationRouteDefinition,
    ) -> str:
        """Send a Discord message and return the webhook response marker."""
        del notification_route
        response = requests.post(
            self.webhook_url,
            json={"content": build_stop_message(stop_event), "username": self._DISCORD_DISPLAY_NAME},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        return f"discord:{response.status_code}"

    def notify_checkpoint_created(self, checkpoint: WorkflowCheckpoint) -> None:
        """Send a Discord message when a workflow checkpoint requires human review."""
        message_text = _build_discord_checkpoint_message(checkpoint)
        response = requests.post(
            self.webhook_url,
            json={"content": message_text, "username": self._DISCORD_DISPLAY_NAME},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()

    def notify_checkpoint_escalated(
        self,
        checkpoint_id: str,
        ticket_id: str,
        task_name: str,
        elapsed_minutes: int,
        escalation_sla_minutes: int,
        question_block: str = "",
    ) -> None:
        """Post a tier-1 escalation alert — the PO has not responded within the response SLA window.

        When ``question_block`` is supplied (the ticket context + the actual Product Owner
        questions that the original HITL notification carried) it is embedded so a senior
        reviewer can resolve the checkpoint by replying *here* — answering the questions or
        saying approve/reject — instead of context-switching to the admin console. The escalation
        reply bridge (which polls this channel) correlates the reply back to the checkpoint via the
        checkpoint id shown below, or via a Discord "Reply" to this message.
        """
        escalation_messages = _build_escalation_messages(
            checkpoint_id=checkpoint_id,
            ticket_id=ticket_id,
            task_name=task_name,
            elapsed_minutes=elapsed_minutes,
            escalation_sla_minutes=escalation_sla_minutes,
            question_block=question_block,
        )
        # Post each chunk in order so a long question list spills into follow-up messages
        # rather than being dropped — the questions are the actionable content of the alert.
        for message_text in escalation_messages:
            response = requests.post(
                self.webhook_url,
                json={"content": message_text, "username": self._DISCORD_DISPLAY_NAME},
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()

    def notify_checkpoint_auto_rejected(
        self,
        checkpoint_id: str,
        ticket_id: str,
        total_minutes: int,
    ) -> None:
        """Post a final auto-rejection notice — the full SLA window has elapsed with no decision."""
        message_text = (
            f"⛔ **AUTO-REJECTED** — SLA expired after {total_minutes} minutes\n"
            f"Checkpoint `{checkpoint_id}` (ticket: {ticket_id}) was automatically rejected "
            f"because no Product Owner decision was received within the configured SLA.\n"
            f"The ServiceNow ticket has been moved to the rejected state.\n"
            f"Review at: {ADMIN_CONSOLE_BASE_URL}"
        )
        response = requests.post(
            self.webhook_url,
            json={"content": message_text, "username": self._DISCORD_DISPLAY_NAME},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()


_BUILD_PRODUCTION_REPLY_INSTRUCTIONS: dict[str, str] = {
    "build_waiting_dev": (
        "↩️ **Reply with your PR URL** — paste the full GitHub/GitLab pull request URL.\n"
        "   Example: `https://github.com/org/repo/pull/123`"
    ),
    "build_waiting_pr_review": (
        "↩️ **Reply with your review decision** — one of:\n"
        "   `approve` — merge this PR\n"
        "   `reject_code` — reject: implementation issue, developer should fix\n"
        "   `reject_requirements` — reject: requirements unclear, route back to intake"
    ),
    # Keyed by the checkpoint task_name the production orchestrator actually creates
    # ("production_waiting_verify"), so the structured "HITL Checkpoint" format (with a parseable
    # Stage token) is used for production verification — not the free-text intake format, which the
    # SimHITL bots cannot parse and which therefore caused production verification to be auto-rejected.
    "production_waiting_verify": (
        "↩️ **Reply with your verification decision** — one of:\n"
        "   `verified` — deployment looks good in production\n"
        "   `issue_found` — there is a problem, do not proceed"
    ),
}


def _build_discord_checkpoint_message(checkpoint: WorkflowCheckpoint) -> str:
    """Build a plain-text Discord message from a workflow checkpoint.

    Discord does not support card formats, so we format the most important fields
    as a compact multi-line string that renders well in both desktop and mobile clients.

    For build and production workflow checkpoints the reply instructions are explicit
    (exact keywords) so DBAI-TestBot and Boss Nass know exactly what to reply.
    For intake checkpoints the existing free-text guidance is used.
    """
    checkpoint_state = _extract_checkpoint_state(checkpoint)
    ticket_context_block = _format_ticket_context_block(checkpoint_state)

    # Build/production checkpoints have structured reply requirements.
    reply_instructions = _BUILD_PRODUCTION_REPLY_INSTRUCTIONS.get(checkpoint.task_name)
    if reply_instructions:
        return (
            "⏸ **HITL Checkpoint — action required**\n"
            f"{ticket_context_block}"
            f"Stage: `{checkpoint.task_name}` | Checkpoint: `{checkpoint.checkpoint_id}`\n"
            f"Agent: {checkpoint.agent_role} | Status: {checkpoint.approval_status}\n"
            f"Review at: {ADMIN_CONSOLE_BASE_URL}\n"
            f"{reply_instructions}"
        )

    # Intake checkpoints use free-text PO guidance.
    question_lines = _format_checkpoint_questions(checkpoint_state.get("po_questions", []))
    return (
        "👋 Hi team — I need Product Owner input before I can continue this workflow.\n"
        f"{ticket_context_block}"
        f"⏸ **Workflow paused:** {checkpoint.task_name}\n"
        f"Checkpoint: `{checkpoint.checkpoint_id}`\n"
        f"Agent: {checkpoint.agent_role} | Status: {checkpoint.approval_status}\n"
        f"Review at: {ADMIN_CONSOLE_BASE_URL}\n"
        "↩️ **Reply naturally** — answer the questions above, share your thoughts, ask for clarification, or give your decision.\n"
        "   The system understands plain language and will follow up if it needs more.\n"
        f"Questions:\n{question_lines}"
    )


def _format_ticket_context_block(checkpoint_state: dict) -> str:
    """Build a compact ticket context header so reviewers know what they are approving."""
    ticket_id = str(checkpoint_state.get("ticket_id") or "").strip()
    raw_title = str(checkpoint_state.get("raw_title") or "").strip()
    raw_description = str(checkpoint_state.get("raw_description") or "").strip()

    if not ticket_id and not raw_title:
        return ""

    header_parts = [part for part in (ticket_id, raw_title) if part]
    header_line = f"📋 **Ticket:** {' — '.join(header_parts)}\n"

    if raw_description:
        # Truncate long descriptions to keep the message scannable on mobile.
        max_description_length = 220
        if len(raw_description) > max_description_length:
            truncated = raw_description[:max_description_length].rsplit(" ", 1)[0] + "…"
        else:
            truncated = raw_description
        description_line = f"> {truncated}\n"
    else:
        description_line = ""

    return f"{header_line}{description_line}\n"


def _extract_checkpoint_state(checkpoint: WorkflowCheckpoint) -> dict[str, object]:
    """Parse the serialized checkpoint state so Discord can show the actual PO questions."""
    try:
        checkpoint_state = json.loads(checkpoint.task_output)
    except json.JSONDecodeError:
        return {}
    if isinstance(checkpoint_state, dict):
        return checkpoint_state
    return {}


def _format_checkpoint_questions(gap_questions: list[str] | object) -> str:
    """Render all clarification questions as a numbered list.

    All questions are shown upfront — the PO sees the full picture and can answer
    whichever ones they have context for rather than discovering more questions later.
    """
    if not isinstance(gap_questions, list) or not gap_questions:
        return "1. No additional clarification questions were generated."

    return "\n".join(
        f"{question_index}. {str(question_text).strip()}"
        for question_index, question_text in enumerate(gap_questions, start=1)
    )


# Discord rejects message content longer than 2000 characters. Keep a small margin and, when
# the escalation message exceeds it, SPLIT across multiple messages rather than truncating —
# the Product Owner questions are the whole point of the alert, so they must never be dropped
# in favour of a "see the console" pointer (that would re-introduce the context switch).
_DISCORD_MAX_CONTENT_LENGTH = 1990


def _checkpoint_state_from_file_payload(checkpoint_payload: dict[str, Any]) -> dict[str, Any]:
    """Recover the ticket context + PO questions from a raw checkpoint *file* payload.

    HITLCoordinator stores the ticket context (ticket_id, raw_title, raw_description, po_questions)
    inside a ``task_output`` JSON string; the reply bridge later also flattens some of those keys
    onto the top level. Merge both so this works against either shape, with the top-level keys
    winning when present.
    """
    checkpoint_state: dict[str, Any] = {}
    raw_task_output = checkpoint_payload.get("task_output")
    if isinstance(raw_task_output, str):
        try:
            parsed_task_output = json.loads(raw_task_output)
            if isinstance(parsed_task_output, dict):
                checkpoint_state.update(parsed_task_output)
        except (json.JSONDecodeError, TypeError):
            pass
    for context_key in ("ticket_id", "raw_title", "raw_description", "po_questions"):
        if checkpoint_payload.get(context_key):
            checkpoint_state[context_key] = checkpoint_payload[context_key]
    return checkpoint_state


def build_escalation_question_block(checkpoint_payload: dict[str, Any]) -> str:
    """Build the actionable body for an escalation alert from a raw checkpoint file payload.

    Returns the ticket context header plus the Product Owner questions the workflow is waiting
    on — the same content the original HITL notification carried — so a senior reviewer can answer
    in the escalation channel directly. Returns "" when no ticket context/questions are found, in
    which case the alert falls back to the plain overdue notice.
    """
    checkpoint_state = _checkpoint_state_from_file_payload(checkpoint_payload)
    if not checkpoint_state:
        return ""
    ticket_context_block = _format_ticket_context_block(checkpoint_state).rstrip("\n")
    po_questions = checkpoint_state.get("po_questions")
    has_questions = isinstance(po_questions, list) and any(str(q).strip() for q in po_questions)
    block_parts: list[str] = []
    if ticket_context_block:
        block_parts.append(ticket_context_block)
    if has_questions:
        block_parts.append(
            "**Questions awaiting an answer:**\n" + _format_checkpoint_questions(po_questions)
        )
    return "\n".join(block_parts)


def _split_text_into_discord_chunks(
    text: str, max_length: int = _DISCORD_MAX_CONTENT_LENGTH
) -> list[str]:
    """Split text into <= max_length chunks, preferring to break on line boundaries.

    All content is preserved across the returned chunks (nothing is dropped), so a long
    escalation message with many questions spills into follow-up messages rather than being
    truncated to a "see the console" pointer. A single line longer than the limit (e.g. one very
    long question) is hard-split as a last resort.
    """
    if len(text) <= max_length:
        return [text]
    chunks: list[str] = []
    current = ""
    for line in text.split("\n"):
        while len(line) > max_length:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:max_length])
            line = line[max_length:]
        candidate = line if not current else f"{current}\n{line}"
        if len(candidate) > max_length:
            if current:
                chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def _build_escalation_messages(
    checkpoint_id: str,
    ticket_id: str,
    task_name: str,
    elapsed_minutes: int,
    escalation_sla_minutes: int,
    question_block: str,
) -> list[str]:
    """Assemble the escalation alert as one or more Discord messages (split if over the limit).

    The footer makes the escalation channel self-serviceable: a senior reviewer replies here and
    the escalation reply bridge resolves the checkpoint, so no context switch to the console is
    required. The checkpoint id appears in BOTH the opening banner and the closing footer so a
    reply correlates back to the checkpoint regardless of which message the reviewer replies to.
    """
    banner = (
        f"🚨 @here **SLA ESCALATION — PRODUCT OWNER RESPONSE OVERDUE**\n"
        f"Checkpoint `{checkpoint_id}` has been waiting for **{elapsed_minutes} minutes** with no response.\n"
        f"Ticket: {ticket_id} | Workflow: {task_name}\n"
    )
    body = f"{question_block.strip()}\n" if question_block and question_block.strip() else ""
    footer = (
        f"↩️ **A senior reviewer can resolve this right here** — reply to this message "
        f"(or include `{checkpoint_id}` in your reply) with your decision: answer the questions, "
        f"say **approve** to proceed, or **reject** with a reason.\n"
        f"Auto-reject fires in **{escalation_sla_minutes} more minutes** if no decision is received.\n"
        f"Or review in the console: {ADMIN_CONSOLE_BASE_URL}"
    )
    return _split_text_into_discord_chunks(f"{banner}{body}{footer}")


class ConsoleNotifier:
    """Print stop events and HITL checkpoint notifications to stdout.

    Implements both WorkflowStopNotifier and HITLNotificationAdapter so it can serve
    as a zero-dependency fallback when no real notification channels are configured.
    """

    def publish_stop_event(
        self,
        stop_event: WorkflowStopEvent,
        notification_route: WorkflowNotificationRouteDefinition,
    ) -> str:
        """Print the stop notification and return a deterministic reference."""
        print(f"[{notification_route.route_name}] {build_stop_message(stop_event)}")
        return f"console:{stop_event.stop_event_id}"

    def notify_checkpoint_created(self, checkpoint: WorkflowCheckpoint) -> None:
        """Print a checkpoint notification to stdout for local development and CI."""
        print(
            f"[HITL checkpoint] id={checkpoint.checkpoint_id} "
            f"task={checkpoint.task_name} status={checkpoint.approval_status}"
        )

    def notify_checkpoint_escalated(
        self,
        checkpoint_id: str,
        ticket_id: str,
        task_name: str,
        elapsed_minutes: int,
        escalation_sla_minutes: int,
        question_block: str = "",
    ) -> None:
        """Print a tier-1 escalation notice to stdout for local development and CI."""
        del question_block  # not rendered to stdout; accepted for interface parity with Discord
        print(
            f"[SLA ESCALATION] checkpoint={checkpoint_id} ticket={ticket_id} "
            f"elapsed={elapsed_minutes}min escalation_window={escalation_sla_minutes}min"
        )

    def notify_checkpoint_auto_rejected(
        self,
        checkpoint_id: str,
        ticket_id: str,
        total_minutes: int,
    ) -> None:
        """Print an auto-rejection notice to stdout for local development and CI."""
        print(
            f"[AUTO-REJECTED] checkpoint={checkpoint_id} ticket={ticket_id} "
            f"after={total_minutes}min"
        )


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


# ── Platform-specific HITL checkpoint notifiers ────────────────────────────────
# Each class implements HITLNotificationAdapter (structurally, via duck typing).
# The message formats differ because every platform has its own JSON schema:
#   - Teams uses MessageCard (legacy connector format with action buttons)
#   - Slack uses Block Kit (structured blocks with interactive elements)
#   - Webex uses text + markdown (dual-field for client compatibility)
# All formats embed an admin console link so operators can immediately navigate
# to the approval dashboard without searching for the URL.


class TeamsWebhookNotifier:
    """Send workflow checkpoint notifications to a Microsoft Teams Incoming Webhook.

    Teams Incoming Webhooks consume the legacy MessageCard format. Cards render with
    a colored border, structured fact tables, and an action button that opens the
    admin console directly — making it easy for operators to find and act on pauses.
    """

    def __init__(self, webhook_url: str, timeout_seconds: float = WEBHOOK_REQUEST_TIMEOUT_SECONDS):
        self._webhook_url = webhook_url
        self._timeout_seconds = timeout_seconds

    def notify_checkpoint_created(self, checkpoint: WorkflowCheckpoint) -> None:
        """POST a Teams MessageCard when a workflow checkpoint requires human review."""
        payload = self._build_teams_payload(checkpoint)
        response = requests.post(self._webhook_url, json=payload, timeout=self._timeout_seconds)
        response.raise_for_status()

    def _build_teams_payload(self, checkpoint: WorkflowCheckpoint) -> dict:
        """Build the Teams MessageCard payload with checkpoint facts and an action button."""
        return {
            "@type": "MessageCard",
            "@context": "http://schema.org/extensions",
            # Orange accent matches the urgency of a paused workflow
            "themeColor": "FF6B00",
            "summary": f"Workflow checkpoint requires review: {checkpoint.task_name}",
            "sections": [
                {
                    "activityTitle": f"Workflow paused: {checkpoint.task_name}",
                    "activitySubtitle": f"Agent: {checkpoint.agent_role}",
                    "facts": [
                        {"name": "Checkpoint ID", "value": checkpoint.checkpoint_id},
                        {"name": "Status", "value": checkpoint.approval_status},
                        {"name": "Timestamp", "value": checkpoint.timestamp},
                    ],
                }
            ],
            "potentialAction": [
                {
                    "@type": "OpenUri",
                    "name": "Open Admin Console",
                    "targets": [{"os": "default", "uri": ADMIN_CONSOLE_BASE_URL}],
                }
            ],
        }


class SlackWebhookNotifier:
    """Send workflow checkpoint notifications to a Slack Incoming Webhook.

    Slack's Block Kit produces structured cards with sections, rich text fields, and
    interactive button elements. The "Review" button links operators directly to the
    admin console so they can approve or reject without leaving Slack.
    """

    def __init__(self, webhook_url: str, timeout_seconds: float = WEBHOOK_REQUEST_TIMEOUT_SECONDS):
        self._webhook_url = webhook_url
        self._timeout_seconds = timeout_seconds

    def notify_checkpoint_created(self, checkpoint: WorkflowCheckpoint) -> None:
        """POST a Slack Block Kit message when a workflow checkpoint requires human review."""
        payload = self._build_slack_payload(checkpoint)
        response = requests.post(self._webhook_url, json=payload, timeout=self._timeout_seconds)
        response.raise_for_status()

    def _build_slack_payload(self, checkpoint: WorkflowCheckpoint) -> dict:
        """Build the Slack Block Kit payload with checkpoint context and a review button."""
        return {
            "blocks": [
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": "\u23f8 Workflow Paused for Review"},
                },
                {
                    "type": "section",
                    "fields": [
                        {"type": "mrkdwn", "text": f"*Workflow:*\n{checkpoint.task_name}"},
                        {"type": "mrkdwn", "text": f"*Agent:*\n{checkpoint.agent_role}"},
                        {"type": "mrkdwn", "text": f"*Status:*\n{checkpoint.approval_status}"},
                        {"type": "mrkdwn", "text": f"*Time:*\n{checkpoint.timestamp}"},
                    ],
                },
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Review"},
                            "url": ADMIN_CONSOLE_BASE_URL,
                            # Primary style gives the button a green accent to draw attention
                            "style": "primary",
                        }
                    ],
                },
            ]
        }


class WebexWebhookNotifier:
    """Send workflow checkpoint notifications to a Webex Incoming Webhook.

    Webex accepts both plain text and markdown in the same payload. We send both:
    the plain text field acts as a fallback for integrations that strip markdown,
    while the markdown field renders rich formatting in the Webex desktop and mobile apps.
    """

    def __init__(self, webhook_url: str, timeout_seconds: float = WEBHOOK_REQUEST_TIMEOUT_SECONDS):
        self._webhook_url = webhook_url
        self._timeout_seconds = timeout_seconds

    def notify_checkpoint_created(self, checkpoint: WorkflowCheckpoint) -> None:
        """POST a Webex message when a workflow checkpoint requires human review."""
        payload = self._build_webex_payload(checkpoint)
        response = requests.post(self._webhook_url, json=payload, timeout=self._timeout_seconds)
        response.raise_for_status()

    def _build_webex_payload(self, checkpoint: WorkflowCheckpoint) -> dict:
        """Build a Webex payload with both plain text and markdown variants."""
        plain_text = (
            f"Workflow paused: {checkpoint.task_name} | "
            f"Checkpoint: {checkpoint.checkpoint_id} | "
            f"Status: {checkpoint.approval_status} | "
            f"Review: {ADMIN_CONSOLE_BASE_URL}"
        )
        markdown_text = (
            f"**Workflow paused for review:** {checkpoint.task_name}\n"
            f"**Checkpoint:** `{checkpoint.checkpoint_id}`\n"
            f"**Agent:** {checkpoint.agent_role}\n"
            f"**Status:** {checkpoint.approval_status}\n"
            f"[Open Admin Console]({ADMIN_CONSOLE_BASE_URL})"
        )
        return {"text": plain_text, "markdown": markdown_text}


# ── Multi-channel fan-out ──────────────────────────────────────────────────────


class MultiChannelNotifier:
    """Dispatch a checkpoint notification to multiple channels in sequence.

    Individual adapter failures are caught and logged without interrupting the remaining
    channels. A broken Teams webhook should never prevent a Slack notification from
    reaching the on-call operator. Each adapter's success or failure is logged so
    operators know exactly which channels delivered the message.
    """

    def __init__(
        self,
        notifiers: list,
        duplicate_checkpoint_cooldown_seconds: float = DEFAULT_DUPLICATE_CHECKPOINT_COOLDOWN_SECONDS,
        seeded_checkpoint_ids: list[str] | None = None,
    ):
        # Accept any list of objects that satisfy HITLNotificationAdapter structurally
        self._notifiers = notifiers
        self._duplicate_checkpoint_cooldown_seconds = max(0.0, duplicate_checkpoint_cooldown_seconds)
        self._checkpoint_dispatch_timestamps: dict[str, float] = {}
        # Pre-populate the cooldown dict so that container restarts do not re-fire
        # notifications for checkpoints that were already dispatched before the restart.
        # The caller passes the IDs of any pending stop events already in the DB so that
        # the cooldown window begins now (not at the original dispatch time — we don't
        # know when that was after a restart, so we treat them as "just dispatched").
        if seeded_checkpoint_ids:
            now = time.monotonic()
            for checkpoint_id in seeded_checkpoint_ids:
                clean_id = str(checkpoint_id).strip()
                if clean_id:
                    self._checkpoint_dispatch_timestamps[clean_id] = now

    def notify_checkpoint_created(self, checkpoint: WorkflowCheckpoint) -> None:
        """Fan out to every configured notifier, isolating individual failures."""
        checkpoint_identifier = str(checkpoint.checkpoint_id).strip()
        if self._should_skip_duplicate_checkpoint_notification(checkpoint_identifier):
            logger.info(
                "Skipping duplicate HITL notification for checkpoint %s within %.1fs cooldown window.",
                checkpoint_identifier,
                self._duplicate_checkpoint_cooldown_seconds,
            )
            return

        for notifier in self._notifiers:
            notifier_class_name = type(notifier).__name__
            try:
                notifier.notify_checkpoint_created(checkpoint)
                logger.info(
                    "HITL notification dispatched via %s for checkpoint %s",
                    notifier_class_name,
                    checkpoint.checkpoint_id,
                )
            except Exception as dispatch_error:
                # Log the failure but continue — other channels must still receive the alert
                logger.warning(
                    "HITL notification failed via %s for checkpoint %s: %s",
                    notifier_class_name,
                    checkpoint.checkpoint_id,
                    dispatch_error,
                )

        if checkpoint_identifier:
            self._checkpoint_dispatch_timestamps[checkpoint_identifier] = time.monotonic()

    def _should_skip_duplicate_checkpoint_notification(self, checkpoint_identifier: str) -> bool:
        """Block duplicate sends for the same checkpoint ID during a short cooldown window."""
        if not checkpoint_identifier or self._duplicate_checkpoint_cooldown_seconds <= 0:
            return False

        now_monotonic_seconds = time.monotonic()
        last_dispatch_timestamp = self._checkpoint_dispatch_timestamps.get(checkpoint_identifier)
        if last_dispatch_timestamp is None:
            return False
        return (now_monotonic_seconds - last_dispatch_timestamp) < self._duplicate_checkpoint_cooldown_seconds


# ── Escalation notifier factory ────────────────────────────────────────────────


def build_escalation_notifier_from_environment() -> DiscordWebhookNotifier | None:
    """Build an escalation-channel notifier from the environment, or None when not configured.

    The escalation webhook is a separate Discord webhook URL (typically pointing to a
    ``#sla-alerts`` channel) that receives tier-1 escalation and auto-reject events.
    When the env var is absent the caller should fall back to a ConsoleNotifier.
    """
    escalation_url = (os.getenv(DISCORD_ESCALATION_WEBHOOK_URL_ENV_NAME) or "").strip()
    if not escalation_url:
        return None
    return DiscordWebhookNotifier(webhook_url=escalation_url)


# ── Factory ────────────────────────────────────────────────────────────────────


class NotifierFactory:
    """Construct the appropriate HITL webhook notifier from a platform name and URL.

    Platform strings come from WorkflowNotificationRouteDefinition.channel_type values
    stored in the admin console SQLite store. The factory accepts both bare names
    ("teams") and the qualified webhook variants ("teams_webhook") to avoid requiring
    strict naming conventions in the admin console UI.
    """

    # Map platform identifiers to their constructor callables.
    # Tuples group aliases so adding a new alias requires touching only one place.
    _PLATFORM_MAP: dict[str, type] = {}  # populated below to avoid forward-reference issues

    @staticmethod
    def create_notifier(platform: str, webhook_url: str) -> HITLNotificationAdapter:
        """Return the correct notifier for the given platform identifier.

        Raises ValueError when the platform string is not recognised so callers
        receive an actionable error rather than a silent no-op.
        """
        normalised_platform = platform.lower().strip()
        if normalised_platform in (PLATFORM_TEAMS, PLATFORM_TEAMS_WEBHOOK):
            return TeamsWebhookNotifier(webhook_url)
        if normalised_platform in (PLATFORM_SLACK, PLATFORM_SLACK_WEBHOOK):
            return SlackWebhookNotifier(webhook_url)
        if normalised_platform in (PLATFORM_WEBEX, PLATFORM_WEBEX_WEBHOOK):
            return WebexWebhookNotifier(webhook_url)
        if normalised_platform in (PLATFORM_DISCORD, PLATFORM_DISCORD_WEBHOOK):
            return DiscordWebhookNotifier(webhook_url)
        raise ValueError(
            f"Unsupported notification platform: {platform!r}. "
            f"Valid values: {PLATFORM_TEAMS}, {PLATFORM_SLACK}, {PLATFORM_WEBEX}, {PLATFORM_DISCORD} "
            f"(with or without the '_webhook' suffix)."
        )
