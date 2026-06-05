"""
Discord reply bridge for checkpoint-based human follow-up.

This module polls a Discord channel with a bot token, looks for human replies that
mention a workflow checkpoint id, and writes the response back into the shared
checkpoint file so the workflow runner can resume without a separate UI.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import html
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any

import requests

from admin_console_models import (
    LOG_EVENT_CHECKPOINT_RESOLVED,
    LOG_EVENT_CLARIFICATION_SENT,
    LOG_EVENT_DISCORD_REPLY,
    LOG_EVENT_LLM_CLASSIFIED,
    LOG_LEVEL_INFO,
    LOG_LEVEL_SUCCESS,
    LOG_LEVEL_WARNING,
    WorkflowExecutionLogEntry,
    WorkflowResponseAction,
    WorkflowStopEvent,
    WorkflowStopResponse,
)
from admin_console_store import AdminConsoleStore
from discord_identity import (
    EXPECTED_BOSSBOT_USERNAME,
    EXPECTED_TESTBOT_USERNAME,
    is_sim_hitl_mode,
    verify_bot_identity,
)
from llm_text_client import TextLlmClient, build_text_llm_client_from_environment

logger = logging.getLogger(__name__)

DISCORD_API_BASE_URL = "https://discord.com/api/v10"
DISCORD_MESSAGE_FETCH_LIMIT = 50
DISCORD_REQUEST_TIMEOUT_SECONDS = 10.0
DISCORD_APPROVE_WORD_PATTERN = re.compile(r"\bapprove(?:d)?\b", re.IGNORECASE)
DISCORD_REJECT_WORD_PATTERN = re.compile(r"\breject(?:ed)?\b", re.IGNORECASE)
DISCORD_MODIFY_WORD_PATTERN = re.compile(r"\bmodif(?:y|ied|ying)\b", re.IGNORECASE)
TEAMS_API_BASE_URL = "https://graph.microsoft.com/v1.0"
TEAMS_MESSAGE_FETCH_LIMIT = 50
TEAMS_REQUEST_TIMEOUT_SECONDS = 10.0
HITL_RESPONSE_POLICY_FIRST_RESPONSE_WINS = "first_response_wins"
HITL_RESPONSE_POLICY_LATEST_RESPONSE_WINS = "latest_response_wins"
HITL_RESPONSE_POLICY_PRIMARY_CHANNEL_ONLY = "primary_channel_only"
FINAL_APPROVAL_STATUSES = {"approved", "modified", "rejected"}

# LLM prompt for classifying what a human HITL reply actually means.
_LLM_CLASSIFY_INTENT_PROMPT = (
    "You are interpreting a human reply to a workflow clarification question.\n"
    "Original question: {question}\n"
    "Human reply: {reply}\n\n"
    "Classify the intent with exactly one word:\n"
    "APPROVE — the person is accepting, saying it looks good, or explicitly approving\n"
    "REJECT — the person is declining or says it is out of scope\n"
    "MODIFY — the person is providing additional requirements, constraints, or details\n"
    "CLARIFY — the person is asking for the question to be rephrased or says they do not understand it\n"
    "PENDING — too ambiguous to classify or does not fit any category\n\n"
    "Return only one word, nothing else."
)

# LLM prompt for rephrasing a confusing question in simpler language.
_LLM_REPHRASE_QUESTION_PROMPT = (
    "A business stakeholder does not understand this workflow requirement question:\n"
    "Original question: {question}\n"
    "Their feedback: {feedback}\n\n"
    "Rewrite the question in plain, concrete language a non-technical person would understand. "
    "One or two sentences maximum. Return only the rephrased question, nothing else."
)

_LLM_ANSWER_EMBEDDED_QUESTIONS_PROMPT = (
    "A Product Owner responded to workflow clarification questions about a software ticket.\n\n"
    "Ticket: {title}\n"
    "Description: {description}\n\n"
    "Their response:\n{response}\n\n"
    "Does their response contain any questions they are asking back (genuine questions, not answers)?\n"
    "If YES: answer each question concisely and specifically in the context of this ticket.\n"
    "If NO: respond with exactly the word NONE.\n\n"
    "Format for yes:\n"
    "Q: [their question]\n"
    "A: [your answer specific to this ticket]\n"
)


@dataclass(frozen=True)
class HumanReplyMatch:
    """Capture one human chat reply that maps to a checkpoint resolution."""

    message_id: str
    author_name: str
    content: str
    approval_status: str
    approval_notes: str
    approval_source: str
    approval_timestamp: datetime


class DiscordReplyBridge:
    """Poll Discord for human replies and project them into checkpoint files."""

    def __init__(
        self,
        bot_token: str,
        channel_id: str,
        timeout_seconds: float = DISCORD_REQUEST_TIMEOUT_SECONDS,
        message_fetch_limit: int = DISCORD_MESSAGE_FETCH_LIMIT,
        admin_console_store: AdminConsoleStore | None = None,
        llm_text_client: TextLlmClient | None = None,
        allow_bot_replies: bool = False,
        allow_self_replies: bool = False,
    ):
        self.bot_token = bot_token
        self.channel_id = channel_id
        self.timeout_seconds = timeout_seconds
        self.message_fetch_limit = message_fetch_limit
        self.admin_console_store = admin_console_store
        self.llm_text_client = llm_text_client
        self.allow_bot_replies = allow_bot_replies
        # Single-bot mode: allow the bridge to process replies posted by the same bot account
        # (e.g. a SimHITL auto-reply bot sharing the same token).  Loop risk is negligible
        # because acknowledgment messages never contain a checkpoint ID, so they can't match.
        self.allow_self_replies = allow_self_replies
        self.reply_source_platform = "discord"
        # Track message IDs already handled as clarifications to avoid re-posting on each poll.
        self._processed_clarification_message_ids: set[str] = set()
        # Track (checkpoint_id, reply_message_id) pairs already sent to the LLM classifier, so a
        # stale reply for a still-pending checkpoint is not re-classified on every poll. Without
        # this, leftover replies in the channel (e.g. from a previous run) make an expensive LLM
        # call each cycle and starve the runner's other work.
        self._classified_reply_keys: set[str] = set()
        # Cached bot user ID — populated on first use to exclude self-replies in test mode.
        self._own_bot_user_id: str | None = None

    def _record_log(
        self,
        ticket_id: str,
        level: str,
        event_type: str,
        message: str,
        checkpoint_id: str | None = None,
        actor: str | None = None,
        detail: dict | None = None,
    ) -> None:
        """Write one execution log entry — always non-fatal."""
        if self.admin_console_store is None:
            return
        try:
            self.admin_console_store.record_execution_log_entry(
                WorkflowExecutionLogEntry(
                    ticket_id=ticket_id,
                    level=level,
                    event_type=event_type,
                    message=message,
                    checkpoint_id=checkpoint_id,
                    actor=actor or "discord_bridge",
                    detail=detail or {},
                )
            )
        except Exception as log_error:
            logger.debug("Execution log write failed: %s", log_error)

    def _should_classify_reply(
        self, checkpoint_payload: dict[str, Any], checkpoint_id: str, reply_message_id: str
    ) -> bool:
        """Return False if this exact (checkpoint, reply) pair was already classified.

        This prevents the same stale leftover reply from being re-sent to the LLM on every poll
        (which starved the runner). It deliberately does NOT skip based on the checkpoint's
        resolved status: a NEWER reply (different message id) must still be classified so the
        latest-response / reopen policies in _can_apply_reply can override a prior decision.
        The checkpoint_payload is accepted for future policy use and signature stability.
        """
        return f"{checkpoint_id}:{reply_message_id}" not in self._classified_reply_keys

    def refresh_checkpoint_resolution(self, checkpoint_directory: str, checkpoint_id: str) -> bool:
        """Update a pending checkpoint file from the latest matching Discord reply."""
        logger.debug("Polling Discord for replies to checkpoint %s.", checkpoint_id)
        recent_messages = self._fetch_recent_channel_messages()
        logger.debug(
            "Fetched %d messages from Discord channel for checkpoint %s.",
            len(recent_messages),
            checkpoint_id,
        )
        checkpoint_payload = self._load_checkpoint_payload(checkpoint_directory, checkpoint_id)
        if checkpoint_payload is not None:
            self._sync_pending_stop_event(checkpoint_id, checkpoint_payload)
        matching_reply = self._find_latest_matching_reply(recent_messages, checkpoint_id)
        if matching_reply is None:
            logger.debug("No matching human reply found for checkpoint %s.", checkpoint_id)
            return False

        if checkpoint_payload is None:
            return False

        # Guard against redundant work before the expensive LLM call: skip checkpoints that are
        # already resolved, and skip a (checkpoint, reply) pair that has already been classified
        # (a stale reply for a still-pending checkpoint must not be re-classified every poll).
        if not self._should_classify_reply(checkpoint_payload, checkpoint_id, matching_reply.message_id):
            return False
        self._classified_reply_keys.add(f"{checkpoint_id}:{matching_reply.message_id}")

        # Refine the keyword-derived status with LLM intent classification when an LLM is
        # configured. Returns None for clarification requests and ambiguous messages — the
        # checkpoint stays pending and the bridge keeps polling rather than auto-approving.
        resolved_reply = self._resolve_reply_with_llm(matching_reply, checkpoint_payload, checkpoint_id)
        if resolved_reply is None:
            return False
        matching_reply = resolved_reply

        if not self._can_apply_reply(checkpoint_payload, matching_reply):
            return False

        checkpoint_payload["approval_status"] = matching_reply.approval_status
        checkpoint_payload["approval_notes"] = matching_reply.approval_notes
        checkpoint_payload["approval_source"] = matching_reply.approval_source
        checkpoint_payload["approval_responder_name"] = matching_reply.author_name
        checkpoint_payload["approval_message_id"] = matching_reply.message_id
        checkpoint_payload["approval_updated_at"] = matching_reply.approval_timestamp.isoformat()
        checkpoint_file_path = Path(checkpoint_directory) / f"{checkpoint_id}.json"
        self._write_json_atomically(checkpoint_file_path, checkpoint_payload)
        self._sync_resolved_stop_event(checkpoint_id, checkpoint_payload, matching_reply)
        logger.info(
            "Resolved checkpoint %s from Discord reply %s using status %s.",
            checkpoint_id,
            matching_reply.message_id,
            matching_reply.approval_status,
        )
        ticket_id = str(checkpoint_payload.get("ticket_id") or checkpoint_id).strip()
        self._record_log(
            ticket_id, LOG_LEVEL_SUCCESS, LOG_EVENT_CHECKPOINT_RESOLVED,
            f"Checkpoint resolved by {matching_reply.author_name} — status: {matching_reply.approval_status}",
            checkpoint_id=checkpoint_id,
            actor=matching_reply.author_name,
            detail={
                "approval_status": matching_reply.approval_status,
                "response_preview": matching_reply.content[:300],
                "message_id": matching_reply.message_id,
            },
        )
        # Reply in-thread so the reviewer sees the conversation continue in one place.
        # If the workflow needs more input a new checkpoint will appear in the channel;
        # this acknowledgment bridges the gap so the thread doesn't go silent.
        if matching_reply.approval_status != "rejected":
            # Posted under the WORKFLOW identity (not the PO bot token) so the PO never
            # appears to speak the system's acknowledgment line.
            self.post_workflow_system_message(
                "✅ Got it — processing your response now. "
                "If more input is needed I'll post a follow-up in this channel."
            )
        return True

    def _can_apply_reply(self, checkpoint_payload: dict[str, Any], matching_reply: HumanReplyMatch) -> bool:
        """Check if this reply should be accepted under the configured multi-response policy."""
        response_policy, primary_channel_platform = _load_multi_response_policy_settings(self.admin_console_store)
        if (
            response_policy == HITL_RESPONSE_POLICY_PRIMARY_CHANNEL_ONLY
            and matching_reply.approval_source != primary_channel_platform
        ):
            return False

        current_status = str(checkpoint_payload.get("approval_status", "pending"))
        if current_status not in FINAL_APPROVAL_STATUSES:
            return True

        existing_message_id = str(checkpoint_payload.get("approval_message_id") or "")
        if existing_message_id == matching_reply.message_id:
            return False

        if response_policy == HITL_RESPONSE_POLICY_LATEST_RESPONSE_WINS:
            existing_approval_timestamp = _parse_iso_datetime(str(checkpoint_payload.get("approval_updated_at") or ""))
            if existing_approval_timestamp is None:
                return True
            return matching_reply.approval_timestamp > existing_approval_timestamp
        return False

    def _fetch_own_bot_user_id(self) -> str | None:
        """Resolve and cache the bot's own Discord user ID to prevent self-reply loops."""
        if self._own_bot_user_id is not None:
            return self._own_bot_user_id
        try:
            response = requests.get(
                f"{DISCORD_API_BASE_URL}/users/@me",
                headers={"Authorization": f"Bot {self.bot_token}"},
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            self._own_bot_user_id = str(response.json().get("id") or "")
            return self._own_bot_user_id
        except Exception as fetch_error:
            logger.warning("Could not resolve bot user ID: %s", fetch_error)
            return None

    def _fetch_recent_channel_messages(self) -> list[dict[str, Any]]:
        """Fetch recent channel messages from Discord's REST API."""
        request_headers = {"Authorization": f"Bot {self.bot_token}"}
        request_url = f"{DISCORD_API_BASE_URL}/channels/{self.channel_id}/messages"
        response = requests.get(
            request_url,
            headers=request_headers,
            params={"limit": self.message_fetch_limit},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        return list(response.json())

    def _load_checkpoint_payload(self, checkpoint_directory: str, checkpoint_id: str) -> dict[str, Any] | None:
        checkpoint_file_path = Path(checkpoint_directory) / f"{checkpoint_id}.json"
        if not checkpoint_file_path.exists():
            return None
        return json.loads(checkpoint_file_path.read_text(encoding="utf-8"))

    def _find_latest_matching_reply(
        self,
        recent_messages: list[dict[str, Any]],
        checkpoint_id: str,
    ) -> HumanReplyMatch | None:
        """Pick the most recent human message that references the checkpoint id."""
        own_bot_user_id = self._fetch_own_bot_user_id() if self.allow_bot_replies else None
        for message_payload in recent_messages:
            author_payload = message_payload.get("author") or {}
            author_id = str(author_payload.get("id") or "")
            is_bot = bool(author_payload.get("bot"))
            # Resolve content here so bot-message filters below can read it.
            message_content = str(message_payload.get("content") or "")

            if is_bot:
                # Always skip bridge management messages (clarifications, ack, rephrase)
                # regardless of mode — they are workflow messages, never PO answers.
                if any(
                    message_content.startswith(p)
                    for p in (
                        "✅ Got it",          # ✅ Got it — processing…
                        "I wasn't quite sure",
                        "I wasn't sure what to do",
                        "Let me rephrase:",
                        "I noticed a question",
                    )
                ):
                    continue
                # In single-bot mode (allow_self_replies) skip the own-user exclusion.
                # Otherwise, always skip the bridge's own messages to prevent self-reply loops.
                if not self.allow_self_replies and own_bot_user_id and author_id == own_bot_user_id:
                    continue
                # In normal operation skip all bot messages; in test/sim mode let bots through
                # only when they are threaded replies (have message_reference set).
                # Top-level bot posts are checkpoint notifications, never PO answers.
                if not self.allow_bot_replies:
                    continue
                if not message_payload.get("message_reference"):
                    continue

            # Support both conversational replies (user includes the checkpoint ID in their message)
            # and Discord "Reply" replies (user clicks Reply so the checkpoint ID is in the
            # referenced_message from the bot, not in the new message body).
            referenced_message_content = str(
                (message_payload.get("referenced_message") or {}).get("content") or ""
            )
            checkpoint_id_in_body = checkpoint_id.lower() in message_content.lower()
            checkpoint_id_in_reference = checkpoint_id.lower() in referenced_message_content.lower()
            if not checkpoint_id_in_body and not checkpoint_id_in_reference:
                continue

            approval_status = self._derive_approval_status(message_content)
            approval_notes = self._extract_approval_notes(message_content, checkpoint_id)
            if not approval_notes:
                approval_notes = message_content.strip()

            message_timestamp = _parse_iso_datetime(str(message_payload.get("timestamp") or "")) or datetime.now(
                timezone.utc
            )
            author_name = str(author_payload.get("username") or author_payload.get("global_name") or "discord_user")
            logger.info(
                "Inbound Discord reply for checkpoint %s from %s — keyword status: %s — content: %.120s",
                checkpoint_id,
                author_name,
                approval_status,
                message_content,
            )
            self._record_log(
                checkpoint_id, LOG_LEVEL_INFO, LOG_EVENT_DISCORD_REPLY,
                f"Discord reply received from {author_name}",
                checkpoint_id=checkpoint_id,
                actor=author_name,
                detail={"content_preview": message_content[:300], "keyword_status": approval_status},
            )
            return HumanReplyMatch(
                message_id=str(message_payload.get("id") or ""),
                author_name=author_name,
                content=message_content,
                approval_status=approval_status,
                approval_notes=approval_notes,
                approval_source="discord",
                approval_timestamp=message_timestamp,
            )

        return None

    def _derive_approval_status(self, message_content: str) -> str:
        """Infer the workflow decision from a chat reply using keyword patterns.

        Returns 'pending' when no keyword matches so that unrecognized replies — such as
        "Can you reword that?" — do not silently auto-approve and restart the workflow.
        The LLM classifier in _resolve_reply_with_llm provides a semantic override.
        """
        if DISCORD_REJECT_WORD_PATTERN.search(message_content):
            return "rejected"
        if DISCORD_MODIFY_WORD_PATTERN.search(message_content):
            return "modified"
        if DISCORD_APPROVE_WORD_PATTERN.search(message_content):
            return "approved"
        return "pending"

    def _extract_approval_notes(self, message_content: str, checkpoint_id: str) -> str:
        """Remove the checkpoint reference so only the human answer is stored."""
        stripped_content = re.sub(
            rf"(?i)\bcheckpoint[:\s`-]*{re.escape(checkpoint_id)}\b",
            "",
            message_content,
        )
        stripped_content = DISCORD_APPROVE_WORD_PATTERN.sub("", stripped_content)
        stripped_content = DISCORD_REJECT_WORD_PATTERN.sub("", stripped_content)
        stripped_content = DISCORD_MODIFY_WORD_PATTERN.sub("", stripped_content)
        return " ".join(stripped_content.split()).strip(" :-`")

    def _write_json_atomically(self, target_path: Path, payload: dict[str, Any]) -> None:
        """Write the checkpoint update atomically so the runner never reads a partial file."""
        target_directory = target_path.parent
        target_directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target_directory),
            delete=False,
            suffix=".tmp",
        ) as temporary_file:
            json.dump(payload, temporary_file, indent=2, sort_keys=True)
            temporary_file.write("\n")
            temporary_file_path = Path(temporary_file.name)
        os.replace(temporary_file_path, target_path)

    def _sync_pending_stop_event(self, checkpoint_id: str, checkpoint_payload: dict[str, Any]) -> None:
        """Create or refresh the pending stop event so the admin UI can see Discord questions.

        The checkpoint file stores ticket context (ticket_id, raw_title, po_questions) inside a
        task_output JSON string written by HITLCoordinator. Parse it here so the upsert enriches
        rather than overwrites the stop event that HITLCoordinator already recorded with the
        correct ticket name and questions.
        """
        if self.admin_console_store is None:
            return

        # Parse the task_output JSON string to recover ticket context and questions.
        task_state: dict[str, Any] = {}
        raw_task_output = checkpoint_payload.get("task_output")
        if isinstance(raw_task_output, str):
            try:
                task_state = json.loads(raw_task_output)
            except (json.JSONDecodeError, TypeError):
                pass

        ticket_id = str(task_state.get("ticket_id") or "").strip()
        raw_title = str(task_state.get("raw_title") or "").strip()
        po_questions = task_state.get("po_questions") or []

        if ticket_id and raw_title:
            workflow_name = f"{ticket_id} — {raw_title}"
        else:
            workflow_name = ticket_id or raw_title or checkpoint_id

        pending_payload = dict(checkpoint_payload)
        pending_payload["ticket_id"] = ticket_id
        pending_payload["raw_title"] = raw_title
        pending_payload["po_questions"] = po_questions
        pending_payload.setdefault("conversation_status", "waiting_po_input")
        pending_payload.setdefault("escalation_state", "none")
        pending_payload.setdefault("po_question_sent_at", datetime.now(timezone.utc).isoformat())

        stop_event = WorkflowStopEvent(
            workflow_name=workflow_name,
            stop_reason="hitl_checkpoint",
            stop_summary=(
                f"Workflow paused for Product Owner input. Checkpoint: {checkpoint_id}"
            ),
            checkpoint_id=checkpoint_id,
            stop_event_id=checkpoint_id,
            payload=pending_payload,
        )
        self.admin_console_store.record_stop_event(stop_event)
        logger.info(
            "Synced pending stop event for checkpoint %s (ticket: %s, questions: %d).",
            checkpoint_id,
            ticket_id or "?",
            len(po_questions),
        )

    def _sync_resolved_stop_event(
        self,
        checkpoint_id: str,
        checkpoint_payload: dict[str, Any],
        matching_reply: HumanReplyMatch,
    ) -> None:
        """Persist the Discord answer so the UI shows who responded and what they said."""
        if self.admin_console_store is None:
            return
        stop_event = WorkflowStopEvent(
            workflow_name=self._build_workflow_name(checkpoint_payload, checkpoint_id),
            stop_reason="gap_analysis",
            stop_summary=self._build_stop_summary(checkpoint_payload),
            checkpoint_id=checkpoint_id,
            stop_event_id=checkpoint_id,
            requires_response=False,
            payload=self._build_resolved_payload(checkpoint_payload, matching_reply),
        )
        self.admin_console_store.record_stop_event(stop_event)
        self.admin_console_store.record_stop_response(
            WorkflowStopResponse(
                stop_event_id=checkpoint_id,
                responder_name=matching_reply.author_name,
                action=self._derive_response_action(matching_reply.approval_status),
                notes=matching_reply.approval_notes,
            )
        )
        self.admin_console_store.resolve_stop_event(checkpoint_id)

    def _build_workflow_name(self, checkpoint_payload: dict[str, Any], checkpoint_id: str) -> str:
        """Choose a readable workflow label for the admin console stop event."""
        ticket_identifier = checkpoint_payload.get("ticket_id")
        if isinstance(ticket_identifier, str) and ticket_identifier.strip():
            return ticket_identifier.strip()
        raw_title = checkpoint_payload.get("raw_title")
        if isinstance(raw_title, str) and raw_title.strip():
            return raw_title.strip()
        return checkpoint_id

    def _build_stop_summary(self, checkpoint_payload: dict[str, Any]) -> str:
        """Summarize the Discord follow-up so the UI can show why the workflow paused."""
        gap_analysis = checkpoint_payload.get("gap_analysis")
        if isinstance(gap_analysis, dict):
            gap_summary = gap_analysis.get("summary")
            if isinstance(gap_summary, str) and gap_summary.strip():
                return gap_summary.strip()
        return "Product Owner clarification requested in Discord."

    def _build_resolved_payload(
        self,
        checkpoint_payload: dict[str, Any],
        matching_reply: HumanReplyMatch,
    ) -> dict[str, Any]:
        """Attach Discord reply metadata to the serialized checkpoint payload."""
        resolved_payload = dict(checkpoint_payload)
        resolved_payload["approval_status"] = matching_reply.approval_status
        resolved_payload["approval_notes"] = matching_reply.approval_notes
        resolved_payload["approval_source"] = matching_reply.approval_source
        resolved_payload["approval_responder_name"] = matching_reply.author_name
        resolved_payload["approval_message_id"] = matching_reply.message_id
        resolved_payload["approval_updated_at"] = matching_reply.approval_timestamp.isoformat()
        if not resolved_payload.get("po_questions"):
            resolved_payload["po_questions"] = self._extract_po_questions(checkpoint_payload)
        resolved_payload["po_responses"] = matching_reply.approval_notes
        resolved_payload["po_response_timestamp"] = matching_reply.approval_timestamp.isoformat()
        resolved_payload["conversation_status"] = matching_reply.approval_status
        resolved_payload["escalation_state"] = "resolved"
        self._append_lifecycle_timeline_entry(
            payload=resolved_payload,
            stage="PO_RESPONDED",
            source=self.reply_source_platform,
            actor_name=matching_reply.author_name,
            notes=matching_reply.approval_notes,
        )
        self._append_lifecycle_timeline_entry(
            payload=resolved_payload,
            stage="RESOLVED" if matching_reply.approval_status != "rejected" else "REJECTED",
            source="runner",
            actor_name=matching_reply.author_name,
            notes=f"Approval status: {matching_reply.approval_status}",
        )
        return resolved_payload

    def _derive_response_action(self, approval_status: str) -> WorkflowResponseAction:
        """Translate the Discord reply into the admin-console response enum."""
        if approval_status == "rejected":
            return WorkflowResponseAction.REJECT
        if approval_status == "modified":
            return WorkflowResponseAction.MODIFY
        return WorkflowResponseAction.APPROVE

    def _build_pending_payload(self, checkpoint_payload: dict[str, Any]) -> dict[str, Any]:
        """Attach PO-facing pending status metadata so UI timelines are easier to follow."""
        pending_payload = dict(checkpoint_payload)
        if not pending_payload.get("po_questions"):
            pending_payload["po_questions"] = self._extract_po_questions(checkpoint_payload)
        pending_payload.setdefault("conversation_status", "waiting_po_input")
        pending_payload.setdefault("escalation_state", "none")
        pending_payload.setdefault("po_question_sent_at", datetime.now(timezone.utc).isoformat())
        self._append_lifecycle_timeline_entry(
            payload=pending_payload,
            stage="QUESTIONS_SENT",
            source=self.reply_source_platform,
            actor_name="workflow_runner",
            notes=self._build_stop_summary(checkpoint_payload),
        )
        return pending_payload

    def _extract_po_questions(self, checkpoint_payload: dict[str, Any]) -> list[str]:
        """Extract plain-language gap questions from checkpoint payload data.

        The checkpoint file stores questions inside a task_output JSON string written
        by HITLCoordinator (as po_questions: list[str]).  Check there first before
        falling back to the legacy gap_analysis.questions structure.
        """
        # Primary path: po_questions at top level (already parsed by _sync_pending_stop_event)
        direct_questions = checkpoint_payload.get("po_questions")
        if isinstance(direct_questions, list) and direct_questions:
            return [str(q) for q in direct_questions if q]

        # Secondary path: questions are inside the task_output JSON string (raw checkpoint file)
        raw_task_output = checkpoint_payload.get("task_output")
        if isinstance(raw_task_output, str):
            try:
                task_state = json.loads(raw_task_output)
                task_questions = task_state.get("po_questions", [])
                if isinstance(task_questions, list) and task_questions:
                    return [str(q) for q in task_questions if q]
            except (json.JSONDecodeError, TypeError):
                pass

        # Legacy fallback: gap_analysis.questions dict structure
        gap_analysis = checkpoint_payload.get("gap_analysis")
        if not isinstance(gap_analysis, dict):
            return []
        raw_questions = gap_analysis.get("questions")
        if not isinstance(raw_questions, list):
            return []
        extracted_questions: list[str] = []
        for raw_question in raw_questions:
            if isinstance(raw_question, dict):
                question_text = raw_question.get("question_text")
                if isinstance(question_text, str) and question_text.strip():
                    extracted_questions.append(question_text.strip())
        return extracted_questions

    def post_bot_message(self, content: str, reply_to_message_id: str | None = None) -> None:
        """Post a message to the configured Discord channel via the bot token.

        Pass reply_to_message_id to post as a Discord thread reply to a specific message,
        keeping multi-cycle HITL conversations in one visible thread.
        """
        request_url = f"{DISCORD_API_BASE_URL}/channels/{self.channel_id}/messages"
        message_payload: dict[str, Any] = {"content": content}
        if reply_to_message_id:
            message_payload["message_reference"] = {"message_id": reply_to_message_id}
        request_body = json.dumps(message_payload).encode("utf-8")
        try:
            response = requests.post(
                request_url,
                headers={
                    "Authorization": f"Bot {self.bot_token}",
                    "Content-Type": "application/json",
                },
                data=request_body,
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            logger.info("Posted bot message to Discord channel: %.120s", content)
        except Exception as post_error:
            logger.warning("Failed to post message to Discord: %s", post_error)

    def _resolve_system_webhook_url(self) -> str:
        """Return the workflow's outbound webhook URL, or '' when none is configured.

        Prefers the DISCORD_WEBHOOK_URL environment variable (the same webhook the workflow
        posts checkpoint questions through), then the admin-console SimHITL webhook setting.
        """
        env_webhook_url = (os.getenv("DISCORD_WEBHOOK_URL") or "").strip()
        if env_webhook_url:
            return env_webhook_url
        if self.admin_console_store is not None:
            try:
                active_config = self.admin_console_store.get_active_config()
                if active_config is not None and active_config.runtime is not None:
                    conversation_policy = active_config.runtime.conversation_policy
                    configured_webhook_url = (getattr(conversation_policy, "sim_hitl_webhook_url", "") or "").strip()
                    if configured_webhook_url:
                        return configured_webhook_url
            except Exception as config_error:
                logger.debug("Could not resolve system webhook URL from store: %s", config_error)
        return ""

    def post_workflow_system_message(self, content: str) -> None:
        """Post a system/workflow message under the WORKFLOW identity, not the Product Owner's.

        Acknowledgments, rephrasings, and clarification nudges are the workflow speaking — not
        the PO. In single-token SimHITL mode the bridge reads and posts with the PO's bot token,
        so posting these via that token makes the PO appear to speak the system's lines. Routing
        them through the workflow's outbound webhook keeps them under the workflow identity (e.g.
        SBrosWorkflowPOC). Falls back to a bot-token channel post only when no webhook is
        configured (e.g. real deployments where the bridge bot is itself a system identity).
        """
        webhook_url = self._resolve_system_webhook_url()
        if not webhook_url:
            self.post_bot_message(content)
            return
        try:
            # Include "username" to override the webhook's configured display name — without
            # this, Discord shows whatever name the webhook was given at creation time (which
            # may be an unrelated bot like "GithubLink" rather than the DBAI workflow identity).
            response = requests.post(
                webhook_url,
                headers={"Content-Type": "application/json"},
                data=json.dumps({"content": content, "username": "DBAI Workflow"}).encode("utf-8"),
                timeout=self.timeout_seconds,
            )
            response.raise_for_status()
            logger.info("Posted workflow system message via webhook: %.120s", content)
        except Exception as post_error:
            logger.warning("Failed to post workflow system message via webhook: %s", post_error)

    def _answer_embedded_questions(
        self,
        reply_text: str,
        checkpoint_payload: dict[str, Any],
        checkpoint_id: str,
    ) -> None:
        if self.llm_text_client is None:
            return
        raw_title = str(checkpoint_payload.get("raw_title") or "this ticket").strip()
        raw_description = str(checkpoint_payload.get("raw_description") or "").strip()
        prompt = _LLM_ANSWER_EMBEDDED_QUESTIONS_PROMPT.format(
            title=raw_title,
            description=raw_description,
            response=reply_text,
        )
        try:
            answer_text = self.llm_text_client.generate_text(prompt).strip()
            if answer_text and answer_text.upper() != "NONE" and answer_text:
                self.post_workflow_system_message(
                    f"I noticed a question in your response — here is some context:\n\n{answer_text}\n\n"
                    "Your other answers have been recorded. The workflow will continue once all "
                    "requirements are confirmed."
                )
                logger.info(
                    "Answered embedded PO question(s) for checkpoint %s.", checkpoint_id
                )
        except Exception as llm_error:
            logger.warning(
                "Failed to answer embedded PO questions for checkpoint %s: %s",
                checkpoint_id,
                llm_error,
            )

    def _resolve_reply_with_llm(
        self,
        matching_reply: HumanReplyMatch,
        checkpoint_payload: dict[str, Any],
        checkpoint_id: str,
    ) -> HumanReplyMatch | None:
        """Use the LLM to refine the keyword-derived approval status.

        Returns None when the reply is a clarification request or too ambiguous to act on,
        leaving the checkpoint pending so the runner keeps waiting for a real decision.
        When no LLM is configured, rejects any reply with status 'pending' and posts a
        usage hint so the reviewer knows what to type.
        """
        po_questions = self._extract_po_questions(checkpoint_payload)
        primary_question = po_questions[0] if po_questions else "the workflow clarification question"

        if self.llm_text_client is None:
            # Without LLM, fall back to the keyword result. "Pending" means unrecognized —
            # post a hint once per message so the reviewer knows the expected format.
            if matching_reply.approval_status == "pending":
                if matching_reply.message_id not in self._processed_clarification_message_ids:
                    self._processed_clarification_message_ids.add(matching_reply.message_id)
                    self.post_workflow_system_message(
                        "I wasn't sure what to do with that response — try answering the questions directly, "
                        "or say something like **'looks good'**, **'not approved'**, or share what's missing. "
                        f"Make sure to use Discord's Reply feature or include `{checkpoint_id}` in your message."
                    )
                return None
            return matching_reply

        # Skip the LLM call entirely for messages we have already handled as
        # clarifications or ambiguous replies — saves API credits on every poll cycle.
        if matching_reply.message_id in self._processed_clarification_message_ids:
            return None

        classified_intent = self._classify_reply_intent(matching_reply.content, primary_question)
        logger.info(
            "LLM classified reply from %s for checkpoint %s as '%s'.",
            matching_reply.author_name,
            checkpoint_id,
            classified_intent,
        )
        self._record_log(
            checkpoint_id, LOG_LEVEL_INFO, LOG_EVENT_LLM_CLASSIFIED,
            f"LLM classified reply from {matching_reply.author_name} as '{classified_intent}'",
            checkpoint_id=checkpoint_id,
            actor="llm",
            detail={"intent": classified_intent, "author": matching_reply.author_name},
        )

        if classified_intent == "clarify":
            self._processed_clarification_message_ids.add(matching_reply.message_id)
            rephrased_question = self._generate_rephrased_question(
                primary_question, matching_reply.content
            )
            self.post_workflow_system_message(
                f"Let me rephrase: **{rephrased_question}**\n\n"
                "Just reply naturally with your answer or decision — no special keywords needed.\n"
                f"_(Checkpoint: `{checkpoint_id}`)_"
            )
            self._record_log(
                checkpoint_id, LOG_LEVEL_WARNING, LOG_EVENT_CLARIFICATION_SENT,
                f"Clarification request from {matching_reply.author_name} — question rephrased and sent",
                checkpoint_id=checkpoint_id,
                actor=matching_reply.author_name,
                detail={"original": matching_reply.content[:200], "rephrased": rephrased_question},
            )
            return None

        if classified_intent == "pending":
            self._processed_clarification_message_ids.add(matching_reply.message_id)
            self.post_workflow_system_message(
                "I wasn't quite sure how to interpret that — could you share a bit more? "
                "You can answer the questions directly, say the work looks good to proceed, "
                "or let me know if something is missing or out of scope.\n"
                f"_(Checkpoint: `{checkpoint_id}`)_"
            )
            self._record_log(
                checkpoint_id, LOG_LEVEL_WARNING, LOG_EVENT_CLARIFICATION_SENT,
                f"Ambiguous reply from {matching_reply.author_name} — asked for clarification",
                checkpoint_id=checkpoint_id,
                actor=matching_reply.author_name,
                detail={"content_preview": matching_reply.content[:200]},
            )
            return None

        # Map the LLM intent to the approval status string expected by the runner.
        llm_status_by_intent = {"approve": "approved", "reject": "rejected", "modify": "modified"}
        corrected_status = llm_status_by_intent.get(classified_intent, matching_reply.approval_status)
        if classified_intent in ("approve", "modify"):
            self._answer_embedded_questions(matching_reply.content, checkpoint_payload, checkpoint_id)
        return HumanReplyMatch(
            message_id=matching_reply.message_id,
            author_name=matching_reply.author_name,
            content=matching_reply.content,
            approval_status=corrected_status,
            approval_notes=matching_reply.approval_notes,
            approval_source=matching_reply.approval_source,
            approval_timestamp=matching_reply.approval_timestamp,
        )

    def _classify_reply_intent(self, reply_text: str, question_text: str) -> str:
        """Call the LLM to classify a HITL reply as approve / reject / modify / clarify / pending."""
        prompt = _LLM_CLASSIFY_INTENT_PROMPT.format(question=question_text, reply=reply_text)
        try:
            raw_response = self.llm_text_client.generate_text(prompt)
            first_word = raw_response.strip().upper().split()[0] if raw_response.strip() else ""
            return {
                "APPROVE": "approve",
                "REJECT": "reject",
                "MODIFY": "modify",
                "CLARIFY": "clarify",
            }.get(first_word, "pending")
        except Exception as llm_error:
            logger.warning("LLM reply classification failed (%s); defaulting to pending.", llm_error)
            return "pending"

    def _generate_rephrased_question(self, original_question: str, user_feedback: str) -> str:
        """Ask the LLM to rewrite a confusing question in simpler language."""
        prompt = _LLM_REPHRASE_QUESTION_PROMPT.format(
            question=original_question, feedback=user_feedback
        )
        try:
            rephrased = self.llm_text_client.generate_text(prompt).strip()
            return rephrased or original_question
        except Exception as llm_error:
            logger.warning("LLM question rephrasing failed (%s); returning original.", llm_error)
            return original_question

    def _append_lifecycle_timeline_entry(
        self,
        payload: dict[str, Any],
        stage: str,
        source: str,
        actor_name: str,
        notes: str,
    ) -> None:
        """Append one lifecycle timeline entry when the stage is not already the latest stage."""
        timeline_entries = payload.get("lifecycle_timeline")
        if not isinstance(timeline_entries, list):
            timeline_entries = []
        if timeline_entries and isinstance(timeline_entries[-1], dict):
            latest_stage = str(timeline_entries[-1].get("stage", ""))
            if latest_stage == stage:
                payload["lifecycle_timeline"] = timeline_entries
                return
        timeline_entries.append(
            {
                "stage": stage,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "source": source,
                "actor_name": actor_name,
                "notes": notes,
            }
        )
        payload["lifecycle_timeline"] = timeline_entries


class TeamsReplyBridge(DiscordReplyBridge):
    """Poll Microsoft Teams channel messages and project human replies into checkpoint files."""

    def __init__(
        self,
        access_token: str,
        team_id: str,
        channel_id: str,
        timeout_seconds: float = TEAMS_REQUEST_TIMEOUT_SECONDS,
        message_fetch_limit: int = TEAMS_MESSAGE_FETCH_LIMIT,
        admin_console_store: AdminConsoleStore | None = None,
        llm_text_client: TextLlmClient | None = None,
    ):
        self.access_token = access_token
        self.team_id = team_id
        self.channel_id = channel_id
        self.timeout_seconds = timeout_seconds
        self.message_fetch_limit = message_fetch_limit
        self.admin_console_store = admin_console_store
        self.llm_text_client = llm_text_client
        self.reply_source_platform = "teams"
        self._processed_clarification_message_ids: set[str] = set()
        # Same redundant-classification guard as the Discord bridge (see DiscordReplyBridge).
        self._classified_reply_keys: set[str] = set()

    def _fetch_recent_channel_messages(self) -> list[dict[str, Any]]:
        """Fetch recent root-level channel messages from Microsoft Graph."""
        request_headers = {"Authorization": f"Bearer {self.access_token}"}
        request_url = f"{TEAMS_API_BASE_URL}/teams/{self.team_id}/channels/{self.channel_id}/messages"
        response = requests.get(
            request_url,
            headers=request_headers,
            params={"$top": self.message_fetch_limit},
            timeout=self.timeout_seconds,
        )
        response.raise_for_status()
        response_payload = response.json()
        if not isinstance(response_payload, dict):
            return []
        raw_values = response_payload.get("value")
        return raw_values if isinstance(raw_values, list) else []

    def _find_latest_matching_reply(
        self,
        recent_messages: list[dict[str, Any]],
        checkpoint_id: str,
    ) -> HumanReplyMatch | None:
        """Pick the newest Teams message that references the checkpoint id."""
        for message_payload in recent_messages:
            from_payload = message_payload.get("from") or {}
            user_payload = from_payload.get("user") or {}
            if not isinstance(user_payload, dict) or not user_payload:
                continue
            raw_body_payload = message_payload.get("body") or {}
            body_content_html = str(raw_body_payload.get("content") or "")
            message_content = _collapse_whitespace(_strip_html_tags(body_content_html))
            if checkpoint_id.lower() not in message_content.lower():
                continue

            approval_status = self._derive_approval_status(message_content)
            approval_notes = self._extract_approval_notes(message_content, checkpoint_id)
            if not approval_notes:
                approval_notes = message_content.strip()

            message_timestamp_text = str(
                message_payload.get("lastModifiedDateTime") or message_payload.get("createdDateTime") or ""
            )
            message_timestamp = _parse_iso_datetime(message_timestamp_text) or datetime.now(timezone.utc)
            return HumanReplyMatch(
                message_id=str(message_payload.get("id") or ""),
                author_name=str(user_payload.get("displayName") or "teams_user"),
                content=message_content,
                approval_status=approval_status,
                approval_notes=approval_notes,
                approval_source="teams",
                approval_timestamp=message_timestamp,
            )
        return None

    def _build_stop_summary(self, checkpoint_payload: dict[str, Any]) -> str:
        """Summarize Teams follow-up so the admin UI can show why the workflow paused."""
        gap_analysis = checkpoint_payload.get("gap_analysis")
        if isinstance(gap_analysis, dict):
            gap_summary = gap_analysis.get("summary")
            if isinstance(gap_summary, str) and gap_summary.strip():
                return gap_summary.strip()
        return "Product Owner clarification requested in Teams."


def _parse_iso_datetime(candidate_text: str) -> datetime | None:
    """Parse an ISO datetime string into a timezone-aware datetime."""
    if not candidate_text:
        return None
    normalized_text = candidate_text.replace("Z", "+00:00")
    try:
        parsed_datetime = datetime.fromisoformat(normalized_text)
    except ValueError:
        return None
    if parsed_datetime.tzinfo is None:
        return parsed_datetime.replace(tzinfo=timezone.utc)
    return parsed_datetime.astimezone(timezone.utc)


def _strip_html_tags(raw_html: str) -> str:
    """Convert simple HTML content to readable plain text for keyword matching."""
    without_tags = re.sub(r"<[^>]+>", " ", raw_html)
    return html.unescape(without_tags)


def _collapse_whitespace(raw_text: str) -> str:
    """Normalize repeated whitespace so approval parsing is deterministic."""
    return " ".join(raw_text.split()).strip()


def _load_multi_response_policy_settings(admin_console_store: AdminConsoleStore | None) -> tuple[str, str]:
    """Load policy and primary channel from runtime config, falling back to safe defaults."""
    if admin_console_store is None:
        return HITL_RESPONSE_POLICY_FIRST_RESPONSE_WINS, "discord"
    active_config = admin_console_store.get_active_config()
    if active_config is None:
        return HITL_RESPONSE_POLICY_FIRST_RESPONSE_WINS, "discord"
    policy = str(active_config.runtime.conversation_policy.multi_response_policy or "").strip().lower()
    primary_channel_platform = str(active_config.runtime.conversation_policy.primary_channel_platform or "discord").strip().lower()
    if policy not in {
        HITL_RESPONSE_POLICY_FIRST_RESPONSE_WINS,
        HITL_RESPONSE_POLICY_LATEST_RESPONSE_WINS,
        HITL_RESPONSE_POLICY_PRIMARY_CHANNEL_ONLY,
    }:
        policy = HITL_RESPONSE_POLICY_FIRST_RESPONSE_WINS
    return policy, primary_channel_platform


def _build_admin_console_store_from_environment() -> AdminConsoleStore:
    """Create an admin-console store, honouring ADMIN_CONSOLE_DB_PATH when set.

    Always returns a store (never None) so _sync_pending_stop_event records resolved
    checkpoints even when the env-var override is absent. AdminConsoleStore resolves a
    default shared database path when database_path is None, which is the same path
    used by every other component in the same process.
    """
    admin_console_database_path = os.getenv("ADMIN_CONSOLE_DB_PATH", "").strip() or None
    return AdminConsoleStore(database_path=admin_console_database_path)


def build_discord_reply_bridge_from_environment() -> DiscordReplyBridge | None:
    """Create a Discord reply bridge for the primary (non-escalation) channel.

    Route 1 / Route 3: SBrosWorkflowPOC posts to this channel; DBAI-TestBot
    (or a human PO) replies here on the non-escalation path.

    Set DISCORD_TEST_ALLOW_BOT_REPLIES=true to accept replies from other bot accounts
    (e.g. the DBAI-TestBot SimHITL bot in POC mode).  The bridge's own messages are
    always excluded regardless of this flag so there is no risk of a self-reply loop.
    """
    # Resolve DBAI-TestBot's token by preference: the vault-injected DBAI_TESTBOT, then the
    # team.env DISCORD_TEST_BOT_TOKEN (also DBAI-TestBot), and only as a last resort the legacy
    # DISCORD_BOT_TOKEN — which has historically carried a stale/wrong (GithubLink) token.
    bot_token = (
        os.getenv("DBAI_TESTBOT")
        or os.getenv("DISCORD_TEST_BOT_TOKEN")
        or os.getenv("DISCORD_BOT_TOKEN", "")
    ).strip()
    channel_id = os.getenv("DISCORD_CHANNEL_ID", "").strip()
    if not bot_token or not channel_id:
        return None
    # Always verify the bot identity so a misconfigured token is visible in logs.
    # In SimHITL mode a wrong identity is fatal — the automated test would run under
    # the wrong bot and produce misleading results. In real HITL mode a wrong token
    # still functions for reading messages, so we warn rather than crash.
    if is_sim_hitl_mode():
        verify_bot_identity(bot_token, EXPECTED_TESTBOT_USERNAME, fail_fast=True)
    else:
        verify_bot_identity(bot_token, EXPECTED_TESTBOT_USERNAME, fail_fast=False)
    # In SimHITL mode the PO answer is posted by the DBAI-TestBot (a bot), so the bridge MUST accept
    # bot-authored replies — otherwise the testbot's answer is skipped and intake never resumes.
    # SimHITL mode is authoritative here (matching the runner, which scopes on SIM_HITL_MODE); the
    # explicit DISCORD_TEST_ALLOW_BOT_REPLIES env still force-enables it for non-SimHITL test setups.
    allow_bot_replies = is_sim_hitl_mode() or os.getenv("DISCORD_TEST_ALLOW_BOT_REPLIES", "").lower() in ("1", "true", "yes")
    allow_self_replies = os.getenv("DISCORD_ALLOW_SELF_REPLY", "").lower() in ("1", "true", "yes")
    admin_console_store = _build_admin_console_store_from_environment()
    return DiscordReplyBridge(
        bot_token=bot_token,
        channel_id=channel_id,
        admin_console_store=admin_console_store,
        llm_text_client=build_text_llm_client_from_environment(),
        allow_bot_replies=allow_bot_replies,
        allow_self_replies=allow_self_replies,
    )


def build_escalation_discord_reply_bridge_from_environment() -> DiscordReplyBridge | None:
    """Create a Discord reply bridge for the escalation channel.

    Route 2 / Route 4: SmithBrosWorkflow2 posts to this channel when the SLA
    for the primary PO response has expired.  DBAI-BossBot (or a human PO boss)
    replies here with an override decision.

    Uses DBAI_BOSSBOT as the bot token and DISCORD_ESCALATION_CHANNEL_ID as the
    channel — both distinct from the primary bridge so the two paths never share
    a message stream.
    """
    bot_token = (os.getenv("DBAI_BOSSBOT") or os.getenv("DISCORD_BOSS_BOT_TOKEN", "")).strip()
    channel_id = os.getenv("DISCORD_ESCALATION_CHANNEL_ID", "").strip()
    if not bot_token or not channel_id:
        return None
    # Fail fast in SimHITL mode if the escalation token does not belong to DBAI-BossBot.
    if is_sim_hitl_mode():
        verify_bot_identity(bot_token, EXPECTED_BOSSBOT_USERNAME, fail_fast=True)
    # In POC SimHITL mode DBAI-BossBot posts the reply — allow bot replies on this bridge.
    # SimHITL mode is authoritative (matching the runner); the env still force-enables it otherwise.
    allow_bot_replies = is_sim_hitl_mode() or os.getenv("DISCORD_TEST_ALLOW_BOT_REPLIES", "").lower() in ("1", "true", "yes")
    allow_self_replies = os.getenv("DISCORD_ALLOW_SELF_REPLY", "").lower() in ("1", "true", "yes")
    admin_console_store = _build_admin_console_store_from_environment()
    return DiscordReplyBridge(
        bot_token=bot_token,
        channel_id=channel_id,
        admin_console_store=admin_console_store,
        llm_text_client=build_text_llm_client_from_environment(),
        allow_bot_replies=allow_bot_replies,
        allow_self_replies=allow_self_replies,
    )


def build_teams_reply_bridge_from_environment() -> TeamsReplyBridge | None:
    """Create a Teams reply bridge when Graph access details are available."""
    access_token = os.getenv("TEAMS_GRAPH_ACCESS_TOKEN", "").strip()
    team_id = os.getenv("TEAMS_TEAM_ID", "").strip()
    channel_id = os.getenv("TEAMS_CHANNEL_ID", "").strip()
    if not access_token or not team_id or not channel_id:
        return None
    admin_console_store = _build_admin_console_store_from_environment()
    return TeamsReplyBridge(
        access_token=access_token,
        team_id=team_id,
        channel_id=channel_id,
        admin_console_store=admin_console_store,
        llm_text_client=build_text_llm_client_from_environment(),
    )
