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
from dataclasses import replace
from typing import Any

from admin_console_models import AdminConsoleConfig, WorkflowBlueprintConfig
from admin_console_store import AdminConsoleStore

# ── Tool names ────────────────────────────────────────────────────────────────
TOOL_GET_CURRENT_CONFIG = "get_current_config"
TOOL_LIST_WORKFLOW_TEMPLATES = "list_workflow_templates"
TOOL_APPLY_WORKFLOW_TEMPLATE = "apply_workflow_template"
TOOL_SET_WORKFLOW_BLUEPRINT = "set_workflow_blueprint"
TOOL_VALIDATE_WORKFLOW_BLUEPRINT = "validate_workflow_blueprint"

# JSON schema fragment shared by the two blueprint-shaped tools.
_BLUEPRINT_INPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "pipeline_steps": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Ordered workflow steps. Must start with 'intake' then 'validation'. "
                "Allowed: intake, validation, gap_analysis, hitl_pause, jira_create, servicenow_writeback."
            ),
        },
        "is_not_ready_path_enabled": {
            "type": "boolean",
            "description": "Whether the not-ready clarification path (gap analysis + HITL) is active.",
        },
        "ready_path_steps": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Steps run when the ticket passes validation. Must include jira_create before servicenow_writeback.",
        },
        "not_ready_path_steps": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Steps run when the ticket needs clarification. Must end with hitl_pause when enabled; empty when disabled.",
        },
    },
    "required": ["pipeline_steps", "is_not_ready_path_enabled", "ready_path_steps", "not_ready_path_steps"],
}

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
        "name": TOOL_SET_WORKFLOW_BLUEPRINT,
        "description": "Set a custom workflow blueprint (pipeline steps and ready/not-ready paths) on the active configuration. The blueprint is validated before saving. Confirm with the operator before calling.",
        "input_schema": _BLUEPRINT_INPUT_SCHEMA,
    },
    {
        "name": TOOL_VALIDATE_WORKFLOW_BLUEPRINT,
        "description": "Check whether a proposed blueprint is valid without saving it. Use this to verify a custom design before asking the operator to confirm.",
        "input_schema": _BLUEPRINT_INPUT_SCHEMA,
    },
]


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


def _validate_blueprint_input(tool_input: dict[str, Any]) -> WorkflowBlueprintConfig:
    """Validate a blueprint tool input and return the domain object, or raise ValueError.

    Reuses the admin console's strict blueprint validator so the assistant cannot create a
    configuration the Workflow Builder would reject. Imported lazily to avoid an import cycle
    with admin_console_api (which also hosts the chat endpoint).
    """
    from admin_console_api import _validate_workflow_blueprint_payload
    from admin_console_api_models import WorkflowBlueprintConfigRequest

    blueprint_request = WorkflowBlueprintConfigRequest(
        pipeline_steps=list(tool_input.get("pipeline_steps", [])),
        is_not_ready_path_enabled=bool(tool_input.get("is_not_ready_path_enabled", True)),
        ready_path_steps=list(tool_input.get("ready_path_steps", [])),
        not_ready_path_steps=list(tool_input.get("not_ready_path_steps", [])),
    )
    _validate_workflow_blueprint_payload(blueprint_request)  # raises ValueError on invalid input
    return WorkflowBlueprintConfig(
        pipeline_steps=blueprint_request.pipeline_steps,
        is_not_ready_path_enabled=blueprint_request.is_not_ready_path_enabled,
        ready_path_steps=blueprint_request.ready_path_steps,
        not_ready_path_steps=blueprint_request.not_ready_path_steps,
    )


def execute_configurator_tool(
    tool_name: str, tool_input: dict[str, Any], store: AdminConsoleStore
) -> str:
    """Execute one configurator tool call and return its result as a string for the model.

    Never raises: validation and lookup failures are returned as readable strings so the
    assistant can recover (apologize, re-plan, ask the operator) rather than the stream dying.
    """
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

        if tool_name == TOOL_VALIDATE_WORKFLOW_BLUEPRINT:
            try:
                _validate_blueprint_input(tool_input)
            except ValueError as validation_error:
                return f"Invalid blueprint: {validation_error}"
            return "Valid blueprint."

        if tool_name == TOOL_SET_WORKFLOW_BLUEPRINT:
            try:
                new_blueprint = _validate_blueprint_input(tool_input)
            except ValueError as validation_error:
                return f"Invalid blueprint, nothing was saved: {validation_error}"
            active_config = store.get_active_config() or AdminConsoleConfig(
                config_id="default", config_name="default"
            )
            store.upsert_full_config(replace(active_config, workflow_blueprint=new_blueprint))
            return json.dumps(
                {
                    "saved": True,
                    "result": _summarize_config(store.get_active_config(), store),
                }
            )

        return f"Unknown tool '{tool_name}'."
    except Exception as unexpected_error:  # noqa: BLE001 - surface any failure to the model as text
        return f"Tool '{tool_name}' failed: {unexpected_error}"
