"""
Tests for the cold-start configurator (startup_configure.py).

Focused on the notification-channel seeding that bug B1 turned up: the runner's HITL
notification adapter only fans out to enabled channels whose notify_on_stop is set, so the
PRIMARY poc-chat channel must be seeded on every cold start or production-verification
checkpoint notifications silently fall back to the console instead of reaching Discord.
"""

from __future__ import annotations

import startup_configure


def _capture_channels(monkeypatch) -> list[dict]:
    """Patch the HTTP channel POST so we can assert what would be seeded."""
    posted: list[dict] = []

    def _fake_post_channel(data: dict) -> dict:
        posted.append(data)
        return data

    monkeypatch.setattr(startup_configure, "_post_channel", _fake_post_channel)
    return posted


def test_primary_poc_chat_channel_is_seeded_with_notify_on_stop(monkeypatch):
    """GIVEN a primary Discord webhook in the environment
    WHEN cold-start channel configuration runs
    THEN poc-chat is seeded as an enabled notify_on_stop channel so HITL checkpoint
    notifications (including production verification) reach Discord — the B1 fix.
    """
    posted = _capture_channels(monkeypatch)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.test/primary")
    monkeypatch.delenv("DISCORD_ESCALATION_WEBHOOK_URL", raising=False)

    startup_configure._configure_notification_channels()

    primary = next((c for c in posted if c["channel_name"] == "poc-chat"), None)
    assert primary is not None, f"poc-chat must be seeded; got {[c['channel_name'] for c in posted]}"
    assert primary["is_enabled"] is True
    assert primary["notify_on_stop"] is True, "HITL checkpoints require notify_on_stop on the primary channel"
    assert primary["platform"] == "discord"


def test_both_primary_and_escalation_channels_are_seeded(monkeypatch):
    """Both poc-chat and poc-escalation-chat are seeded when both webhooks are present."""
    posted = _capture_channels(monkeypatch)
    monkeypatch.setattr(startup_configure, "_delete_channel", lambda name: None)
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.test/primary")
    monkeypatch.setenv("DISCORD_ESCALATION_WEBHOOK_URL", "https://discord.test/escalation")

    startup_configure._configure_notification_channels()

    seeded_names = {c["channel_name"] for c in posted}
    assert seeded_names == {"poc-chat", "poc-escalation-chat"}, f"got {seeded_names}"


def test_escalation_channel_is_escalation_only_not_notify_on_stop(monkeypatch):
    """GIVEN both webhooks WHEN channels are seeded THEN the escalation channel is escalation-only
    (notify_on_stop False) so the HITL checkpoint adapter does not fan the DoR question to it —
    the cause of the duplicate Discord post. The primary channel keeps notify_on_stop True."""
    posted = _capture_channels(monkeypatch)
    deleted: list[str] = []
    monkeypatch.setattr(startup_configure, "_delete_channel", lambda name: deleted.append(name))
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.test/primary")
    monkeypatch.setenv("DISCORD_ESCALATION_WEBHOOK_URL", "https://discord.test/escalation")

    startup_configure._configure_notification_channels()

    escalation = next(c for c in posted if c["channel_name"] == "poc-escalation-chat")
    assert escalation["notify_on_stop"] is False, "escalation channel must NOT fire on HITL stop"
    assert escalation["notify_on_complete"] is False
    assert escalation["notify_on_error"] is False
    primary = next(c for c in posted if c["channel_name"] == "poc-chat")
    assert primary["notify_on_stop"] is True, "primary channel still carries the HITL checkpoint"
    # The escalation channel is converged (delete-then-recreate) so an old mis-seeded row is fixed.
    assert "poc-escalation-chat" in deleted


def test_runtime_seed_never_injects_an_llm_key_and_defaults_rest(monkeypatch):
    """The cold-start runtime seed must NOT inject an LLM key — it sends the keep-existing sentinel
    so the per-user key (entered in the console) is the single source — and it defaults the live
    integration to REST regardless of a stale container INTEGRATION_MODE."""
    captured: dict = {}

    def _fake_put(path: str, data: dict) -> dict:
        captured["path"] = path
        captured["data"] = data
        return data

    monkeypatch.setattr(startup_configure, "_put", _fake_put)
    monkeypatch.setenv("INTEGRATION_MODE", "mcp")  # stale container value must not leak into the seed
    monkeypatch.delenv("INTEGRATION_MODE_DEFAULT", raising=False)

    startup_configure._configure_runtime()

    ai_runtime = captured["data"]["ai_runtime"]
    assert ai_runtime["credential_reference"] == "__KEY_STORED__", "must keep existing key, never seed one"
    assert ai_runtime["integration_mode"] == "rest"


def test_no_primary_channel_seeded_without_webhook(monkeypatch):
    """Without a primary webhook, poc-chat is not seeded (nothing to point it at)."""
    posted = _capture_channels(monkeypatch)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("DISCORD_ESCALATION_WEBHOOK_URL", raising=False)

    startup_configure._configure_notification_channels()

    assert all(c["channel_name"] != "poc-chat" for c in posted)
