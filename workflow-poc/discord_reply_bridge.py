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
    ):
        self.bot_token = bot_token
        self.channel_id = channel_id
        self.timeout_seconds = timeout_seconds
        self.message_fetch_limit = message_fetch_limit

    def refresh_checkpoint_resolution(self, checkpoint_directory: str, checkpoint_id: str) -> bool:
        """Update a pending checkpoint file from the latest matching Discord reply."""
        recent_messages = self._fetch_recent_channel_messages()
        matching_reply = self._find_latest_matching_reply(recent_messages, checkpoint_id)
        if matching_reply is None:
            return False

        checkpoint_file_path = Path(checkpoint_directory) / f"{checkpoint_id}.json"
        if not checkpoint_file_path.exists():
            return False

        checkpoint_payload = json.loads(checkpoint_file_path.read_text(encoding="utf-8"))
        current_status = str(checkpoint_payload.get("approval_status", "pending"))
        if current_status in {"approved", "modified", "rejected"}:
            return False

        checkpoint_payload["approval_status"] = matching_reply.approval_status
        checkpoint_payload["approval_notes"] = matching_reply.approval_notes
        checkpoint_payload["approval_source"] = "discord"
        checkpoint_payload["approval_responder_name"] = matching_reply.author_name
        checkpoint_payload["approval_message_id"] = matching_reply.message_id
        checkpoint_payload["approval_updated_at"] = datetime.now(timezone.utc).isoformat()
        self._write_json_atomically(checkpoint_file_path, checkpoint_payload)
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


def build_discord_reply_bridge_from_environment() -> DiscordReplyBridge | None:
    """Create a Discord reply bridge when the required environment variables are present."""
    bot_token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    channel_id = os.getenv("DISCORD_CHANNEL_ID", "").strip()
    if not bot_token or not channel_id:
        return None
    return DiscordReplyBridge(bot_token=bot_token, channel_id=channel_id)
