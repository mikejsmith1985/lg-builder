"""A HumanResponseChannel that reads HITL replies from a Microsoft Teams channel via Graph.

This is the *second* concrete inbound channel (Discord was first), and it exists to prove the
comms-agnostic seam is real: the workflow gains a second platform by registering this channel under
``"teams"`` — no change to the orchestration, the resolver, or the MCP server. A human approves a
checkpoint from Teams exactly as they would from Discord, using the comms tool already in front of
them.

The Microsoft Graph message fetch is injected as a plain callable (``TeamsMessageFetcher``) so the
deterministic runner stays transport-free and tests use a fake — no live Graph, no network. The live
fetcher (``build_graph_message_fetcher`` / ``build_teams_response_channel_from_environment``) is wired
but gated on credentials; the live path is deferred until the tenant's Azure Bot registration and
Graph admin-consent exist.
"""

from __future__ import annotations

import html
import logging
import os
import re
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

TEAMS_GRAPH_API_BASE_URL = "https://graph.microsoft.com/v1.0"
_DEFAULT_MESSAGE_FETCH_LIMIT = 50
_DEFAULT_REQUEST_TIMEOUT_SECONDS = 10.0

# Injected transport: returns recent Graph channel-message dicts, newest-first as Graph returns them.
# Kept as a bare callable so the runner can back it with a live Graph call (or a fake in tests).
TeamsMessageFetcher = Callable[[], list[dict[str, Any]]]


def _strip_html_tags(raw_html: str) -> str:
    """Convert simple Graph HTML message content to readable plain text for keyword matching."""
    return html.unescape(re.sub(r"<[^>]+>", " ", raw_html))


def _collapse_whitespace(raw_text: str) -> str:
    """Normalize repeated whitespace so reply matching is deterministic."""
    return " ".join(raw_text.split()).strip()


def find_reply_in_teams_messages(
    messages: list[dict[str, Any]],
    checkpoint_id: str,
) -> Optional[str]:
    """Return the plain-text body of the newest human message referencing ``checkpoint_id``, or None.

    Graph returns messages newest-first, so the first match is the latest reply. Messages without a
    ``from.user`` author (application/system posts, e.g. the bot's own checkpoint card) are skipped so
    a notification is never misread as the human's answer.
    """
    for message_payload in messages:
        from_payload = message_payload.get("from") or {}
        user_payload = from_payload.get("user") or {}
        if not isinstance(user_payload, dict) or not user_payload:
            continue
        raw_body_payload = message_payload.get("body") or {}
        content = _collapse_whitespace(_strip_html_tags(str(raw_body_payload.get("content") or "")))
        if checkpoint_id.lower() not in content.lower():
            continue
        return content or None
    return None


class TeamsResponseChannel:
    """Read a human's checkpoint reply from a Teams channel (implements HumanResponseChannel)."""

    def __init__(self, message_fetcher: TeamsMessageFetcher):
        """Wire the channel to a Graph message fetcher.

        Args:
            message_fetcher: Callable returning recent Graph channel messages. Injected so the runner
                stays transport-agnostic and tests use a fake.
        """
        self._message_fetcher = message_fetcher

    def fetch_reply(self, checkpoint_id: str) -> Optional[str]:
        """Return the human's reply for ``checkpoint_id`` from Teams, or None if none yet."""
        messages = self._message_fetcher()
        return find_reply_in_teams_messages(messages, checkpoint_id)


def build_graph_message_fetcher(
    access_token: str,
    team_id: str,
    channel_id: str,
    timeout_seconds: float = _DEFAULT_REQUEST_TIMEOUT_SECONDS,
    message_fetch_limit: int = _DEFAULT_MESSAGE_FETCH_LIMIT,
) -> TeamsMessageFetcher:
    """Build a live fetcher that reads recent root-level channel messages from Microsoft Graph."""

    def _fetch() -> list[dict[str, Any]]:
        import requests

        request_url = f"{TEAMS_GRAPH_API_BASE_URL}/teams/{team_id}/channels/{channel_id}/messages"
        try:
            response = requests.get(
                request_url,
                headers={"Authorization": f"Bearer {access_token}"},
                params={"$top": message_fetch_limit},
                timeout=timeout_seconds,
            )
            response.raise_for_status()
        except Exception as fetch_error:
            logger.warning("Teams Graph message fetch failed: %s", fetch_error)
            return []
        payload = response.json()
        if not isinstance(payload, dict):
            return []
        raw_values = payload.get("value")
        return raw_values if isinstance(raw_values, list) else []

    return _fetch


def build_teams_response_channel_from_environment() -> Optional[TeamsResponseChannel]:
    """Create a live Teams response channel when Graph access details are present, else None.

    Returns None when any of TEAMS_GRAPH_ACCESS_TOKEN / TEAMS_TEAM_ID / TEAMS_CHANNEL_ID is unset, so
    a deployment without the Teams integration simply omits "teams" from the channel registry — the
    workflow keeps working on whatever platforms are configured.
    """
    access_token = os.getenv("TEAMS_GRAPH_ACCESS_TOKEN", "").strip()
    team_id = os.getenv("TEAMS_TEAM_ID", "").strip()
    channel_id = os.getenv("TEAMS_CHANNEL_ID", "").strip()
    if not (access_token and team_id and channel_id):
        return None
    return TeamsResponseChannel(
        message_fetcher=build_graph_message_fetcher(access_token, team_id, channel_id)
    )
