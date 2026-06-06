"""
Tests that the admin-console per-persona SimHITL auto-respond toggles actually gate which persona
auto-answers. Replaces the old normal|escalation|all enum: each persona now has its own boolean
(sim_hitl_testbot_responds / sim_hitl_bossbot_responds), so the escalation test is simply "TestBot
off". The legacy enum is still honored on read (see test_conversation_policy_legacy_mode_backcompat).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

# discord_hitl_bot imports discord.py; skip cleanly when it isn't installed locally (it is in the image).
bot = pytest.importorskip("discord_hitl_bot")


def _store(*, enabled: bool, testbot: bool = True, bossbot: bool = False):
    policy = SimpleNamespace(
        sim_hitl_enabled=enabled,
        sim_hitl_testbot_responds=testbot,
        sim_hitl_bossbot_responds=bossbot,
    )
    config = SimpleNamespace(runtime=SimpleNamespace(conversation_policy=policy))
    return SimpleNamespace(get_active_config=lambda: config)


def test_testbot_answers_only_when_its_toggle_is_on():
    assert bot.testbot_should_answer(_store(enabled=True, testbot=True)) is True
    # The escalation test: TestBot toggle off → it stays silent so the response SLA fires.
    assert bot.testbot_should_answer(_store(enabled=True, testbot=False)) is False
    # SimHITL master off → never auto-answers regardless of the per-persona toggle.
    assert bot.testbot_should_answer(_store(enabled=False, testbot=True)) is False


def test_bossbot_answers_only_when_its_toggle_is_on():
    assert bot.bossbot_should_answer(_store(enabled=True, bossbot=True)) is True
    assert bot.bossbot_should_answer(_store(enabled=True, bossbot=False)) is False
    # SimHITL master off → never auto-answers regardless of the per-persona toggle.
    assert bot.bossbot_should_answer(_store(enabled=False, bossbot=True)) is False


def test_persona_flags_failsafe_on_missing_store():
    # Fail safe to the dataclass defaults: TestBot answers, BossBot silent.
    assert bot.testbot_should_answer(None) is False  # master gate also off → silent
    assert bot.bossbot_should_answer(None) is False
    assert bot._persona_responds(None, persona="testbot") is True
    assert bot._persona_responds(None, persona="bossbot") is False


def test_conversation_policy_legacy_mode_backcompat():
    """A config persisted with the old sim_hitl_mode enum still resolves to the right persona flags."""
    from admin_console_models import ConversationPolicyConfig

    normal = ConversationPolicyConfig.from_dict({"sim_hitl_mode": "normal"})
    assert (normal.sim_hitl_testbot_responds, normal.sim_hitl_bossbot_responds) == (True, False)

    escalation = ConversationPolicyConfig.from_dict({"sim_hitl_mode": "escalation"})
    assert (escalation.sim_hitl_testbot_responds, escalation.sim_hitl_bossbot_responds) == (False, True)

    all_mode = ConversationPolicyConfig.from_dict({"sim_hitl_mode": "all"})
    assert (all_mode.sim_hitl_testbot_responds, all_mode.sim_hitl_bossbot_responds) == (True, True)

    # New keys win over a (stale) legacy enum if both somehow appear.
    mixed = ConversationPolicyConfig.from_dict(
        {"sim_hitl_mode": "escalation", "sim_hitl_testbot_responds": True, "sim_hitl_bossbot_responds": False}
    )
    assert (mixed.sim_hitl_testbot_responds, mixed.sim_hitl_bossbot_responds) == (True, False)
