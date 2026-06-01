# Unit tests for the Discord bot-identity verification helper.
#
# These prove the fail-fast guard that catches a wrong-token misconfiguration (the
# leftover GithubLink token that previously posted under the wrong identity silently).
# The Discord HTTP call is injected, so no network is touched.

import pytest

import discord_identity as identity


# ── is_sim_hitl_mode ────────────────────────────────────────────────────────────


def test_is_sim_hitl_mode_true_for_truthy_values():
    assert identity.is_sim_hitl_mode({"SIM_HITL_MODE": "true"}) is True
    assert identity.is_sim_hitl_mode({"SIM_HITL_MODE": "1"}) is True
    assert identity.is_sim_hitl_mode({"SIM_HITL_MODE": "YES"}) is True


def test_is_sim_hitl_mode_false_when_absent_or_off():
    assert identity.is_sim_hitl_mode({}) is False
    assert identity.is_sim_hitl_mode({"SIM_HITL_MODE": "false"}) is False


# ── verify_bot_identity ─────────────────────────────────────────────────────────


def test_verify_bot_identity_returns_username_on_match():
    resolved = identity.verify_bot_identity(
        "token-x",
        identity.EXPECTED_TESTBOT_USERNAME,
        fail_fast=True,
        fetch_username=lambda _token: "DBAI-TestBot",
    )
    assert resolved == "DBAI-TestBot"


def test_verify_bot_identity_raises_on_mismatch_when_fail_fast():
    # This is the GithubLink scenario: the token resolves to the wrong bot.
    with pytest.raises(identity.DiscordIdentityError) as raised:
        identity.verify_bot_identity(
            "token-x",
            identity.EXPECTED_TESTBOT_USERNAME,
            fail_fast=True,
            fetch_username=lambda _token: "GithubLink",
        )
    assert "GithubLink" in str(raised.value)
    assert "DBAI-TestBot" in str(raised.value)


def test_verify_bot_identity_warns_but_returns_on_mismatch_when_not_fail_fast():
    resolved = identity.verify_bot_identity(
        "token-x",
        identity.EXPECTED_TESTBOT_USERNAME,
        fail_fast=False,
        fetch_username=lambda _token: "GithubLink",
    )
    assert resolved == "GithubLink"


def test_verify_bot_identity_raises_on_fetch_failure_when_fail_fast():
    def _raise(_token):
        raise ConnectionError("discord unreachable")

    with pytest.raises(identity.DiscordIdentityError):
        identity.verify_bot_identity(
            "token-x",
            identity.EXPECTED_TESTBOT_USERNAME,
            fail_fast=True,
            fetch_username=_raise,
        )


def test_verify_bot_identity_returns_none_on_fetch_failure_when_not_fail_fast():
    def _raise(_token):
        raise ConnectionError("discord unreachable")

    resolved = identity.verify_bot_identity(
        "token-x",
        identity.EXPECTED_TESTBOT_USERNAME,
        fail_fast=False,
        fetch_username=_raise,
    )
    assert resolved is None
