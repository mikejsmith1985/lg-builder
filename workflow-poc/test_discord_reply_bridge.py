"""
Tests for the Discord reply bridge that projects chat replies into checkpoint files.
"""

from __future__ import annotations

import json

from admin_console_store import AdminConsoleStore
from discord_reply_bridge import DiscordReplyBridge


class _FakeDiscordResponse:
    """Minimal response object for Discord REST tests."""

    def __init__(self, payload: list[dict]):
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> list[dict]:
        return self.payload


def test_discord_reply_bridge_updates_pending_checkpoint_from_human_message(monkeypatch, tmp_path):
    """GIVEN a checkpoint reply in Discord WHEN the bridge polls THEN the checkpoint file is resolved."""
    checkpoint_id = "checkpoint-456"
    checkpoint_file_path = tmp_path / f"{checkpoint_id}.json"
    checkpoint_file_path.write_text(
        json.dumps(
            {
                "approval_status": "pending",
                "ticket_id": "INC-456",
                "raw_title": "Incident triage",
                "gap_analysis": {"summary": "Need approval", "questions": []},
                "po_questions": ["What is the launch date?"],
            }
        ),
        encoding="utf-8",
    )
    admin_console_store = AdminConsoleStore(database_path=str(tmp_path / "admin.sqlite3"))

    discord_messages = [
        {
            "id": "bot-message",
            "content": f"Checkpoint: `{checkpoint_id}` Questions:\n1. What is the launch date?",
            "author": {"bot": True, "username": "dbai-bot"},
        },
        {
            "id": "human-message",
            "content": f"checkpoint: {checkpoint_id} approve Acceptance criteria: launch on Friday.",
            "author": {"bot": False, "username": "product.owner"},
        },
    ]

    def fake_get(request_url, headers, params, timeout):
        del request_url, headers, params, timeout
        return _FakeDiscordResponse(discord_messages)

    monkeypatch.setattr("discord_reply_bridge.requests.get", fake_get)

    discord_reply_bridge = DiscordReplyBridge(
        bot_token="bot-token",
        channel_id="channel-123",
        admin_console_store=admin_console_store,
    )
    was_resolved = discord_reply_bridge.refresh_checkpoint_resolution(str(tmp_path), checkpoint_id)

    resolved_checkpoint = json.loads(checkpoint_file_path.read_text(encoding="utf-8"))
    stored_stop_event = admin_console_store.get_stop_event(checkpoint_id)

    assert was_resolved is True
    assert resolved_checkpoint["approval_status"] == "approved"
    assert "launch on Friday" in resolved_checkpoint["approval_notes"]
    assert resolved_checkpoint["approval_source"] == "discord"
    assert resolved_checkpoint["approval_responder_name"] == "product.owner"
    assert stored_stop_event is not None
    assert stored_stop_event.workflow_name == "INC-456"
    assert stored_stop_event.payload["po_questions"] == ["What is the launch date?"]
    assert stored_stop_event.payload["approval_source"] == "discord"
