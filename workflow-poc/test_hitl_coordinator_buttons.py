"""
Tests that HITLCoordinator posts decision buttons for build/production checkpoints (Phase 3c hook).

When a PR-review or production-verify checkpoint is created, the coordinator posts clickable Discord
buttons (push-based reply). Intake / PR-URL checkpoints get no buttons (they need a modal). Verified
with a mocked poster + env — no Discord/network.
"""

from __future__ import annotations

import tempfile

import discord_hitl_buttons
from hitl_coordinator import HITLCoordinator


class _FakeNotifier:
    def notify_checkpoint_created(self, checkpoint):
        pass


def _coordinator(tmp):
    return HITLCoordinator(checkpoint_directory=tmp, notification_adapter=_FakeNotifier())


def _capture_posts(monkeypatch):
    posted = []
    monkeypatch.setattr(
        discord_hitl_buttons,
        "post_checkpoint_buttons",
        lambda token, channel, content, cid, status, **kw: posted.append((channel, cid, status)) or True,
    )
    return posted


def test_pr_review_checkpoint_posts_buttons(monkeypatch):
    monkeypatch.setenv("DBAI_TESTBOT", "tok")
    monkeypatch.setenv("DISCORD_CHANNEL_ID", "12345")
    posted = _capture_posts(monkeypatch)
    with tempfile.TemporaryDirectory() as tmp:
        cp = _coordinator(tmp).create_checkpoint("build_waiting_pr_review", "developer", "PR ready")
    assert len(posted) == 1
    assert posted[0][0] == "12345"
    assert posted[0][1] == cp.checkpoint_id
    assert posted[0][2] == "WAITING_PR_REVIEW"


def test_production_verify_checkpoint_posts_buttons(monkeypatch):
    monkeypatch.setenv("DBAI_TESTBOT", "tok")
    monkeypatch.setenv("DISCORD_CHANNEL_ID", "12345")
    posted = _capture_posts(monkeypatch)
    with tempfile.TemporaryDirectory() as tmp:
        _coordinator(tmp).create_checkpoint("production_waiting_verify", "qa", "deployed")
    assert len(posted) == 1
    assert posted[0][2] == "VERIFYING_PRODUCTION"


def test_intake_checkpoint_posts_no_buttons(monkeypatch):
    monkeypatch.setenv("DBAI_TESTBOT", "tok")
    monkeypatch.setenv("DISCORD_CHANNEL_ID", "12345")
    posted = _capture_posts(monkeypatch)
    with tempfile.TemporaryDirectory() as tmp:
        _coordinator(tmp).create_checkpoint("waiting_po_input", "po", "questions")
    assert posted == []


def test_no_buttons_without_bot_token(monkeypatch):
    monkeypatch.delenv("DBAI_TESTBOT", raising=False)
    monkeypatch.delenv("DISCORD_TEST_BOT_TOKEN", raising=False)
    monkeypatch.delenv("DISCORD_BOT_TOKEN", raising=False)
    monkeypatch.setenv("DISCORD_CHANNEL_ID", "12345")
    posted = _capture_posts(monkeypatch)
    with tempfile.TemporaryDirectory() as tmp:
        _coordinator(tmp).create_checkpoint("build_waiting_pr_review", "developer", "PR ready")
    assert posted == []
