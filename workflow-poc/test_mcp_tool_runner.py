"""
Tests for the one-shot MCP tool runner helper.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from mcp_tool_runner import decode_tool_arguments, extract_tool_payload, resolve_server_script_path


def test_resolve_server_script_path_rejects_unknown_server_name():
    """GIVEN an unsupported server name WHEN resolving the script path THEN a clear error is raised."""
    with pytest.raises(ValueError, match="Unsupported MCP server"):
        resolve_server_script_path("unknown")


def test_decode_tool_arguments_returns_none_when_not_provided():
    """GIVEN no argument JSON WHEN decoded THEN no tool arguments are returned."""
    assert decode_tool_arguments(None) is None


def test_decode_tool_arguments_rejects_non_object_json():
    """GIVEN non-object JSON WHEN decoded THEN a clear error is raised."""
    with pytest.raises(ValueError, match="JSON object"):
        decode_tool_arguments("[]")


def test_extract_tool_payload_prefers_structured_content():
    """GIVEN structured MCP content WHEN extracted THEN the structured payload is returned."""
    tool_result = SimpleNamespace(structuredContent={"status": "ok"}, content=[])
    assert extract_tool_payload(tool_result) == {"status": "ok"}


def test_extract_tool_payload_parses_single_json_text_fragment():
    """GIVEN one JSON text fragment WHEN extracted THEN it is parsed as JSON."""
    tool_result = SimpleNamespace(
        structuredContent=None,
        content=[SimpleNamespace(text='{"status":"ok"}')],
    )
    assert extract_tool_payload(tool_result) == {"status": "ok"}
