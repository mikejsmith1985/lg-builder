"""
Tool definitions and executor for the conversational workflow configurator.

These are the typed functions the configurator assistant can call to read and change the
workflow configuration on the operator's behalf. They are deliberately a small, safe
surface that reuses the same store methods and blueprint validator the admin console UI
uses — so anything the assistant does is exactly what the forms would do, validated the
same way, with the operator's connection credentials always preserved.

``execute_configurator_tool`` maps a tool call to a store operation and returns a plain
string result that is fed back to the model as the tool_result.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from admin_console_models import AdminConsoleConfig
from admin_console_store import AdminConsoleStore
from agent_registry import SUPPORTED_AGENT_KINDS, AgentIoContract, AgentRecord
from playbook_builder import build_linear_playbook

# ── Tool names ────────────────────────────────────────────────────────────────
TOOL_GET_CURRENT_CONFIG = "get_current_config"
TOOL_LIST_WORKFLOW_TEMPLATES = "list_workflow_templates"
TOOL_APPLY_WORKFLOW_TEMPLATE = "apply_workflow_template"
TOOL_LIST_AGENTS = "list_agents"
TOOL_CREATE_AGENT = "create_agent"
TOOL_LIST_PLAYBOOKS = "list_playbooks"
TOOL_DRAFT_PLAYBOOK = "draft_playbook"
TOOL_SAVE_PLAYBOOK = "save_playbook"

# The full tool list advertised to the model. Order is stable so the cached prompt prefix
# (tools + system) stays byte-identical across turns.
CONFIGURATOR_TOOLS: list[dict[str, Any]] = [
    {
        "name": TOOL_GET_CURRENT_CONFIG,
        "description": "Read the current active workflow configuration: pipeline steps, which sources are connected, and build/production settings. Call this before suggesting changes.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": TOOL_LIST_WORKFLOW_TEMPLATES,
        "description": "List the pre-built workflow templates available in the gallery (id, name, category, description).",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": TOOL_APPLY_WORKFLOW_TEMPLATE,
        "description": "Apply a pre-built template to the active configuration. Preserves the operator's existing ServiceNow/Jira/GitHub credentials. Confirm with the operator before calling.",
        "input_schema": {
            "type": "object",
            "properties": {
                "template_id": {"type": "string", "description": "The template_id from list_workflow_templates."}
            },
            "required": ["template_id"],
        },
    },
    {
        "name": TOOL_LIST_AGENTS,
        "description": "List the registered agents in the workforce (id, name, kind=watcher|worker, description). Call this before creating an agent to avoid duplicates and to see what already exists.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": TOOL_CREATE_AGENT,
        "description": "Create a new custom agent record in the registry from a plain-English description. The agent is added to the library (the Agent Builder shows it); wiring it into a flow happens separately. Confirm the details with the operator before calling.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Human-friendly agent name."},
                "kind": {"type": "string", "enum": ["watcher", "worker"],
                          "description": "watcher = always-on event source; worker = summoned on demand."},
                "description": {"type": "string",
                                "description": "The 'use me when…' text the supervisor will route on."},
                "system_prompt": {"type": "string", "description": "Prompt for an LLM-backed agent (optional)."},
                "connectors": {"type": "array", "items": {"type": "string"},
                                "description": "Connectors/tools the agent may use, e.g. jira, github, servicenow (optional)."},
            },
            "required": ["name", "kind", "description"],
        },
    },
    {
        "name": TOOL_LIST_PLAYBOOKS,
        "description": "List the registered playbooks (id, name, kind/source, trigger, and their worker steps). Read these as context: when building an agent, shape it to fit a playbook's expectations; when drafting a playbook, see what already exists.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": TOOL_DRAFT_PLAYBOOK,
        "description": "Draft (preview) a new playbook from an ordered list of worker agents, WITHOUT saving it. Use list_agents first to pick real worker ids. If a step references an agent that doesn't exist yet, this returns the missing ids so you can offer to create them (create_agent) and re-draft — authoring a playbook discovers the agents it needs. Always draft and get the operator's approval before saving.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Display name for the playbook."},
                "trigger": {"type": "string", "description": "The 'run me when…' text the supervisor routes on."},
                "description": {"type": "string", "description": "What the playbook does (optional)."},
                "worker_agent_ids": {"type": "array", "items": {"type": "string"},
                                      "description": "Ordered worker agent ids — the steps, in run order."},
            },
            "required": ["name", "trigger", "worker_agent_ids"],
        },
    },
    {
        "name": TOOL_SAVE_PLAYBOOK,
        "description": "Save an approved playbook to the library. ONLY call this after the operator has reviewed the draft and explicitly approved it (this is the human approval gate). Same arguments as draft_playbook.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Display name for the playbook."},
                "trigger": {"type": "string", "description": "The 'run me when…' text the supervisor routes on."},
                "description": {"type": "string", "description": "What the playbook does (optional)."},
                "worker_agent_ids": {"type": "array", "items": {"type": "string"},
                                      "description": "Ordered worker agent ids — the steps, in run order."},
            },
            "required": ["name", "trigger", "worker_agent_ids"],
        },
    },
]


# Tools that author new artifacts (agents/playbooks) — gated behind Dev Mode. When Dev Mode is
# off these are NOT advertised to the model AND are refused by the executor, so the assistant
# behaves as if the capability doesn't exist (and it's never named in the user guide).
_DEV_MODE_GATED_TOOLS = frozenset({TOOL_CREATE_AGENT, TOOL_DRAFT_PLAYBOOK, TOOL_SAVE_PLAYBOOK})
_DEV_MODE_GATED_RESULT = "That action isn't available in this environment."


def get_configurator_tools(dev_mode_enabled: bool) -> list[dict[str, Any]]:
    """Return the tool list advertised to the model, filtered by Dev Mode.

    With Dev Mode off the agent/playbook authoring tools are withheld entirely, so the model never
    learns it can create them — the cleanest gate (nothing to refuse because nothing is offered).
    """
    if dev_mode_enabled:
        return CONFIGURATOR_TOOLS
    return [tool for tool in CONFIGURATOR_TOOLS if tool["name"] not in _DEV_MODE_GATED_TOOLS]


def _build_playbook_from_tool_input(tool_input: dict[str, Any], store: AdminConsoleStore):
    """Shared draft assembly for the draft/save playbook tools — validates against the registry."""
    return build_linear_playbook(
        name=str(tool_input.get("name", "")).strip(),
        trigger=str(tool_input.get("trigger", "")).strip(),
        description=str(tool_input.get("description", "")),
        worker_agent_ids=[str(step) for step in (tool_input.get("worker_agent_ids") or [])],
        agents=store.list_agent_records(),
    )


def _summarize_config(config: AdminConsoleConfig, store: AdminConsoleStore) -> dict[str, Any]:
    """Produce a compact, secret-free summary of a configuration for the model to read."""
    build_config = store.get_build_workflow_config()
    production_config = store.get_production_workflow_config()
    return {
        "pipeline_steps": list(config.workflow_blueprint.pipeline_steps),
        "is_not_ready_path_enabled": config.workflow_blueprint.is_not_ready_path_enabled,
        "ready_path_steps": list(config.workflow_blueprint.ready_path_steps),
        "not_ready_path_steps": list(config.workflow_blueprint.not_ready_path_steps),
        "servicenow_connected": config.servicenow is not None,
        "jira_connected": config.jira is not None,
        "build_ai_planning_enabled": build_config.ai_planning_enabled,
        "production_monitoring_enabled": production_config.monitoring_enabled,
    }


def execute_configurator_tool(
    tool_name: str, tool_input: dict[str, Any], store: AdminConsoleStore, dev_mode_enabled: bool = False
) -> str:
    """Execute one configurator tool call and return its result as a string for the model.

    Never raises: validation and lookup failures are returned as readable strings so the
    assistant can recover (apologize, re-plan, ask the operator) rather than the stream dying.

    Backstop gate: even though the gated authoring tools are normally withheld from the model when
    Dev Mode is off, refuse them here too so a stale/confused tool call can't create artifacts.
    """
    if tool_name in _DEV_MODE_GATED_TOOLS and not dev_mode_enabled:
        return _DEV_MODE_GATED_RESULT
    try:
        if tool_name == TOOL_GET_CURRENT_CONFIG:
            active_config = store.get_active_config()
            if active_config is None:
                return "No active configuration yet. Suggest applying a template to get started."
            return json.dumps(_summarize_config(active_config, store))

        if tool_name == TOOL_LIST_WORKFLOW_TEMPLATES:
            templates = store.list_workflow_templates()
            return json.dumps(
                [
                    {
                        "template_id": template.template_id,
                        "name": template.name,
                        "category": template.category,
                        "description": template.description,
                    }
                    for template in templates
                ]
            )

        if tool_name == TOOL_APPLY_WORKFLOW_TEMPLATE:
            template_id = str(tool_input.get("template_id", "")).strip()
            try:
                merged_config = store.apply_workflow_template(template_id)
            except KeyError:
                available_ids = [template.template_id for template in store.list_workflow_templates()]
                return f"No template with id '{template_id}'. Available templates: {', '.join(available_ids)}."
            return json.dumps(
                {
                    "applied_template_id": template_id,
                    "result": _summarize_config(merged_config, store),
                }
            )

        if tool_name == TOOL_LIST_AGENTS:
            return json.dumps(
                [
                    {
                        "agent_id": record.agent_id,
                        "name": record.name,
                        "kind": record.kind,
                        "description": record.description,
                        "is_builtin": record.is_builtin,
                    }
                    for record in store.list_agent_records()
                ]
            )

        if tool_name == TOOL_CREATE_AGENT:
            kind = str(tool_input.get("kind", "")).strip().lower()
            if kind not in SUPPORTED_AGENT_KINDS:
                return f"Invalid kind '{kind}'. Use 'watcher' or 'worker'."
            try:
                new_agent = AgentRecord(
                    agent_id=f"agent_{uuid.uuid4().hex[:12]}",
                    name=str(tool_input.get("name", "")).strip(),
                    kind=kind,
                    description=str(tool_input.get("description", "")).strip(),
                    system_prompt=str(tool_input.get("system_prompt", "")),
                    connectors=[str(connector) for connector in (tool_input.get("connectors") or [])],
                    io_contract=AgentIoContract(),
                    is_builtin=False,
                )
            except ValueError as validation_error:
                return f"Could not create the agent: {validation_error}"
            store.upsert_agent_record(new_agent)
            return json.dumps(
                {"created_agent_id": new_agent.agent_id, "name": new_agent.name, "kind": new_agent.kind}
            )

        if tool_name == TOOL_LIST_PLAYBOOKS:
            return json.dumps(
                [
                    {
                        "playbook_id": playbook.playbook_id,
                        "name": playbook.name,
                        "source": playbook.source,
                        "trigger": playbook.trigger,
                        "steps": [node.agent_id for node in playbook.graph_spec.nodes if node.agent_id],
                    }
                    for playbook in store.list_playbooks()
                ]
            )

        if tool_name == TOOL_DRAFT_PLAYBOOK:
            # Gap detection: if a step names an agent that doesn't exist yet, surface it so the
            # assistant can offer to create it inline rather than just failing. Authoring a playbook
            # discovers the agents it needs — the cross-reference lives here, not in a stored link.
            requested_steps = [str(step) for step in (tool_input.get("worker_agent_ids") or [])]
            known_agent_ids = {record.agent_id for record in store.list_agent_records()}
            missing_agents = [agent_id for agent_id in requested_steps if agent_id not in known_agent_ids]
            if missing_agents:
                return json.dumps(
                    {
                        "draft": False,
                        "missing_agents": missing_agents,
                        "message": "These steps reference agents that don't exist yet. Offer to create "
                        "them with create_agent (shaped to fit this flow), then draft again.",
                    }
                )
            try:
                draft = _build_playbook_from_tool_input(tool_input, store)
            except ValueError as build_error:
                return f"Could not draft the playbook: {build_error}"
            steps = [n.agent_id for n in draft.graph_spec.nodes if n.agent_id]
            return json.dumps(
                {
                    "draft": True,
                    "saved": False,
                    "name": draft.name,
                    "trigger": draft.trigger,
                    "description": draft.description,
                    "steps": steps,
                    "note": "Draft only — show this to the operator and get explicit approval before save_playbook.",
                }
            )

        if tool_name == TOOL_SAVE_PLAYBOOK:
            try:
                playbook = _build_playbook_from_tool_input(tool_input, store)
            except ValueError as build_error:
                return f"Could not save the playbook, nothing was written: {build_error}"
            store.upsert_playbook(playbook)
            return json.dumps(
                {"saved": True, "playbook_id": playbook.playbook_id, "name": playbook.name}
            )

        return f"Unknown tool '{tool_name}'."
    except Exception as unexpected_error:  # noqa: BLE001 - surface any failure to the model as text
        return f"Tool '{tool_name}' failed: {unexpected_error}"
