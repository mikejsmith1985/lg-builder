"""
Live executors for the workflow runner — wires the real agent services into the runner's
dependency-injection seam so a workflow runs against ServiceNow / Jira / the LLM, not just offline.

`playbook_runner.run_playbook` accepts an ``executors`` map (agent id -> callable). Offline, the
analytical workers run via their rule-based path; here we build executors backed by the **real**
services the live runner already uses (`_create_live_service`), so the *same* runner drives the live
flow. The request/response shapes mirror the orchestrator's nodes exactly, so there is no second,
diverging definition of how a service is called.

The services are async; the runner is sync (it runs from a script / runner context for a live drive,
not from inside the FastAPI event loop), so each executor bridges with ``asyncio.run``. A credentialed
session (ServiceNow/Jira URLs + token + an LLM key, all env-injected) makes ``build_live_executors_
from_environment`` return working executors; without those, constructing the services fails loudly.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

from agent_registry import AGENT_ID_GAP, AGENT_ID_INTAKE, AGENT_ID_JIRA, AGENT_ID_VALIDATOR
from workflow_runner import StepExecutor


def _run_async(coro: Any) -> Any:
    """Run an async service call from the runner's sync context (script / live runner)."""
    return asyncio.run(coro)


def build_live_executors(
    *, intake_service: Any, validator_service: Any, gap_service: Any, jira_service: Any
) -> dict[str, StepExecutor]:
    """Wrap real agent services as workflow step executors, threading state through the run context.

    Each executor builds the same request the orchestrator builds for that service and maps the
    response back into the run context (so a later step — e.g. Jira — sees an earlier step's output).
    Raises on a service failure so the run trace records the step as an error rather than a silent pass.
    """

    def run_intake(context: dict[str, Any]) -> dict[str, Any]:
        response = _run_async(
            intake_service.process_request(
                {
                    "ticket_id": context.get("ticket_id", ""),
                    "fetch_raw_data": context.get("fetch_raw_data", True),
                    "raw_ticket_payload": context.get("raw_ticket_payload"),
                }
            )
        )
        if not response.get("success"):
            raise RuntimeError(response.get("error_message", "Intake failed."))
        normalized = response["normalized_data"]
        return {
            "summary": f"Normalized ServiceNow ticket {context.get('ticket_id', '')}.",
            "output": {
                "normalized_data": normalized,
                "title": normalized.get("title", ""),
                "description": normalized.get("description", ""),
            },
        }

    def run_validator(context: dict[str, Any]) -> dict[str, Any]:
        response = _run_async(
            validator_service.process_request(
                {
                    "raw_title": context.get("title", ""),
                    "raw_description": context.get("description", ""),
                    "normalized_data": context.get("normalized_data"),
                }
            )
        )
        if not response.get("success"):
            raise RuntimeError(response.get("error_message", "Validation failed."))
        validation_result = response["validation_result"]
        ready = validation_result.get("is_ready")
        return {
            "summary": f"Definition of Ready: {'READY' if ready else 'NOT READY'}.",
            "output": {"validation_result": validation_result, "missing_criteria": validation_result.get("missing_criteria", [])},
        }

    def run_gap(context: dict[str, Any]) -> dict[str, Any]:
        response = _run_async(
            gap_service.process_request(
                {
                    "ticket_title": context.get("title", ""),
                    "ticket_description": context.get("description", ""),
                    "missing_criteria": context.get("missing_criteria", []),
                }
            )
        )
        if not response.get("success"):
            raise RuntimeError(response.get("error_message", "Gap analysis failed."))
        gap_analysis = response["gap_analysis"]
        return {"summary": "Generated clarification questions.", "output": {"gap_analysis": gap_analysis}}

    def run_jira(context: dict[str, Any]) -> dict[str, Any]:
        response = _run_async(
            jira_service.process_request(
                {
                    "normalized_data": context.get("normalized_data", {}),
                    "validation_result": context.get("validation_result", {}),
                    "po_responses": context.get("po_responses"),
                    "project_key": context.get("project_key") or os.getenv("JIRA_PROJECT_KEY"),
                    "create_issue": True,
                }
            )
        )
        if not response.get("success"):
            raise RuntimeError(response.get("error_message", "Jira creation failed."))
        return {
            "summary": f"Created Jira issue {response.get('jira_issue_id', '')}.",
            "output": {
                "jira_issue_id": response.get("jira_issue_id"),
                "jira_issue_url": response.get("jira_issue_url"),
            },
        }

    return {
        AGENT_ID_INTAKE: run_intake,
        AGENT_ID_VALIDATOR: run_validator,
        AGENT_ID_GAP: run_gap,
        AGENT_ID_JIRA: run_jira,
    }


_MASKED_CREDENTIAL_VALUES = {"***", "__KEY_STORED__"}


def ensure_connector_env_from_store(store: Any) -> None:
    """Fill any missing connector env vars from the saved admin-console config.

    In the deployed container the shared connector credentials come from team.env, which always wins
    (``setdefault`` never overwrites). This fallback makes the live run robust when the env is sparse
    (e.g. a local run) by sourcing the ServiceNow / Jira URLs + credentials the operator already saved
    in the console. Masked credential sentinels are skipped.
    """
    config = store.get_active_config()
    if config is None:
        return
    os.environ.setdefault("INTEGRATION_MODE", "rest")

    service_now = config.servicenow
    if service_now and service_now.instance_url:
        for env_name in ("SNOW_DEV_ADMIN_URL", "SERVICENOW_INSTANCE_URL", "SNOW_INSTANCE_URL"):
            os.environ.setdefault(env_name, service_now.instance_url)
        if service_now.username:
            os.environ.setdefault("SNOW_DEV_ADMIN_USERNAME", service_now.username)
        if service_now.password and service_now.password not in _MASKED_CREDENTIAL_VALUES:
            os.environ.setdefault("SNOW_DEV_ADMIN_PASSWORD", service_now.password)

    jira = config.jira
    if jira and jira.base_url:
        for env_name in ("JIRA_BASE_URL", "JIRA_URL"):
            os.environ.setdefault(env_name, jira.base_url)
        if jira.username:
            os.environ.setdefault("JIRA_USERNAME", jira.username)
        if jira.api_token and jira.api_token not in _MASKED_CREDENTIAL_VALUES:
            os.environ.setdefault("JIRA_API_TOKEN", jira.api_token)
        if jira.project_key:
            os.environ.setdefault("JIRA_PROJECT_KEY", jira.project_key)


def build_live_executors_from_environment() -> dict[str, StepExecutor]:
    """Construct the real services from env-injected credentials and wrap them as executors.

    Reuses the live runner's service factory so there is one definition of how a real service is
    built. Requires the connector credentials (ServiceNow/Jira URLs + auth) in the environment.
    """
    from agent_service import AgentType
    from continuous_live_runner import _create_live_service

    return build_live_executors(
        intake_service=_create_live_service(AgentType.INTAKE, "Intake Agent"),
        validator_service=_create_live_service(AgentType.VALIDATOR, "Validator Agent"),
        gap_service=_create_live_service(AgentType.GAP, "Gap Agent"),
        jira_service=_create_live_service(AgentType.JIRA, "Jira Agent"),
    )
