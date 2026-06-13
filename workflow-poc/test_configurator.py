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
from configurator_agent import ConfiguratorAgent, build_system_prompt
from configurator_tools import (
    TOOL_APPLY_WORKFLOW_TEMPLATE,
    TOOL_GET_CURRENT_CONFIG,
    TOOL_LIST_WORKFLOW_TEMPLATES,
    execute_configurator_tool,
)
from streaming_llm_client import EVENT_FINAL, EVENT_TEXT_DELTA, EVENT_TOOL_USE


def _temp_store() -> AdminConsoleStore:
    """A store on a throwaway database; built-in templates are seeded on init."""
    temp_directory = tempfile.mkdtemp()
    return AdminConsoleStore(database_path=f"{temp_directory}/configurator.sqlite3")


# ── System prompt tests ─────────────────────────────────────────────────────────


def test_system_prompt_is_de_named_and_enables_authoring():
    """The assistant prompt drops the 'Flowbot' mascot name and the stale 'no bespoke pipeline' line."""
    prompt = build_system_prompt("GUIDE TEXT")
    assert "Flowbot" not in prompt
    assert "don't promise to compose a bespoke pipeline" not in prompt
    # It still anchors the operator-facing identity.
    assert "assistant built into the DBAI admin console" in prompt


def test_system_prompt_describes_workflow_spec_ingest():
    """The prompt guides building a whole workflow from a pasted/attached spec (Mermaid or prose).

    Only when Dev Mode is on — the authoring capabilities are gated behind it."""
    prompt = build_system_prompt("GUIDE TEXT", dev_mode_enabled=True)
    assert "Mermaid" in prompt
    # Reuse-first authoring and the linear-only caveat are both spelled out.
    assert "REUSE" in prompt
    assert "LINEAR" in prompt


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
    # The tool's RESULT is streamed too (so the authoring split-view can react to a draft).
    assert '"type": "tool_result"' in joined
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


# ── Agent-authoring tools ──────────────────────────────────────────────────────


def test_list_agents_tool_returns_builtin_workforce():
    """GIVEN a seeded store WHEN listing agents via the tool THEN the built-in workforce is returned."""
    from configurator_tools import TOOL_LIST_AGENTS

    store = _temp_store()
    result = json.loads(execute_configurator_tool(TOOL_LIST_AGENTS, {}, store))
    agent_ids = {entry["agent_id"] for entry in result}
    assert "worker_validator" in agent_ids and "watcher_servicenow_poller" in agent_ids


def test_create_agent_tool_adds_a_custom_agent():
    """GIVEN a description WHEN creating an agent via the tool THEN it is added to the registry."""
    from configurator_tools import TOOL_CREATE_AGENT

    store = _temp_store()
    result = json.loads(
        execute_configurator_tool(
            TOOL_CREATE_AGENT,
            {"name": "Release Notes Writer", "kind": "worker", "description": "Use me to draft release notes."},
            store,
            dev_mode_enabled=True,
        )
    )
    created_id = result["created_agent_id"]
    fetched = store.get_agent_record(created_id)
    assert fetched is not None and fetched.name == "Release Notes Writer" and fetched.is_builtin is False


def test_create_agent_tool_rejects_bad_kind():
    """GIVEN an invalid kind WHEN creating an agent via the tool THEN a recoverable message returns."""
    from configurator_tools import TOOL_CREATE_AGENT

    store = _temp_store()
    result = execute_configurator_tool(
        TOOL_CREATE_AGENT, {"name": "X", "kind": "boss", "description": "d"}, store, dev_mode_enabled=True
    )
    assert "Invalid kind" in result


# ── Workflow-authoring tools (draft → approve → save) ──────────────────────────


def test_draft_playbook_tool_previews_without_saving():
    """GIVEN worker steps WHEN drafting via the tool THEN steps are returned and nothing is saved."""
    from configurator_tools import TOOL_DRAFT_WORKFLOW

    store = _temp_store()
    before = len(store.list_workflows())
    result = json.loads(
        execute_configurator_tool(
            TOOL_DRAFT_WORKFLOW,
            {"name": "Triage", "trigger": "Run me for triage.", "worker_agent_ids": ["worker_intake", "worker_validator"]},
            store,
            dev_mode_enabled=True,
        )
    )
    assert result["draft"] is True and result["saved"] is False
    assert result["steps"] == ["worker_intake", "worker_validator"]
    assert len(store.list_workflows()) == before  # HITL gate: draft does not persist


def test_save_playbook_tool_persists_after_approval():
    """GIVEN an approved spec WHEN saving via the tool THEN the workflow joins the library."""
    from configurator_tools import TOOL_SAVE_WORKFLOW

    store = _temp_store()
    result = json.loads(
        execute_configurator_tool(
            TOOL_SAVE_WORKFLOW,
            {"name": "Triage", "trigger": "Run me for triage.", "worker_agent_ids": ["worker_intake"]},
            store,
            dev_mode_enabled=True,
        )
    )
    assert result["saved"] is True
    assert store.get_workflow(result["playbook_id"]) is not None


