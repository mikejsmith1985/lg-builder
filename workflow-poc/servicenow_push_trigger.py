"""In-process intake trigger for the ServiceNow push webhook (Phase 1b).

Builds — once, lazily — a live LangGraph intake orchestrator and runs intake for a pushed ticket to
its first ``interrupt()``, persisting state via the **same** durable checkpointer, checkpoint
directory, admin store, and active-run registry the continuous runner uses. Sharing that state is
deliberate: during the coexistence period (push live, polling runner still running) the runner must
be able to resume the webhook-started run, and idempotency must be shared so a ticket is never
processed twice.

It reuses the runner's building blocks (live agent services, durable checkpointer, HITL coordinator,
active-run registry); only the small assembly lives here, so the proven runner startup is untouched.
The orchestrator and its checkpointer are held for the API process lifetime via a module-level
``AsyncExitStack`` entered on first use.
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import AsyncExitStack
from typing import Any, Optional

logger = logging.getLogger(__name__)

_build_lock = asyncio.Lock()
_orchestrator: Any = None
_resource_stack: Optional[AsyncExitStack] = None
_active_run_registry: Any = None
# The shared admin store, kept so the intake→build handoff can create a BuildState (mirrors the
# poll runner) when a pushed ticket completes intake on the ready path.
_store: Any = None
# The shared Jira↔ServiceNow link registry. Recorded at Jira-create time so the close-the-loop
# trigger (running in the runner) can close the originating incident once its Jira reaches Done.
# Without this, push-mode tickets created a Jira issue but never linked it, so the loop never closed.
_jira_snow_link_registry: Any = None


async def _ensure_orchestrator() -> tuple[Any, Any]:
    """Build (once) and return the shared intake orchestrator + active-run registry."""
    global _orchestrator, _resource_stack, _active_run_registry, _store, _jira_snow_link_registry
    if _orchestrator is not None:
        return _orchestrator, _active_run_registry

    async with _build_lock:
        if _orchestrator is not None:
            return _orchestrator, _active_run_registry

        from admin_console_store import AdminConsoleStore
        from agent_service import AgentType
        from checkpointer_factory import build_checkpointer
        from hitl_coordinator import HITLCoordinator
        from langgraph_orchestrator import LangGraphWorkflowOrchestrator
        from runtime_ai_settings import apply_runtime_ai_environment_settings
        from servicenow_integration import ServiceNowOutboundIntegration
        from continuous_live_runner import (
            LANGGRAPH_CHECKPOINT_DATABASE_FILE_NAME,
            WORKFLOW_STATE_DATABASE_FILE_NAME,
            SQLiteActiveWorkflowRunRegistry,
            _apply_runtime_live_integration_environment_settings,
            _build_hitl_notification_adapter,
            _create_live_service,
            resolve_checkpoint_directory,
        )

        store = AdminConsoleStore()
        _store = store
        active_config = store.get_active_config()

        # Apply the console-selected AI key/model (so DoR + gap run the LLM, not templates) and the
        # live Jira/ServiceNow integration env — exactly as the runner does at startup.
        apply_runtime_ai_environment_settings(active_config)
        try:
            _apply_runtime_live_integration_environment_settings(active_config)
        except Exception as integration_env_error:  # best-effort; intake-to-interrupt still works
            logger.warning("push trigger: could not apply live integration env: %s", integration_env_error)

        configured_checkpoint_directory = (
            active_config.runner.checkpoint_directory
            if active_config is not None and active_config.runner is not None
            else None
        )
        checkpoint_directory = resolve_checkpoint_directory(configured_checkpoint_directory)
        os.makedirs(checkpoint_directory, exist_ok=True)

        _resource_stack = AsyncExitStack()
        workflow_checkpointer = await _resource_stack.enter_async_context(
            build_checkpointer(
                database_path=os.path.join(checkpoint_directory, LANGGRAPH_CHECKPOINT_DATABASE_FILE_NAME)
            )
        )

        validation_config = active_config.validation if active_config is not None else None
        dor_prompt = getattr(validation_config, "dor_llm_prompt", None)
        gap_prompt = getattr(validation_config, "gap_question_prompt", None)

        _orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=_create_live_service(AgentType.INTAKE, "Intake Agent"),
            validator_service=_create_live_service(AgentType.VALIDATOR, "Validator Agent", dor_llm_prompt=dor_prompt),
            gap_service=_create_live_service(AgentType.GAP, "Gap Agent", gap_question_prompt=gap_prompt),
            jira_service=_create_live_service(AgentType.JIRA, "Jira Agent"),
            workflow_checkpointer=workflow_checkpointer,
            hitl_coordinator=HITLCoordinator(
                checkpoint_directory=checkpoint_directory,
                notification_adapter=_build_hitl_notification_adapter(checkpoint_directory),
                admin_console_store=store,
            ),
            servicenow_outbound=ServiceNowOutboundIntegration(),
            admin_console_store=store,
        )
        _active_run_registry = SQLiteActiveWorkflowRunRegistry(
            database_path=os.path.join(checkpoint_directory, WORKFLOW_STATE_DATABASE_FILE_NAME)
        )
        from close_loop_trigger import SQLiteJiraSnowLinkRegistry

        # Same shared SQLite DB the runner's close-the-loop trigger reads, so a link recorded here
        # (push path) is visible to the trigger and the incident is closed when its Jira reaches Done.
        _jira_snow_link_registry = SQLiteJiraSnowLinkRegistry(
            database_path=os.path.join(checkpoint_directory, WORKFLOW_STATE_DATABASE_FILE_NAME)
        )
        logger.info(
            "push trigger: intake orchestrator ready (checkpoint_dir=%s) — driven by ServiceNow webhook.",
            checkpoint_directory,
        )

    return _orchestrator, _active_run_registry


def ticket_has_active_run(ticket_id: str) -> bool:
    """Idempotency predicate: True when an active (interrupted) run already exists for this ticket.

    Reads the shared active-run registry the runner also uses, so a webhook retry — or an overlap
    with the runner during coexistence — never starts a duplicate intake. Returns False when the
    orchestrator hasn't been built yet (no runs could exist) or on any read error (fail open to a
    fresh attempt rather than silently dropping a real incident)."""
    if _active_run_registry is None:
        return False
    try:
        return any(
            record.ticket_identifier == ticket_id
            for record in _active_run_registry.list_active_runs()
        )
    except Exception as registry_error:
        logger.warning("push trigger: active-run lookup failed for %s: %s", ticket_id, registry_error)
        return False


async def start_intake_for_ticket(ticket_id: str) -> dict[str, Any]:
    """Run intake for a pushed ticket to its first interrupt and record it for resume.

    Returns a JSON-able summary the webhook route relays back to ServiceNow. When intake pauses at a
    HITL checkpoint, the run is recorded in the shared active-run registry so the (coexisting) runner
    resumes it; once the reply webhooks land (Phase 3) the resume becomes push-driven too.
    """
    orchestrator, active_run_registry = await _ensure_orchestrator()

    execution = await orchestrator.run_workflow(
        ticket_identifier=ticket_id,
        intake_fetch_raw_data=True,
    )

    run_id = getattr(execution, "run_id", None)
    is_interrupted = bool(getattr(execution, "is_interrupted", False))
    route_name = getattr(execution, "route_name", None)
    checkpoint_id = getattr(execution, "checkpoint_id", None)

    if is_interrupted and run_id and checkpoint_id and active_run_registry is not None:
        try:
            active_run_registry.upsert_active_run(
                ticket_identifier=ticket_id,
                run_id=run_id,
                checkpoint_id=checkpoint_id,
                route_name=route_name or "",
            )
        except Exception as registry_error:
            logger.warning("push trigger: could not record active run for %s: %s", ticket_id, registry_error)

    # Intake → Build handoff. When intake completes on the ready path (no HITL) and created a Jira
    # issue, create the BuildState so the build runner advances it — mirroring what the poll runner
    # does via _maybe_trigger_build_run. Without this, push-mode ready-path tickets created a Jira
    # issue but never entered the build phase (the pipeline showed "building" with no build run).
    ticket_state = getattr(execution, "ticket_state", None)
    jira_issue_id = getattr(ticket_state, "jira_issue_id", None) if ticket_state is not None else None
    jira_issue_url = getattr(ticket_state, "jira_issue_url", None) if ticket_state is not None else None
    if not is_interrupted and jira_issue_id and _store is not None:
        # Record the Jira↔ServiceNow link so the close-the-loop trigger can close THIS incident when
        # its Jira reaches Done. The poll runner records this at Jira-create time; the push path must
        # do the same or the loop never closes (e.g. a production-defect ticket would deploy a fix but
        # the originating incident would stay open forever).
        if _jira_snow_link_registry is not None:
            try:
                active_config = _store.get_active_config()
                _first_issue_type = (
                    active_config.servicenow.issue_types[0]
                    if active_config is not None and active_config.servicenow is not None
                    and active_config.servicenow.issue_types
                    else None
                )
                snow_table = _first_issue_type.table_name if _first_issue_type else "incident"
                _jira_snow_link_registry.record_link(
                    jira_issue_key=jira_issue_id,
                    snow_ticket_identifier=ticket_id,
                    snow_table=snow_table,
                )
                logger.info("push trigger: linked Jira %s ↔ ServiceNow %s for close-the-loop.", jira_issue_id, ticket_id)
            except Exception as link_error:  # never fail the webhook over the link record
                logger.warning("push trigger: could not record Jira↔SNow link for %s: %s", ticket_id, link_error)
        try:
            from types import SimpleNamespace

            from continuous_live_runner import _is_external_dev_mode, _maybe_trigger_build_run

            # External-dev mode: stop at Ready-for-Dev — the real developer (autonomous Claude loop)
            # picks the Jira issue up and builds it in real PRs. Otherwise (legacy) auto-build.
            if _is_external_dev_mode():
                logger.info("push trigger: external dev mode — Jira %s left Ready-for-Dev (no internal build).", jira_issue_id)
            else:
                _maybe_trigger_build_run(
                    _store,
                    SimpleNamespace(
                        jira_issue_id=jira_issue_id,
                        jira_issue_url=jira_issue_url,
                        ticket_identifier=ticket_id,
                    ),
                )
        except Exception as handoff_error:  # never fail the webhook over the handoff
            logger.warning("push trigger: intake→build handoff failed for %s: %s", ticket_id, handoff_error)

    logger.info(
        "push trigger: intake for %s -> run=%s interrupted=%s route=%s",
        ticket_id, run_id, is_interrupted, route_name,
    )
    return {
        "run_id": run_id,
        "interrupted": is_interrupted,
        "route": route_name,
        "checkpoint_id": checkpoint_id,
    }
