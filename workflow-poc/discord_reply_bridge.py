"""
Discord reply bridge for checkpoint-based human follow-up.

This module polls a Discord channel with a bot token, looks for human replies that
mention a workflow checkpoint id, and writes the response back into the shared
checkpoint file so the workflow runner can resume without a separate UI.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
import re
import tempfile
from pathlib import Path
from typing import Any

import requests

from admin_console_models import WorkflowResponseAction, WorkflowStopEvent, WorkflowStopResponse
from admin_console_store import AdminConsoleStore

logger = logging.getLogger(__name__)

DISCORD_API_BASE_URL = "https://discord.com/api/v10"
DISCORD_MESSAGE_FETCH_LIMIT = 50
DISCORD_REQUEST_TIMEOUT_SECONDS = 10.0
DISCORD_APPROVE_WORD_PATTERN = re.compile(r"\bapprove(?:d)?\b", re.IGNORECASE)
DISCORD_REJECT_WORD_PATTERN = re.compile(r"\breject(?:ed)?\b", re.IGNORECASE)
DISCORD_MODIFY_WORD_PATTERN = re.compile(r"\bmodif(?:y|ied|ying)\b", re.IGNORECASE)


@dataclass(frozen=True)
class DiscordReplyMatch:
    """Capture the Discord message that maps to a checkpoint resolution."""

    message_id: str
    author_name: str
    content: str
    approval_status: str
    approval_notes: str


class DiscordReplyBridge:
    """Poll Discord for human replies and project them into checkpoint files."""

    def __init__(
        self,
        bot_token: str,
        channel_id: str,
        timeout_seconds: float = DISCORD_REQUEST_TIMEOUT_SECONDS,
        message_fetch_limit: int = DISCORD_MESSAGE_FETCH_LIMIT,
        admin_console_store: AdminConsoleStore | None = None,
    ):
        self.bot_token = bot_token
        self.channel_id = channel_id
        self.timeout_seconds = timeout_seconds
        self.message_fetch_limit = message_fetch_limit
        self.admin_console_store = admin_console_store

    def refresh_checkpoint_resolution(self, checkpoint_directory: str, checkpoint_id: str) -> bool:
        """Update a pending checkpoint file from the latest matching Discord reply."""
        recent_messages = self._fetch_recent_channel_messages()
        checkpoint_payload = self._load_checkpoint_payload(checkpoint_directory, checkpoint_id)
        if checkpoint_payload is not None:
            self._sync_pending_stop_event(checkpoint_id, checkpoint_payload)
        matching_reply = self._find_latest_matching_reply(recent_messages, checkpoint_id)
        if matching_reply is None:
            return False

        if checkpoint_payload is None:
            return False

        current_status = str(checkpoint_payload.get("approval_status", "pending"))
        if current_status in {"approved", "modified", "rejected"}:
            return False

        checkpoint_payload["approval_status"] = matching_reply.approval_status
        checkpoint_payload["approval_notes"] = matching_reply.approval_notes
        checkpoint_payload["approval_source"] = "discord"
        checkpoint_payload["approval_responder_name"] = matching_reply.author_name
        checkpoint_payload["approval_message_id"] = matching_reply.message_id
        checkpoint_payload["approval_updated_at"] = datetime.now(timezone.utc).isoformat()
        checkpoint_file_path = Path(checkpoint_directory) / f"{checkpoint_id}.json"
        self._write_json_atomically(checkpoint_file_path, checkpoint_payload)
        self._sync_resolved_stop_event(checkpoint_id, checkpoint_payload, matching_reply)
        logger.info(
            "Resolved checkpoint %s from Discord reply %s using status %s.",
            checkpoint_id,
            matching_reply.message_id,
            matching_reply.approval_status,
        )
        return True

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
    ) -> DiscordReplyMatch | None:
        """Pick the most recent human message that references the checkpoint id."""
        for message_payload in recent_messages:
            author_payload = message_payload.get("author") or {}
            if bool(author_payload.get("bot")):
                continue

            message_content = str(message_payload.get("content") or "")
            if checkpoint_id.lower() not in message_content.lower():
                continue

            approval_status = self._derive_approval_status(message_content)
            approval_notes = self._extract_approval_notes(message_content, checkpoint_id)
            if not approval_notes:
                approval_notes = message_content.strip()

            return DiscordReplyMatch(
                message_id=str(message_payload.get("id") or ""),
                author_name=str(author_payload.get("username") or author_payload.get("global_name") or "discord_user"),
                content=message_content,
                approval_status=approval_status,
                approval_notes=approval_notes,
            )

        return None

    def _derive_approval_status(self, message_content: str) -> str:
        """Infer the workflow decision from a chat reply."""
        if DISCORD_REJECT_WORD_PATTERN.search(message_content):
            return "rejected"
        if DISCORD_MODIFY_WORD_PATTERN.search(message_content):
            return "modified"
        if DISCORD_APPROVE_WORD_PATTERN.search(message_content):
            return "approved"
        return "approved"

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
        """Create or refresh the pending stop event so the admin UI can see Discord questions."""
        if self.admin_console_store is None:
            return
        pending_payload = self._build_pending_payload(checkpoint_payload)
        stop_event = WorkflowStopEvent(
            workflow_name=self._build_workflow_name(checkpoint_payload, checkpoint_id),
            stop_reason="gap_analysis",
            stop_summary=self._build_stop_summary(checkpoint_payload),
            checkpoint_id=checkpoint_id,
            stop_event_id=checkpoint_id,
            payload=pending_payload,
        )
        self.admin_console_store.record_stop_event(stop_event)

    def _sync_resolved_stop_event(
        self,
        checkpoint_id: str,
        checkpoint_payload: dict[str, Any],
        matching_reply: DiscordReplyMatch,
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
        matching_reply: DiscordReplyMatch,
    ) -> dict[str, Any]:
        """Attach Discord reply metadata to the serialized checkpoint payload."""
        resolved_payload = dict(checkpoint_payload)
        resolved_payload["approval_status"] = matching_reply.approval_status
        resolved_payload["approval_notes"] = matching_reply.approval_notes
        resolved_payload["approval_source"] = "discord"
        resolved_payload["approval_responder_name"] = matching_reply.author_name
        resolved_payload["approval_message_id"] = matching_reply.message_id
        resolved_payload["approval_updated_at"] = datetime.now(timezone.utc).isoformat()
        if not resolved_payload.get("po_questions"):
            resolved_payload["po_questions"] = self._extract_po_questions(checkpoint_payload)
        resolved_payload["po_responses"] = matching_reply.approval_notes
        resolved_payload["po_response_timestamp"] = datetime.now(timezone.utc).isoformat()
        resolved_payload["conversation_status"] = matching_reply.approval_status
        resolved_payload["escalation_state"] = "resolved"
        self._append_lifecycle_timeline_entry(
            payload=resolved_payload,
            stage="PO_RESPONDED",
            source="discord",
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
            source="discord",
            actor_name="workflow_runner",
            notes=self._build_stop_summary(checkpoint_payload),
        )
        return pending_payload

    def _extract_po_questions(self, checkpoint_payload: dict[str, Any]) -> list[str]:
        """Extract plain-language gap questions from checkpoint payload data."""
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


def build_discord_reply_bridge_from_environment() -> DiscordReplyBridge | None:
    """Create a Discord reply bridge when the required environment variables are present."""
    bot_token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    channel_id = os.getenv("DISCORD_CHANNEL_ID", "").strip()
    if not bot_token or not channel_id:
        return None
    admin_console_database_path = os.getenv("ADMIN_CONSOLE_DB_PATH", "").strip() or None
    admin_console_store = AdminConsoleStore(database_path=admin_console_database_path) if admin_console_database_path else None
    return DiscordReplyBridge(bot_token=bot_token, channel_id=channel_id, admin_console_store=admin_console_store)
