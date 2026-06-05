"""
Unit tests for the Discord gateway snow bot.

Tests focus on process_snow_command() — the pure business-logic function extracted
from the event handler — so no discord.py objects or live connections are needed.
Covers: success reply, error reply, non-command rejection, field passthrough.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from snow_command_parser import SnowCommandParser


# ── Test doubles ──────────────────────────────────────────────────────────────


class FakeServiceNowApiClient:
    """Minimal fake for ServiceNowApiClient used in process_snow_command tests."""

    def __init__(
        self,
        created_record: dict[str, Any] | None = None,
        should_raise: Exception | None = None,
    ):
        self._created_record = created_record or {"number": "INC0099999", "sys_id": "abc123"}
        self._should_raise = should_raise
        self.instance_base_url = "https://dev275188.service-now.com"
        self.create_incident_calls: list[dict[str, Any]] = []

    def create_incident(
        self,
        short_description: str,
        description: str = "",
        priority_code: str = "3",
        category: str = "software",
    ) -> dict[str, Any]:
        self.create_incident_calls.append(
            {
                "short_description": short_description,
                "description": description,
                "priority_code": priority_code,
                "category": category,
            }
        )
        if self._should_raise is not None:
            raise self._should_raise
        return self._created_record


# ── process_snow_command tests ────────────────────────────────────────────────


def test_process_snow_command_returns_success_reply_with_incident_number() -> None:
    """GIVEN a valid !snow command WHEN processed THEN success reply contains incident number and URL."""
    from discord_command_listener import process_snow_command

    result = process_snow_command(
        message_content='!snow incident "Login broken" "Mobile users cannot sign in" priority:High',
        requester_display_name="Alice",
        command_parser=SnowCommandParser(),
        snow_api_client=FakeServiceNowApiClient(),
    )

    assert "INC0099999" in result
    assert "✅" in result
    assert "dev275188.service-now.com" in result


def test_process_snow_command_passes_all_fields_to_snow_client() -> None:
    """GIVEN a full command WHEN processed THEN all fields reach ServiceNowApiClient.create_incident."""
    from discord_command_listener import process_snow_command

    fake_client = FakeServiceNowApiClient()
    process_snow_command(
        message_content='!snow incident "CPU spike" "100% CPU for 15 minutes" priority:Critical category:Infrastructure',
        requester_display_name="Bob",
        command_parser=SnowCommandParser(),
        snow_api_client=fake_client,
    )

    assert len(fake_client.create_incident_calls) == 1
    call = fake_client.create_incident_calls[0]
    assert call["short_description"] == "CPU spike"
    assert call["description"] == "100% CPU for 15 minutes"
    assert call["priority_code"] == "1"
    assert call["category"] == "Infrastructure"


def test_process_snow_command_returns_error_reply_on_api_failure() -> None:
    """GIVEN a ServiceNow API failure WHEN processed THEN error reply is returned (no exception raised)."""
    from discord_command_listener import process_snow_command
    from intake_logic import ServiceNowApiError

    result = process_snow_command(
        message_content='!snow incident "title" "desc"',
        requester_display_name="Carol",
        command_parser=SnowCommandParser(),
        snow_api_client=FakeServiceNowApiClient(
            should_raise=ServiceNowApiError("ServiceNow API request failed with status 401.")
        ),
    )

    assert "❌" in result
    assert "401" in result


def test_process_snow_command_raises_value_error_for_non_command() -> None:
    """GIVEN a non-!snow message WHEN processed THEN ValueError is raised so on_message can skip silently."""
    from discord_command_listener import process_snow_command

    with pytest.raises(ValueError):
        process_snow_command(
            message_content="Has anyone seen the login issue?",
            requester_display_name="Dave",
            command_parser=SnowCommandParser(),
            snow_api_client=FakeServiceNowApiClient(),
        )


def test_process_snow_command_raises_value_error_for_unrecognised_snow_subcommand() -> None:
    """GIVEN a !snow command with unknown subcommand WHEN processed THEN ValueError is raised."""
    from discord_command_listener import process_snow_command

    with pytest.raises(ValueError):
        process_snow_command(
            message_content="!snow status",
            requester_display_name="Eve",
            command_parser=SnowCommandParser(),
            snow_api_client=FakeServiceNowApiClient(),
        )


# ── Environment factory tests ─────────────────────────────────────────────────


def test_run_raises_when_token_env_var_not_set() -> None:
    """GIVEN no DISCORD_SNOW_BOT_TOKEN in env WHEN run_snow_discord_bot called THEN RuntimeError is raised."""
    from discord_command_listener import run_snow_discord_bot
    import os

    env = {k: v for k, v in os.environ.items()}
    env.pop("DISCORD_SNOW_BOT_TOKEN", None)

    with patch.dict("os.environ", env, clear=True):
        with pytest.raises(RuntimeError, match="DISCORD_SNOW_BOT_TOKEN"):
            run_snow_discord_bot()


def test_run_raises_when_channel_id_not_set() -> None:
    """GIVEN token set but no channel ID WHEN run_snow_discord_bot called THEN RuntimeError is raised."""
    from discord_command_listener import run_snow_discord_bot
    import os

    env = {k: v for k, v in os.environ.items()}
    env["DISCORD_SNOW_BOT_TOKEN"] = "some-token"
    env.pop("DISCORD_SNOW_COMMAND_CHANNEL_ID", None)
    env.pop("DISCORD_CHANNEL_ID", None)

    with patch.dict("os.environ", env, clear=True):
        with pytest.raises(RuntimeError, match="channel"):
            run_snow_discord_bot()
