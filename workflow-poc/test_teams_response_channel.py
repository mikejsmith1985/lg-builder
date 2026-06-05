"""
Tests for TeamsResponseChannel — reading HITL replies from Microsoft Teams (CA Phase 4).

TeamsResponseChannel is the *second* concrete ``HumanResponseChannel`` (Discord was first), proving
the comms-agnostic seam is real and not Discord-shaped: adding a platform is a new channel in the
registry, not a workflow change. It reads a human's checkpoint reply from a Teams channel via the
Microsoft Graph API.

Contract-tested only: the Graph message fetch is injected as a plain callable, so these tests use a
fake — no live Graph, no Azure Bot registration, no network. Live wiring
(``build_teams_response_channel_from_environment``) is exercised only for its credential-gating
behaviour; the live Graph path is deferred until the tenant's Azure Bot + admin-consent exist.

RED first: ``teams_response_channel`` does not exist yet.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone

from admin_console_store import AdminConsoleStore
from build_production_discord_bridge import resolve_pending_checkpoints
from comms_mcp_server import fetch_reply_via_registry
from human_response_channel import HumanResponseChannel
from schemas import BuildState, WorkflowStatus
from teams_response_channel import (
    TeamsResponseChannel,
    build_teams_response_channel_from_environment,
    find_reply_in_teams_messages,
)


def _graph_message(checkpoint_id: str, *, author: str | None = "Jane PO", html_body: str | None = None):
    """Build a Graph channel-message payload referencing a checkpoint id."""
    body = html_body if html_body is not None else f"<p>{checkpoint_id} approved — ship it</p>"
    from_payload = {"user": {"displayName": author}} if author is not None else {"application": {"displayName": "bot"}}
    return {
        "id": "msg_1",
        "from": from_payload,
        "body": {"contentType": "html", "content": body},
        "createdDateTime": "2026-06-05T12:00:00Z",
    }


def _fetcher(messages):
    """A TeamsMessageFetcher that returns a canned message list."""
    def _fetch():
        return list(messages)
    return _fetch


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Protocol conformance ────────────────────────────────────────────────────────


def test_teams_channel_is_a_human_response_channel():
    channel = TeamsResponseChannel(message_fetcher=_fetcher([]))
    assert isinstance(channel, HumanResponseChannel)


# ── fetch_reply ─────────────────────────────────────────────────────────────────


def test_fetch_reply_returns_matching_message_content():
    checkpoint_id = "build_waiting_dev_20260605_120000_001"
    channel = TeamsResponseChannel(message_fetcher=_fetcher([_graph_message(checkpoint_id)]))
    reply = channel.fetch_reply(checkpoint_id)
    assert reply is not None
    assert checkpoint_id in reply
    assert "approved" in reply


def test_fetch_reply_returns_none_when_no_message_references_checkpoint():
    channel = TeamsResponseChannel(message_fetcher=_fetcher([_graph_message("some_other_checkpoint")]))
    assert channel.fetch_reply("build_waiting_dev_target") is None


def test_fetch_reply_skips_messages_without_a_human_user_author():
    """Application/system messages (no ``from.user``) must never be read as a human reply."""
    checkpoint_id = "ckpt_bot"
    bot_message = _graph_message(checkpoint_id, author=None)
    channel = TeamsResponseChannel(message_fetcher=_fetcher([bot_message]))
    assert channel.fetch_reply(checkpoint_id) is None


def test_fetch_reply_strips_html_and_collapses_whitespace():
    checkpoint_id = "ckpt_html"
    html_body = f"<div>  <b>{checkpoint_id}</b>   &amp;   <i>approve</i>  </div>"
    channel = TeamsResponseChannel(message_fetcher=_fetcher([_graph_message(checkpoint_id, html_body=html_body)]))
    reply = channel.fetch_reply(checkpoint_id)
    assert reply == f"{checkpoint_id} & approve"


def test_find_reply_picks_the_first_matching_message():
    """Graph returns newest-first; the first match wins so the latest reply is taken."""
    checkpoint_id = "ckpt_order"
    newest = _graph_message(checkpoint_id, html_body=f"<p>{checkpoint_id} latest</p>")
    older = _graph_message(checkpoint_id, html_body=f"<p>{checkpoint_id} older</p>")
    assert find_reply_in_teams_messages([newest, older], checkpoint_id) == f"{checkpoint_id} latest"


# ── Registry + end-to-end resolver ──────────────────────────────────────────────


def test_registry_dispatches_to_teams_channel():
    checkpoint_id = "ckpt_reg"
    registry = {"teams": TeamsResponseChannel(message_fetcher=_fetcher([_graph_message(checkpoint_id)]))}
    reply = fetch_reply_via_registry(registry, "teams", checkpoint_id)
    assert reply is not None and checkpoint_id in reply


def test_resolver_resolves_a_paused_run_over_teams_end_to_end():
    """The Phase-1 resolver resolves a paused build run THROUGH TeamsResponseChannel — no Discord."""
    checkpoint_id = "build_waiting_dev_20260605_120000_001"
    pr_url = "https://github.com/org/repo/pull/9"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = AdminConsoleStore(database_path=f"{tmpdir}/admin.sqlite3")
        store.upsert_build_run(
            BuildState(
                build_run_id="build_001",
                intake_ticket_id="SNow-1",
                jira_issue_id="PROJ-1",
                workflow_status=WorkflowStatus.WAITING_DEV,
                assigned_developer="dev@example.com",
                created_timestamp=_now_iso(),
                updated_timestamp=_now_iso(),
                audit_log=[{"event": "WAITING_DEV", "details": f"Checkpoint: {checkpoint_id}"}],
            )
        )
        message = _graph_message(checkpoint_id, html_body=f"<p>{checkpoint_id} {pr_url}</p>")
        channel = TeamsResponseChannel(message_fetcher=_fetcher([message]))

        summary = resolve_pending_checkpoints(store, channel)

        assert summary["build_resolved"] == 1
        context, response = store.get_build_resume_pending("build_001")
        assert context == "dev_submitted_pr"
        assert "github.com" in response


# ── Credential gating (live path deferred) ──────────────────────────────────────


def test_build_from_environment_returns_none_without_credentials(monkeypatch):
    for var in ("TEAMS_GRAPH_ACCESS_TOKEN", "TEAMS_TEAM_ID", "TEAMS_CHANNEL_ID"):
        monkeypatch.delenv(var, raising=False)
    assert build_teams_response_channel_from_environment() is None


def test_build_from_environment_returns_channel_when_credentials_present(monkeypatch):
    monkeypatch.setenv("TEAMS_GRAPH_ACCESS_TOKEN", "tok")
    monkeypatch.setenv("TEAMS_TEAM_ID", "team-1")
    monkeypatch.setenv("TEAMS_CHANNEL_ID", "chan-1")
    channel = build_teams_response_channel_from_environment()
    assert isinstance(channel, TeamsResponseChannel)
