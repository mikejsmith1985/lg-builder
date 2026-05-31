"""
Continuous runner for the AI-Augmented Production Verification & Monitoring Workflow.

Polls the admin console store for:
  1. Newly created production runs (workflow_status=VERIFYING_PRODUCTION,
     empty audit_log) that have not yet been started by the orchestrator.
  2. Interrupted production runs with a pending HITL resume written by the
     API layer (resume_pending_context IS NOT NULL in the store).

When a resume is pending the runner calls orchestrator.resume_workflow() and
clears the pending flags.  When a new run is found the runner calls
orchestrator.run_workflow(), passing the API-created run_id as `existing_run_id`
so the store record and orchestrator state share a single primary key.

"New vs already started" discriminator: the API layer creates ProductionState
with an empty audit_log list.  The orchestrator's production_verification node
always appends a WAITING_PRODUCTION_VERIFY audit entry before interrupting, so
a non-empty audit_log means the orchestrator has already started the run.

Pattern mirrors continuous_live_runner.py: `run_single_production_poll` is
testable in isolation; `run_production_workflow_runner` wraps it in a loop.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Optional

from admin_console_models import ProductionWorkflowConfig
from admin_console_store import AdminConsoleStore
from build_agent_services import create_build_agent_service
from monitoring_providers import create_monitoring_provider_from_config
from production_workflow_orchestrator import ProductionWorkflowOrchestrator
from langgraph_orchestrator import FileStateCheckpointer

logger = logging.getLogger(__name__)

DEFAULT_POLL_INTERVAL_SECONDS = 15.0
DEFAULT_CHECKPOINT_DIR = ".production_workflow_state"
CHECKPOINT_DIR_ENV_NAME = "PRODUCTION_WORKFLOW_CHECKPOINT_DIR"


# ── Helpers ───────────────────────────────────────────────────────────────────


def _now_str() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S")


def _resolve_checkpoint_directory(configured: Optional[str] = None) -> str:
    if configured:
        return configured
    return os.getenv(CHECKPOINT_DIR_ENV_NAME, DEFAULT_CHECKPOINT_DIR)


# ── Orchestrator factory ──────────────────────────────────────────────────────


def build_production_orchestrator_from_store(
    store: AdminConsoleStore,
    checkpoint_dir: str,
) -> ProductionWorkflowOrchestrator:
    """Create a ProductionWorkflowOrchestrator backed by store-loaded configuration."""
    production_config = store.get_production_workflow_config()
    build_config = store.get_build_workflow_config()

    state_checkpointer = FileStateCheckpointer(checkpoint_directory=checkpoint_dir)

    monitoring_provider = create_monitoring_provider_from_config(production_config)

    production_verify_service = create_build_agent_service(
        agent_role="production_verify",
        build_config=build_config,
        production_config=production_config,
    )
    monitoring_scan_service = create_build_agent_service(
        agent_role="monitoring_scan",
        build_config=build_config,
        production_config=production_config,
        monitoring_provider=monitoring_provider,
    )

    return ProductionWorkflowOrchestrator(
        production_verify_service=production_verify_service,
        monitoring_scan_service=monitoring_scan_service,
        state_checkpointer=state_checkpointer,
        admin_console_store=store,
        production_config=production_config,
    )


# ── Single poll iteration ─────────────────────────────────────────────────────


async def run_single_production_poll(
    store: AdminConsoleStore,
    orchestrator: ProductionWorkflowOrchestrator,
) -> dict[str, int]:
    """Process one poll cycle: start new runs and drive pending resumes.

    Iterates all production runs in the store.  For each run the runner first
    checks for a pending HITL resume.  If found it resumes the workflow and
    clears the pending flags.  If no resume is pending and audit_log is empty
    (the API created the record but the orchestrator has not yet started it)
    the runner starts the workflow with the API's production_run_id as the
    existing_run_id so both layers share a single store record.

    Returns a summary dict with keys 'started', 'resumed', 'errors'.
    """
    started = 0
    resumed = 0
    errors = 0

    all_production_runs = store.list_production_runs()

    for production_state in all_production_runs:
        run_id = production_state.production_run_id

        # ── Pending HITL resume (highest priority) ────────────────────────────
        pending = store.get_production_resume_pending(run_id)
        if pending is not None:
            resume_context, resume_response = pending
            try:
                result = await orchestrator.resume_workflow(
                    run_id=run_id,
                    responder_input=resume_response,
                    resume_context=resume_context,
                )
                store.clear_production_resume_pending(run_id)
                if result.is_interrupted:
                    logger.info(
                        "[%s] production run=%s resumed → re-interrupted checkpoint=%s",
                        _now_str(),
                        run_id,
                        result.checkpoint_id,
                    )
                else:
                    logger.info(
                        "[%s] production run=%s resumed → completed status=%s",
                        _now_str(),
                        run_id,
                        result.production_state.workflow_status,
                    )
                resumed += 1
            except Exception as resume_error:
                logger.error(
                    "[%s] production run=%s resume failed: %s",
                    _now_str(),
                    run_id,
                    resume_error,
                )
                errors += 1
            continue

        # ── New run: empty audit_log means orchestrator not yet started ────────
        if len(production_state.audit_log) == 0:
            try:
                result = await orchestrator.run_workflow(
                    build_run_id=production_state.build_run_id,
                    jira_issue_id=production_state.jira_issue_id,
                    jira_issue_url=production_state.jira_issue_url,
                    deployed_version=production_state.deployed_version,
                    deployed_environment=production_state.deployed_environment,
                    existing_run_id=run_id,
                )
                if result.is_interrupted:
                    logger.info(
                        "[%s] production run=%s started → HITL pause checkpoint=%s",
                        _now_str(),
                        run_id,
                        result.checkpoint_id,
                    )
                else:
                    logger.info(
                        "[%s] production run=%s started → completed status=%s",
                        _now_str(),
                        run_id,
                        result.production_state.workflow_status,
                    )
                started += 1
            except Exception as start_error:
                logger.error(
                    "[%s] production run=%s start failed: %s",
                    _now_str(),
                    run_id,
                    start_error,
                )
                errors += 1

    return {"started": started, "resumed": resumed, "errors": errors}


# ── Main loop ─────────────────────────────────────────────────────────────────


async def run_production_workflow_runner(
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    checkpoint_dir: Optional[str] = None,
    store: Optional[AdminConsoleStore] = None,
) -> None:
    """Run the production workflow poll loop until interrupted by the operator."""
    resolved_checkpoint_dir = _resolve_checkpoint_directory(checkpoint_dir)
    os.makedirs(resolved_checkpoint_dir, exist_ok=True)
    active_store = store or AdminConsoleStore()
    orchestrator = build_production_orchestrator_from_store(active_store, resolved_checkpoint_dir)

    print(
        f"Production workflow runner started "
        f"(poll_interval={poll_interval_seconds}s, "
        f"checkpoint_dir={resolved_checkpoint_dir}). "
        "Press Ctrl+C to stop."
    )
    try:
        while True:
            try:
                summary = await run_single_production_poll(active_store, orchestrator)
                if any(summary.values()):
                    print(
                        f"[{_now_str()}] production poll: "
                        f"started={summary['started']} "
                        f"resumed={summary['resumed']} "
                        f"errors={summary['errors']}"
                    )
            except Exception as poll_error:
                logger.error("Production poll iteration failed: %s", poll_error)
            await asyncio.sleep(poll_interval_seconds)
    except KeyboardInterrupt:
        print("Production workflow runner stopped gracefully.")


# ── CLI entry point ───────────────────────────────────────────────────────────


def _parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the continuous production workflow runner.")
    parser.add_argument(
        "--poll-interval-seconds",
        type=float,
        default=DEFAULT_POLL_INTERVAL_SECONDS,
        help="Seconds between store poll cycles.",
    )
    parser.add_argument(
        "--checkpoint-dir",
        type=str,
        default=None,
        help="Directory for workflow state checkpoint files.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    parsed_arguments = _parse_arguments()
    asyncio.run(
        run_production_workflow_runner(
            poll_interval_seconds=parsed_arguments.poll_interval_seconds,
            checkpoint_dir=parsed_arguments.checkpoint_dir,
        )
    )
