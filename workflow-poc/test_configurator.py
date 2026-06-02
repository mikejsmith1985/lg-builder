"""
Tests for the configurator tools and the streaming ConfiguratorAgent tool loop.

The agent is driven by a scripted fake streaming client so the full text-stream + tool
loop is exercised end to end (including a real template apply against a temp store)
without any live API key.
"""

from __future__ import annotations

import json
import tempfile
from typing import Any, AsyncGenerator

import pytest

from admin_console_store import AdminConsoleStore
from configurator_agent import ConfiguratorAgent
from configurator_tools import (
    TOOL_APPLY_WORKFLOW_TEMPLATE,
    TOOL_GET_CURRENT_CONFIG,
    TOOL_LIST_WORKFLOW_TEMPLATES,
    TOOL_SET_WORKFLOW_BLUEPRINT,
    TOOL_VALIDATE_WORKFLOW_BLUEPRINT,
    execute_configurator_tool,
)
from streaming_llm_client import EVENT_FINAL, EVENT_TEXT_DELTA, EVENT_TOOL_USE


def _temp_store() -> AdminConsoleStore:
    """A store on a throwaway database; built-in templates are seeded on init."""
    temp_directory = tempfile.mkdtemp()
    return AdminConsoleStore(database_path=f"{temp_directory}/configurator.sqlite3")


# ── Tool executor tests ────────────────────────────────────────────────────────


def test_list_workflow_templates_tool_returns_builtins():
    """GIVEN a seeded store WHEN listing templates via the tool THEN the four builtins are returned."""
    store = _temp_store()
    result = json.loads(execute_configurator_tool(TOOL_LIST_WORKFLOW_TEMPLATES, {}, store))
    template_ids = {entry["template_id"] for entry in result}
    assert "sdlc_feature_delivery" in template_ids
    assert len(result) == 4


def test_apply_template_tool_applies_and_summarizes():
    """GIVEN the BPA template WHEN applied via the tool THEN it saves and reports the new state."""
    store = _temp_store()
    result = json.loads(
        execute_configurator_tool(TOOL_APPLY_WORKFLOW_TEMPLATE, {"template_id": "bpa_approval"}, store)
    )
    assert result["applied_template_id"] == "bpa_approval"
    assert result["result"]["is_not_ready_path_enabled"] is False
    assert store.get_active_config().workflow_blueprint.is_not_ready_path_enabled is False


def test_apply_unknown_template_tool_lists_available():
    """GIVEN an unknown id WHEN applied via the tool THEN it returns a recoverable message."""
    store = _temp_store()
    result = execute_configurator_tool(TOOL_APPLY_WORKFLOW_TEMPLATE, {"template_id": "nope"}, store)
    assert "No template with id 'nope'" in result
    assert "sdlc_feature_delivery" in result


def test_get_current_config_tool_summarizes_after_apply():
    """GIVEN an applied template WHEN reading config via the tool THEN a secret-free summary returns."""
    store = _temp_store()
    execute_configurator_tool(TOOL_APPLY_WORKFLOW_TEMPLATE, {"template_id": "sdlc_feature_delivery"}, store)
    summary = json.loads(execute_configurator_tool(TOOL_GET_CURRENT_CONFIG, {}, store))
    assert summary["pipeline_steps"][:2] == ["intake", "validation"]
    assert "password" not in summary  # never leaks credentials


def test_validate_blueprint_tool_accepts_valid_and_rejects_invalid():
    """GIVEN blueprints WHEN validated via the tool THEN valid passes and invalid explains why."""
    store = _temp_store()
    valid_input = {
        "pipeline_steps": ["intake", "validation", "jira_create", "servicenow_writeback"],
        "is_not_ready_path_enabled": False,
        "ready_path_steps": ["jira_create", "servicenow_writeback"],
        "not_ready_path_steps": [],
    }
    assert execute_configurator_tool(TOOL_VALIDATE_WORKFLOW_BLUEPRINT, valid_input, store) == "Valid blueprint."

    invalid_input = {**valid_input, "pipeline_steps": ["validation", "intake"]}
    invalid_result = execute_configurator_tool(TOOL_VALIDATE_WORKFLOW_BLUEPRINT, invalid_input, store)
    assert "Invalid blueprint" in invalid_result


