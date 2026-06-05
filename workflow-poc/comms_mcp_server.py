"""Thin comms MCP server — exposes the project's HITL comms as platform-agnostic MCP tools.

This is the "library + MCP façade": the real comms logic already lives in the project (read replies
via a ``HumanResponseChannel`` per platform; send via a webhook). This module exposes that logic as
two MCP tools so an agent — or the MCP-client adapter the runner uses — can drive any comms platform
uniformly:

  comms_fetch_reply(platform, checkpoint_id) -> {"reply": text | None}
  comms_post_message(platform, webhook_url, text) -> {"posted": bool}

The tool logic is kept in plain functions so it is unit-testable without an MCP transport; the
FastMCP wrapper is thin glue. Adding a platform is a new entry in the channel registry, not a change
to the workflow or this server.
"""

from __future__ import annotations

import logging
from typing import Any, Optional, Protocol

import requests

from human_response_channel import HumanResponseChannel

logger = logging.getLogger(__name__)

_POST_TIMEOUT_SECONDS = 5.0

# A registry maps a platform name (e.g. "discord", "teams") to the channel that reads its replies.
ChannelRegistry = dict[str, HumanResponseChannel]


class CommsSender(Protocol):
    """Sends a plain text message to a comms platform's channel (the outbound half)."""

    def post(self, platform: str, webhook_url: str, text: str) -> bool:
        ...


# ── Tool logic (plain, unit-testable functions) ─────────────────────────────────


def fetch_reply_via_registry(
    registry: ChannelRegistry,
    platform: str,
    checkpoint_id: str,
) -> Optional[str]:
    """Return the human reply for ``checkpoint_id`` on ``platform``, or None.

    None covers both "unknown platform" and "no reply yet" — the caller must treat None as "still
    waiting", never as a negative decision.
    """
    channel = registry.get(platform)
    if channel is None:
        logger.warning("comms MCP: no channel registered for platform '%s'", platform)
        return None
    return channel.fetch_reply(checkpoint_id)


def post_message_via_sender(
    sender: CommsSender,
    platform: str,
    webhook_url: str,
    text: str,
) -> bool:
    """Post ``text`` to ``platform`` via the supplied sender; return whether it was delivered."""
    return sender.post(platform, webhook_url, text)


# ── Default outbound sender ─────────────────────────────────────────────────────


class WebhookCommsSender:
    """Best-effort plain-text webhook poster (the visible-message half of the comms layer).

    Posts a simple content message to the platform's incoming webhook. Discord/Slack/Webex accept a
    plain ``content``/``text`` body directly; richer per-platform cards remain available via
    ``admin_console_notifications.NotifierFactory`` for checkpoint notifications. This thin sender is
    what a SimHITL persona or an agent uses to drop a visible message into the channel.
    """

    def post(self, platform: str, webhook_url: str, text: str) -> bool:
        if not webhook_url:
            return False
        # Discord/Slack use "content"/"text"; sending both keys is harmless and maximises
        # compatibility across the simple incoming-webhook endpoints.
        payload: dict[str, Any] = {"content": text, "text": text}
        try:
            response = requests.post(webhook_url, json=payload, timeout=_POST_TIMEOUT_SECONDS)
            response.raise_for_status()
            return True
        except Exception as post_error:
            logger.warning("comms MCP: post to %s failed: %s", platform, post_error)
            return False


# ── Registry assembly (multi-platform, credential-gated) ────────────────────────


def build_channel_registry_from_environment(store: "AdminConsoleStore") -> ChannelRegistry:
    """Assemble the inbound channel registry from whatever platforms are configured.

    Each platform contributes a ``HumanResponseChannel`` only when its credentials are present, so a
    deployment running on Discord alone, Teams alone, or both, all work with no code change — the
    registry simply contains the platforms that are wired. This is the concrete payoff of the
    comms-agnostic seam: adding Teams here is one ``if`` over an env-gated builder, not a workflow edit.
    """
    from build_production_discord_bridge import build_discord_bridge_from_environment
    from teams_response_channel import build_teams_response_channel_from_environment

    registry: ChannelRegistry = {}

    discord_channel = build_discord_bridge_from_environment(store)
    if discord_channel is not None:
        registry["discord"] = discord_channel

    teams_channel = build_teams_response_channel_from_environment()
    if teams_channel is not None:
        registry["teams"] = teams_channel

    if not registry:
        logger.warning("comms MCP: no comms platforms configured; reply registry is empty")
    return registry


# ── FastMCP server factory ──────────────────────────────────────────────────────


def build_comms_mcp_server(registry: ChannelRegistry, sender: CommsSender):
    """Build the FastMCP comms server exposing comms_fetch_reply + comms_post_message.

    The two tools are thin wrappers over the plain functions above, bound to the supplied channel
    registry (inbound) and sender (outbound). Returns the FastMCP instance ready to ``run()`` over
    stdio, or to drive in-process.
    """
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("dbai-comms")

    @server.tool()
    def comms_fetch_reply(platform: str, checkpoint_id: str) -> dict[str, Any]:
        """Return {"reply": text|None}: the human's reply to a HITL checkpoint on this platform."""
        return {"reply": fetch_reply_via_registry(registry, platform, checkpoint_id)}

    @server.tool()
    def comms_post_message(platform: str, webhook_url: str, text: str) -> dict[str, Any]:
        """Post a visible text message to a platform channel; return {"posted": bool}."""
        return {"posted": post_message_via_sender(sender, platform, webhook_url, text)}

    return server
