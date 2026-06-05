"""
Unit tests for the !snow incident command parser.

Covers: full command, optional-field defaults, non-command messages, all priority labels,
case-insensitivity, and malformed commands missing required quoted strings.
"""

from __future__ import annotations

import pytest

from snow_command_parser import (
    ParsedIncidentCommand,
    SnowCommandParser,
    SNOW_COMMAND_PREFIX,
    DEFAULT_PRIORITY_CODE,
    DEFAULT_CATEGORY,
)


@pytest.fixture()
def parser() -> SnowCommandParser:
    return SnowCommandParser()


# ── Happy path ───────────────────────────────────────────────────────────────


def test_parse_full_command_with_all_optional_fields(parser: SnowCommandParser) -> None:
    """GIVEN a complete command WHEN parsed THEN all fields are populated correctly."""
    result = parser.parse_command(
        '!snow incident "Login page error" "The login button on mobile is broken" priority:High category:Software'
    )

    assert result is not None
    assert result.short_description == "Login page error"
    assert result.description == "The login button on mobile is broken"
    assert result.priority_code == "2"  # High → "2"
    assert result.category == "Software"


def test_parse_command_with_only_required_fields(parser: SnowCommandParser) -> None:
    """GIVEN a command with only title and description WHEN parsed THEN defaults are applied."""
    result = parser.parse_command('!snow incident "Database slow" "Queries timing out after 5s"')

    assert result is not None
    assert result.short_description == "Database slow"
    assert result.description == "Queries timing out after 5s"
    assert result.priority_code == DEFAULT_PRIORITY_CODE
    assert result.category == DEFAULT_CATEGORY


def test_parse_command_with_only_priority_optional(parser: SnowCommandParser) -> None:
    """GIVEN a command with a priority but no category WHEN parsed THEN category defaults."""
    result = parser.parse_command('!snow incident "CPU spike" "Server at 100% CPU" priority:Critical')

    assert result is not None
    assert result.priority_code == "1"
    assert result.category == DEFAULT_CATEGORY


# ── Priority label mapping ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "priority_label, expected_code",
    [
        ("Critical", "1"),
        ("High", "2"),
        ("Medium", "3"),
        ("Low", "4"),
    ],
)
def test_priority_label_maps_to_correct_servicenow_code(
    parser: SnowCommandParser, priority_label: str, expected_code: str
) -> None:
    """GIVEN each priority label WHEN parsed THEN ServiceNow priority code is correct."""
    result = parser.parse_command(f'!snow incident "title" "description" priority:{priority_label}')
    assert result is not None
    assert result.priority_code == expected_code


def test_priority_label_is_case_insensitive(parser: SnowCommandParser) -> None:
    """GIVEN a lowercase priority label WHEN parsed THEN it maps correctly."""
    result = parser.parse_command('!snow incident "title" "desc" priority:high')
    assert result is not None
    assert result.priority_code == "2"


def test_unknown_priority_label_falls_back_to_medium(parser: SnowCommandParser) -> None:
    """GIVEN an unrecognised priority label WHEN parsed THEN defaults to Medium ('3')."""
    result = parser.parse_command('!snow incident "title" "desc" priority:Urgent')
    assert result is not None
    assert result.priority_code == DEFAULT_PRIORITY_CODE


# ── Rejection cases ───────────────────────────────────────────────────────────


def test_non_command_message_returns_none(parser: SnowCommandParser) -> None:
    """GIVEN a regular chat message WHEN parsed THEN None is returned."""
    assert parser.parse_command("Hello, has anyone seen the login issue?") is None


def test_different_snow_subcommand_returns_none(parser: SnowCommandParser) -> None:
    """GIVEN a !snow command with a different subcommand WHEN parsed THEN None is returned."""
    assert parser.parse_command("!snow status") is None
    assert parser.parse_command("!snow list") is None


def test_command_with_only_title_and_no_description_returns_none(parser: SnowCommandParser) -> None:
    """GIVEN a command with only one quoted string WHEN parsed THEN None is returned (description required)."""
    assert parser.parse_command('!snow incident "Only a title here"') is None


def test_empty_string_returns_none(parser: SnowCommandParser) -> None:
    """GIVEN an empty string WHEN parsed THEN None is returned."""
    assert parser.parse_command("") is None


# ── Command prefix variants ───────────────────────────────────────────────────


def test_command_prefix_must_match_exactly(parser: SnowCommandParser) -> None:
    """GIVEN a message with a different command prefix WHEN parsed THEN None is returned."""
    assert parser.parse_command('/snow incident "title" "desc"') is None
    assert parser.parse_command('snow incident "title" "desc"') is None
