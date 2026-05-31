"""
Continuous runner for the AI-Augmented Build Workflow.

Polls the admin console store for:
  1. Newly created build runs (workflow_status=ASSIGNED, assigned_developer=None)
     that have not yet been driven through BuildWorkflowOrchestrator.
  2. Interrupted build runs with a pending HITL resume written by the API layer
     (resume_pending_context IS NOT NULL in the store).

When a resume is pending the runner calls orchestrator.resume_workflow() and
clears the pending flags.  When a new run is found the runner calls
orchestrator.run_workflow(), passing the API-created run_id so the orchestrator
state and the API record share a single primary key in the store.

Pattern mirrors continuous_live_runner.py: a testable `run_single_build_poll`
function encapsulates one iteration so both tests and the live loop reuse the
same logic.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Optional

from admin_console_models import BuildWorkflowConfig
from admin_console_store import AdminConsoleStore
from build_agent_services import create_build_agent_service
from build_workflow_orchestrator import BuildWorkflowOrchestrator
from langgraph_orchestrator import FileStateCheckpointer

logger = logging.getLogger(__name__)

DEFAULT_POLL_INTERVAL_SECONDS = 15.0
DEFAULT_CHECKPOINT_DIR = ".build_workflow_state"
CHECKPOINT_DIR_ENV_NAME = "BUILD_WORKFLOW_CHECKPOINT_DIR"


# ── Helpers ───────────────────────────────────────────────────────────────────


def _now_str() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S")


def _resolve_checkpoint_directory(configured: Optional[str] = None) -> str:
    if configured:
        return configured
    return os.getenv(CHECKPOINT_DIR_ENV_NAME, DEFAULT_CHECKPOINT_DIR)


# ── Orchestrator factory ──────────────────────────────────────────────────────


def build_orchestrator_from_store(
    store: AdminConsoleStore,
    checkpoint_dir: str,
) -> BuildWorkflowOrchestrator:
    """Create a BuildWorkflowOrchestrator backed by store-loaded configuration."""
    build_config = store.get_build_workflow_config()

    state_checkpointer = FileStateCheckpointer(checkpoint_directory=checkpoint_dir)

    assignment_service = create_build_agent_service(
        agent_role="build_assignment",
        build_config=build_config,
    )
    planning_service = create_build_agent_service(
        agent_role="ai_planning",
        build_config=build_config,
    )

    return BuildWorkflowOrchestrator(
        assignment_service=assignment_service,
        planning_service=planning_service,
        state_checkpointer=state_checkpointer,
        admin_console_store=store,
        build_config=build_config,
    )


# ── Single poll iteration ─────────────────────────────────────────────────────


async def run_single_build_poll(
    store: AdminConsoleStore,
    orchestrator: BuildWorkflowOrchestrator,
) -> dict[str, int]:
    """Process one poll cycle: start new runs and drive pending resumes.

    Iterates all build runs in the store.  For each run the runner first checks
    for a pending HITL resume (written by the API's POST /resume endpoint).  If
    a resume is pending it takes priority: the runner calls resume_workflow, then
    clears the pending flags.  If no resume is pending and assigned_developer is
    None (the API created the record but the orchestrator has not yet started it)
    the runner starts the workflow.  In both cases the orchestrator re-uses the
    API-assigned run_id so a single store record tracks the full lifecycle.

    Returns a summary dict with keys 'started', 'resumed', 'errors'.
    """
    started = 0
    resumed = 0
    errors = 0

    all_build_runs = store.list_build_runs()

    for build_state in all_build_runs:
        run_id = build_state.build_run_id

        # ── Pending HITL resume (highest priority) ────────────────────────────
        pending = store.get_build_resume_pending(run_id)
        if pending is not None:
            resume_context, resume_response = pending
            try:
                result = await orchestrator.resume_workflow(
                    run_id=run_id,
                    responder_input=resume_response,
                    resume_context=resume_context,
                )
                store.clear_build_resume_pending(run_id)
                if result.is_interrupted:
                    logger.info(
                        "[%s] build run=%s resumed → re-interrupted checkpoint=%s",
                        _now_str(),
                        run_id,
                        result.checkpoint_id,
                    )
                else:
                    logger.info(
                        "[%s] build run=%s resumed → completed status=%s",
                        _now_str(),
                        run_id,
                        result.build_state.workflow_status,
                    )
                resumed += 1
            except Exception as resume_error:
                logger.error(
                    "[%s] build run=%s resume failed: %s",
                    _now_str(),
                    run_id,
                    resume_error,
                )
                errors += 1
            # Always move on — don't also try to start a run we just resumed.
            continue

        # ── New run: assigned_developer=None means orchestrator not yet started ─
        if build_state.assigned_developer is None:
            try:
                result = await orchestrator.run_workflow(
                    jira_issue_id=build_state.jira_issue_id,
                    jira_issue_url=build_state.jira_issue_url,
                    jira_content={},
                    intake_ticket_id=build_state.intake_ticket_id,
                    existing_run_id=run_id,
                )
                if result.is_interrupted:
                    logger.info(
                        "[%s] build run=%s started → HITL pause checkpoint=%s",
                        _now_str(),
                        run_id,
                        result.checkpoint_id,
                    )
                else:
                    logger.info(
                        "[%s] build run=%s started → completed status=%s",
                        _now_str(),
                        run_id,
                        result.build_state.workflow_status,
                    )
                started += 1
            except Exception as start_error:
                logger.error(
                    "[%s] build run=%s start failed: %s",
                    _now_str(),
                    run_id,
                    start_error,
                )
                errors += 1

    return {"started": started, "resumed": resumed, "errors": errors}


# ── Main loop ─────────────────────────────────────────────────────────────────


async def run_build_workflow_runner(
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    checkpoint_dir: Optional[str] = None,
    store: Optional[AdminConsoleStore] = None,
) -> None:
    """Run the build workflow poll loop until interrupted by the operator."""
    resolved_checkpoint_dir = _resolve_checkpoint_directory(checkpoint_dir)
    os.makedirs(resolved_checkpoint_dir, exist_ok=True)
    active_store = store or AdminConsoleStore()
    orchestrator = build_orchestrator_from_store(active_store, resolved_checkpoint_dir)

    print(
        f"Build workflow runner started "
        f"(poll_interval={poll_interval_seconds}s, "
        f"checkpoint_dir={resolved_checkpoint_dir}). "
        "Press Ctrl+C to stop."
    )
    try:
        while True:
            try:
                summary = await run_single_build_poll(active_store, orchestrator)
                if any(summary.values()):
                    print(
                        f"[{_now_str()}] build poll: "
                        f"started={summary['started']} "
                        f"resumed={summary['resumed']} "
                        f"errors={summary['errors']}"
                    )
            except Exception as poll_error:
                logger.error("Build poll iteration failed: %s", poll_error)
            await asyncio.sleep(poll_interval_seconds)
    except KeyboardInterrupt:
        print("Build workflow runner stopped gracefully.")


# ── CLI entry point ───────────────────────────────────────────────────────────


def _parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the continuous build workflow runner.")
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
        run_build_workflow_runner(
            poll_interval_seconds=parsed_arguments.poll_interval_seconds,
            checkpoint_dir=parsed_arguments.checkpoint_dir,
        )
    )
