"""
Tests that the admin-console SimHITL *mode* (normal | escalation | all) actually gates which persona
auto-answers — the dropdown was previously stored but never consumed, so 'escalation' was a no-op and
the TestBot answered anyway (the response SLA never fired → no escalation).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

# discord_hitl_bot imports discord.py; skip cleanly when it isn't installed locally (it is in the image).
bot = pytest.importorskip("discord_hitl_bot")


def _store(*, enabled: bool, mode: str):
    policy = SimpleNamespace(sim_hitl_enabled=enabled, sim_hitl_mode=mode)
    config = SimpleNamespace(runtime=SimpleNamespace(conversation_policy=policy))
    return SimpleNamespace(get_active_config=lambda: config)


def test_testbot_answers_in_normal_and_all_but_not_escalation():
    assert bot.testbot_should_answer(_store(enabled=True, mode="normal")) is True
    assert bot.testbot_should_answer(_store(enabled=True, mode="all")) is True
    # The whole point: in escalation mode the TestBot stays silent so the SLA fires.
    assert bot.testbot_should_answer(_store(enabled=True, mode="escalation")) is False
    # SimHITL off → never auto-answers regardless of mode.
    assert bot.testbot_should_answer(_store(enabled=False, mode="normal")) is False


def test_bossbot_answers_only_in_escalation_and_all():
    assert bot.bossbot_should_answer(_store(enabled=True, mode="escalation")) is True
    assert bot.bossbot_should_answer(_store(enabled=True, mode="all")) is True
    assert bot.bossbot_should_answer(_store(enabled=True, mode="normal")) is False
    assert bot.bossbot_should_answer(_store(enabled=False, mode="escalation")) is False


def test_mode_failsafe_normal_on_missing_store():
    assert bot.get_sim_hitl_mode(None) == "normal"
