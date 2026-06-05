"""
Tests for the thin comms MCP server (CA Phase 2).

The comms MCP server is the "library + MCP façade": it exposes the project's existing comms logic
(read replies via a HumanResponseChannel per platform; send via the notifier factory) as MCP tools
so an agent — or the MCP-client adapter the runner uses — can drive any platform uniformly.

The tool logic lives in plain functions (``fetch_reply_via_registry`` / ``post_message_via_sender``)
that are unit-testable directly; the FastMCP wrapper is thin glue. These tests exercise the logic and
confirm the server builds and registers the tools — no live MCP transport, no network.

RED first: ``comms_mcp_server`` does not exist yet.
"""

from __future__ import annotations

import tempfile

from comms_mcp_server import (
    build_channel_registry_from_environment,
    build_comms_mcp_server,
    fetch_reply_via_registry,
    post_message_via_sender,
)


class _FakeChannel:
    """A HumanResponseChannel that returns a canned reply for one checkpoint."""

    def __init__(self, replies: dict[str, str]):
        self._replies = replies

    def fetch_reply(self, checkpoint_id: str):
        return self._replies.get(checkpoint_id)


class _RecordingSender:
    """Captures posted messages instead of hitting a real webhook."""

    def __init__(self):
        self.posted: list[tuple[str, str, str]] = []

    def post(self, platform: str, webhook_url: str, text: str) -> bool:
        self.posted.append((platform, webhook_url, text))
        return True


# ── fetch_reply_via_registry ────────────────────────────────────────────────────


def test_fetch_reply_dispatches_to_the_named_platform_channel():
    registry = {"discord": _FakeChannel({"ckpt_1": "approve"})}
    assert fetch_reply_via_registry(registry, "discord", "ckpt_1") == "approve"


def test_fetch_reply_returns_none_for_unknown_platform():
    registry = {"discord": _FakeChannel({"ckpt_1": "approve"})}
    assert fetch_reply_via_registry(registry, "teams", "ckpt_1") is None


def test_fetch_reply_returns_none_when_channel_has_no_reply():
    registry = {"discord": _FakeChannel({})}
    assert fetch_reply_via_registry(registry, "discord", "ckpt_missing") is None


# ── post_message_via_sender ─────────────────────────────────────────────────────


def test_post_message_dispatches_to_the_sender():
    sender = _RecordingSender()
    ok = post_message_via_sender(sender, "teams", "https://hook", "PR ready for review")
    assert ok is True
    assert sender.posted == [("teams", "https://hook", "PR ready for review")]


# ── server wiring ───────────────────────────────────────────────────────────────


# ── registry assembly from environment ───────────────────────────────────────────


def _store_in(tmpdir):
    from admin_console_store import AdminConsoleStore

    return AdminConsoleStore(database_path=f"{tmpdir}/admin.sqlite3")


def test_registry_from_environment_is_empty_when_no_platform_configured(monkeypatch):
    for var in (
        "DISCORD_BOT_TOKEN",
        "DISCORD_CHANNEL_ID",
        "TEAMS_GRAPH_ACCESS_TOKEN",
        "TEAMS_TEAM_ID",
        "TEAMS_CHANNEL_ID",
    ):
        monkeypatch.delenv(var, raising=False)
    with tempfile.TemporaryDirectory() as tmpdir:
        registry = build_channel_registry_from_environment(_store_in(tmpdir))
    assert registry == {}


def test_registry_from_environment_includes_teams_when_credentials_present(monkeypatch):
    for var in ("DISCORD_BOT_TOKEN", "DISCORD_CHANNEL_ID"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("TEAMS_GRAPH_ACCESS_TOKEN", "tok")
    monkeypatch.setenv("TEAMS_TEAM_ID", "team-1")
    monkeypatch.setenv("TEAMS_CHANNEL_ID", "chan-1")
    with tempfile.TemporaryDirectory() as tmpdir:
        registry = build_channel_registry_from_environment(_store_in(tmpdir))
    assert "teams" in registry
    assert "discord" not in registry


def test_build_comms_mcp_server_registers_both_tools():
    """The FastMCP server builds and exposes comms_fetch_reply + comms_post_message."""
    import asyncio

    registry = {"discord": _FakeChannel({"ckpt_1": "verified"})}
    server = build_comms_mcp_server(registry=registry, sender=_RecordingSender())

    tools = asyncio.run(server.list_tools())
    tool_names = {tool.name for tool in tools}
    assert "comms_fetch_reply" in tool_names
    assert "comms_post_message" in tool_names