def test_set_blueprint_tool_saves_valid_and_rejects_invalid():
    """GIVEN a valid blueprint WHEN set via the tool THEN it persists; invalid leaves config untouched."""
    store = _temp_store()
    valid_input = {
        "pipeline_steps": ["intake", "validation", "jira_create", "servicenow_writeback"],
        "is_not_ready_path_enabled": False,
        "ready_path_steps": ["jira_create", "servicenow_writeback"],
        "not_ready_path_steps": [],
    }
    saved = json.loads(execute_configurator_tool(TOOL_SET_WORKFLOW_BLUEPRINT, valid_input, store))
    assert saved["saved"] is True
    assert store.get_active_config().workflow_blueprint.is_not_ready_path_enabled is False

    invalid_result = execute_configurator_tool(
        TOOL_SET_WORKFLOW_BLUEPRINT, {**valid_input, "ready_path_steps": ["servicenow_writeback"]}, store
    )
    assert "Invalid blueprint, nothing was saved" in invalid_result


# ── Agent streaming tool-loop test ─────────────────────────────────────────────


class _FakeStreamingClient:
    """A streaming client that replays scripted turns of events for ConfiguratorAgent."""

    def __init__(self, scripted_turns: list[list[dict[str, Any]]]):
        self._scripted_turns = scripted_turns
        self._turn_index = 0

    async def stream_message(self, *, system_prompt, tools, messages) -> AsyncGenerator[dict, None]:
        turn_events = self._scripted_turns[self._turn_index]
        self._turn_index += 1
        for stream_event in turn_events:
            yield stream_event


@pytest.mark.asyncio
async def test_agent_streams_text_runs_tool_then_finishes():
    """GIVEN a scripted turn that calls apply_workflow_template THEN the agent streams text,
    runs the tool against the store, streams the final answer, and emits done."""
    store = _temp_store()
    scripted_turns = [
        # Turn 1: assistant narrates and calls a tool.
        [
            {"type": EVENT_TEXT_DELTA, "text": "Applying the approval template"},
            {"type": EVENT_TOOL_USE, "name": "apply_workflow_template"},
            {
                "type": EVENT_FINAL,
                "stop_reason": "tool_use",
                "content": [
                    {"type": "text", "text": "Applying the approval template"},
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "apply_workflow_template",
                        "input": {"template_id": "bpa_approval"},
                    },
                ],
            },
        ],
        # Turn 2: assistant reports the result and ends the turn.
        [
            {"type": EVENT_TEXT_DELTA, "text": "Done — the approval workflow is set up."},
            {
                "type": EVENT_FINAL,
                "stop_reason": "end_turn",
                "content": [{"type": "text", "text": "Done — the approval workflow is set up."}],
            },
        ],
    ]
    agent = ConfiguratorAgent(_FakeStreamingClient(scripted_turns), guide_text="Test manual.")

    conversation: list[dict[str, Any]] = []
    frames = [frame async for frame in agent.respond(conversation, "set up an approval workflow", store)]

    joined = "".join(frames)
    assert '"type": "token"' in joined
    assert "Applying the approval template" in joined
    assert "Done — the approval workflow is set up." in joined
    assert '"type": "tool"' in joined and "apply_workflow_template" in joined
    assert frames[-1].strip().endswith('{"type": "done"}')

    # The tool actually ran against the store.
    assert store.get_active_config().workflow_blueprint.is_not_ready_path_enabled is False
    # History was mutated: user, assistant(tool_use), user(tool_result), assistant(final).
    assert [message["role"] for message in conversation] == ["user", "assistant", "user", "assistant"]
    assert conversation[2]["content"][0]["type"] == "tool_result"


@pytest.mark.asyncio
async def test_agent_emits_error_frame_when_stream_fails():
    """GIVEN a streaming client that raises THEN the agent emits an error frame, not a crash."""

    class _ExplodingClient:
        async def stream_message(self, *, system_prompt, tools, messages):
            raise RuntimeError("boom")
            yield  # pragma: no cover - makes this an async generator

    agent = ConfiguratorAgent(_ExplodingClient(), guide_text="Test manual.")
    frames = [frame async for frame in agent.respond([], "hi", _temp_store())]
    assert any('"type": "error"' in frame and "boom" in frame for frame in frames)
