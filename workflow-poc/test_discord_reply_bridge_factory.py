"""
Tests for the intake DiscordReplyBridge factory's bot-reply gating (SimHITL authority).

In SimHITL mode the Product-Owner answer is posted by the DBAI-TestBot — a *bot* — so the intake
reply bridge MUST accept bot-authored replies, or the testbot's answer is skipped and intake never
resumes. SimHITL mode (SIM_HITL_MODE) is authoritative, matching the runner; the explicit
DISCORD_TEST_ALLOW_BOT_REPLIES env still force-enables it for non-SimHITL test setups.

Regression guard for a live-deploy bug: the deployed container set SIM_HITL_MODE but not
DISCORD_TEST_ALLOW_BOT_REPLIES, so the bridge silently ignored the testbot's reply.
"""

from __future__ import annotations

import discord_reply_bridge as drb


def _common_monkeypatch(monkeypatch, tmp_path, *, sim_hitl: bool):
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "tok-testbot")
    monkeypatch.setenv("DISCORD_CHANNEL_ID", "123456")
    monkeypatch.delenv("DISCORD_TEST_ALLOW_BOT_REPLIES", raising=False)
    monkeypatch.delenv("DISCORD_ALLOW_SELF_REPLY", raising=False)
    monkeypatch.setenv("ADMIN_CONSOLE_DB_PATH", str(tmp_path / "admin.sqlite3"))
    monkeypatch.setattr(drb, "is_sim_hitl_mode", lambda: sim_hitl)
    monkeypatch.setattr(drb, "verify_bot_identity", lambda *a, **k: None)
    monkeypatch.setattr(drb, "build_text_llm_client_from_environment", lambda: None)


def test_simhitl_mode_enables_bot_replies_without_the_env_flag(monkeypatch, tmp_path):
    _common_monkeypatch(monkeypatch, tmp_path, sim_hitl=True)
    bridge = drb.build_discord_reply_bridge_from_environment()
    assert bridge is not None
    assert bridge.allow_bot_replies is True


def test_non_simhitl_without_flag_keeps_bot_replies_off(monkeypatch, tmp_path):
    _common_monkeypatch(monkeypatch, tmp_path, sim_hitl=False)
    bridge = drb.build_discord_reply_bridge_from_environment()
    assert bridge is not None
    assert bridge.allow_bot_replies is False


def test_non_simhitl_with_explicit_flag_enables_bot_replies(monkeypatch, tmp_path):
    _common_monkeypatch(monkeypatch, tmp_path, sim_hitl=False)
    monkeypatch.setenv("DISCORD_TEST_ALLOW_BOT_REPLIES", "true")
    bridge = drb.build_discord_reply_bridge_from_environment()
    assert bridge is not None
    assert bridge.allow_bot_replies is True