def test_draft_playbook_tool_rejects_a_watcher_step():
    """GIVEN a watcher step WHEN drafting THEN a recoverable error message is returned."""
    from configurator_tools import TOOL_DRAFT_WORKFLOW

    store = _temp_store()
    result = execute_configurator_tool(
        TOOL_DRAFT_WORKFLOW,
        {"name": "Bad", "trigger": "run", "worker_agent_ids": ["watcher_servicenow_poller"]},
        store,
        dev_mode_enabled=True,
    )
    assert "Could not draft" in result


# ── Agents <-> Playbooks cross-referencing (authoring-time, advisory) ──────────


def test_list_playbooks_tool_returns_the_library_as_context():
    """GIVEN a seeded store WHEN listing workflows via the tool THEN Workflow #1 + its steps return."""
    from configurator_tools import TOOL_LIST_WORKFLOWS

    store = _temp_store()
    result = json.loads(execute_configurator_tool(TOOL_LIST_WORKFLOWS, {}, store))
    by_id = {entry["playbook_id"]: entry for entry in result}
    assert "playbook_1_sdlc" in by_id
    assert "worker_intake" in by_id["playbook_1_sdlc"]["steps"]  # Flowbot can see a workflow's agents


def test_draft_playbook_gap_detection_surfaces_missing_agents():
    """GIVEN a step that references a non-existent agent THEN the gap is surfaced (not a flat reject).

    This is the cross-reference: authoring a workflow discovers the agents it needs, so the assistant
    can offer to create them inline instead of just failing.
    """
    from configurator_tools import TOOL_DRAFT_WORKFLOW

    store = _temp_store()
    result = json.loads(
        execute_configurator_tool(
            TOOL_DRAFT_WORKFLOW,
            {"name": "DoD flow", "trigger": "run me", "worker_agent_ids": ["worker_validator", "worker_dod_gate"]},
            store,
            dev_mode_enabled=True,
        )
    )
    assert result["draft"] is False
    assert result["missing_agents"] == ["worker_dod_gate"]
    # Nothing was saved.
    assert all(p.playbook_id != "DoD flow" for p in store.list_workflows())


# ── Dev Mode gating (authoring is hidden unless Dev Mode is on) ─────────────────


def test_authoring_tools_withheld_from_model_when_dev_mode_off():
    """GIVEN Dev Mode off WHEN building the advertised tool list THEN the authoring tools are absent
    (so the model never learns it can create agents/workflows), and present when Dev Mode is on."""
    from configurator_tools import (
        get_configurator_tools,
        TOOL_CREATE_AGENT,
        TOOL_DRAFT_WORKFLOW,
        TOOL_SAVE_WORKFLOW,
        TOOL_LIST_AGENTS,
    )

    off_names = {tool["name"] for tool in get_configurator_tools(False)}
    on_names = {tool["name"] for tool in get_configurator_tools(True)}

    for gated in (TOOL_CREATE_AGENT, TOOL_DRAFT_WORKFLOW, TOOL_SAVE_WORKFLOW):
        assert gated not in off_names
        assert gated in on_names
    # Read-only tools remain available regardless.
    assert TOOL_LIST_AGENTS in off_names


def test_execute_authoring_tool_refused_when_dev_mode_off():
    """GIVEN Dev Mode off WHEN an authoring tool is executed anyway THEN it is refused with a generic
    message (no mention of Dev Mode) and nothing is created — the executor is a backstop gate."""
    from configurator_tools import TOOL_CREATE_AGENT

    store = _temp_store()
    before = len(store.list_agent_records())
    # dev_mode_enabled defaults to False.
    result = execute_configurator_tool(
        TOOL_CREATE_AGENT, {"name": "Sneaky", "kind": "worker", "description": "d"}, store
    )
    assert "isn't available" in result
    assert "dev mode" not in result.lower()  # never advertises the hidden feature
    assert len(store.list_agent_records()) == before  # nothing created


def test_system_prompt_omits_authoring_when_dev_mode_off():
    """GIVEN Dev Mode off WHEN building the prompt THEN the authoring guidance is absent so the model
    won't offer to create agents/workflows; present when on."""
    off_prompt = build_system_prompt("GUIDE TEXT")  # default: off
    on_prompt = build_system_prompt("GUIDE TEXT", dev_mode_enabled=True)
    assert "create_agent" not in off_prompt
    assert "draft_workflow" not in off_prompt
    assert "create_agent" in on_prompt
    assert "draft_workflow" in on_prompt
