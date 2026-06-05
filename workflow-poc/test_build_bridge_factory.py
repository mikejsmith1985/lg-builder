"""
Tests for the build/production BuildProductionDiscordBridge factory's bot-reply gating.

In SimHITL mode the build/production HITL decisions (PR URL, approve, verified) are posted by the
DBAI-TestBot / DBAI-BossBot — bots — so the bridge MUST accept bot replies, or the
build_waiting_dev / PR-review / production-verify checkpoints never resolve. SimHITL mode
(SIM_HITL_MODE) is authoritative, matching the runner and the intake reply bridge; the explicit
DISCORD_TEST_ALLOW_BOT_REPLIES env still force-enables it for non-SimHITL test setups.

Regression guard for a live-deploy bug: the deployed container set SIM_HITL_MODE but not
DISCORD_TEST_ALLOW_BOT_REPLIES, so the bridge ignored the testbot's PR/approve/verify replies and
builds stayed stuck at build_waiting_dev.
"""

from __future__ import annotations

import build_production_discord_bridge as bpb
from admin_console_store import AdminConsoleStore


def _setup(monkeypatch, tmp_path, *, sim_hitl: bool):
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "tok-testbot")
    monkeypatch.setenv("DISCORD_CHANNEL_ID", "123456")
    monkeypatch.delenv("DISCORD_TEST_ALLOW_BOT_REPLIES", raising=False)
    monkeypatch.delenv("DBAI_TESTBOT", raising=False)
    monkeypatch.delenv("DISCORD_TEST_BOT_TOKEN", raising=False)
    monkeypatch.delenv("DISCORD_ESCALATION_CHANNEL_ID", raising=False)
    monkeypatch.setattr(bpb, "is_sim_hitl_mode", lambda: sim_hitl)
    monkeypatch.setattr(bpb, "verify_bot_identity", lambda *a, **k: None)
    return AdminConsoleStore(database_path=str(tmp_path / "admin.sqlite3"))


def test_simhitl_mode_enables_bot_replies_without_the_env_flag(monkeypatch, tmp_path):
    store = _setup(monkeypatch, tmp_path, sim_hitl=True)
    bridge = bpb.build_discord_bridge_from_environment(store)
    assert bridge is not None
    assert bridge._allow_bot_replies is True


def test_non_simhitl_without_flag_keeps_bot_replies_off(monkeypatch, tmp_path):
    store = _setup(monkeypatch, tmp_path, sim_hitl=False)
    bridge = bpb.build_discord_bridge_from_environment(store)
    assert bridge is not None
    assert bridge._allow_bot_replies is False


def test_non_simhitl_with_explicit_flag_enables_bot_replies(monkeypatch, tmp_path):
    store = _setup(monkeypatch, tmp_path, sim_hitl=False)
    monkeypatch.setenv("DISCORD_TEST_ALLOW_BOT_REPLIES", "true")
    bridge = bpb.build_discord_bridge_from_environment(store)
    assert bridge is not None
    assert bridge._allow_bot_replies is True
