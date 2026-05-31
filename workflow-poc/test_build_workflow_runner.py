"""
Integration tests for build_workflow_runner — run_single_build_poll.

Uses the REAL BuildWorkflowOrchestrator (and therefore real LangGraph graph
execution) with mock agent services at the process_request boundary — the same
pattern as test_build_workflow_orchestrator.py.  The store and checkpointer are
also real so that what the runner reads back from the store after a poll cycle
reflects what the orchestrator actually wrote.

This validates the full integration path:
  API creates record → runner polls → real LangGraph runs → store updated →
  next poll skips the run → API sets resume_pending → runner polls →
  real LangGraph resumes → store updated → pending cleared.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from admin_console_store import AdminConsoleStore
from build_workflow_orchestrator import BuildWorkflowOrchestrator
from build_workflow_runner import run_single_build_poll
from langgraph_orchestrator import FileStateCheckpointer
from schemas import BuildState, WorkflowStatus


# ── Shared service responses ──────────────────────────────────────────────────

_ASSIGNMENT_SUCCESS = {
    "success": True,
    "assigned_developer": "alice@example.com",
    "assignment_mode": "fixed",
}

_PLANNING_SUCCESS = {
    "success": True,
    "implementation_plan": {
        "summary": "Test plan",
        "approach": "TDD",
        "task_breakdown": ["Step 1"],
        "technical_notes": ["Note 1"],
        "suggested_test_cases": ["Test 1"],
    },
}


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture()
def integration_env():
    """Return a real store, real checkpointer, and a real BuildWorkflowOrchestrator.

    Agent services are mocked at the process_request level so no LLM or external
    service is required, but the LangGraph StateGraph compiles and runs for real.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "runner_integration.db")
        checkpoint_dir = str(Path(tmpdir) / "checkpoints")

        store = AdminConsoleStore(database_path=db_path)
        checkpointer = FileStateCheckpointer(checkpoint_directory=checkpoint_dir)

        mock_assignment_service = AsyncMock()
        mock_assignment_service.process_request = AsyncMock(return_value=_ASSIGNMENT_SUCCESS)

        mock_planning_service = AsyncMock()
        mock_planning_service.process_request = AsyncMock(return_value=_PLANNING_SUCCESS)

        orchestrator = BuildWorkflowOrchestrator(
            assignment_service=mock_assignment_service,
            planning_service=mock_planning_service,
            state_checkpointer=checkpointer,
            admin_console_store=store,
            # hitl_coordinator=None → falls back to generated checkpoint ID (safe for tests)
        )

        yield {
            "store": store,
            "checkpointer": checkpointer,
            "orchestrator": orchestrator,
            "mock_assignment_service": mock_assignment_service,
            "mock_planning_service": mock_planning_service,
        }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _api_build_state(run_id: str = "build_run_api_001") -> BuildState:
    """Return a BuildState as the API layer would create it — assigned_developer=None."""
    return BuildState(
        build_run_id=run_id,
        intake_ticket_id="SNow-001",
        jira_issue_id="PROJ-1",
        jira_issue_url="https://jira.example.com/PROJ-1",
        workflow_status=WorkflowStatus.ASSIGNED,
        assigned_developer=None,
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
    )


# ── Tests: new run start ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_new_build_run_drives_real_langgraph_to_hitl_pause(integration_env):
    """GIVEN an API-created BuildState (assigned_developer=None) in the real store
    WHEN run_single_build_poll drives the real orchestrator
    THEN LangGraph executes the assignment + planning nodes, pauses at the dev
    tracking HITL, and the store record is updated: assigned_developer is set and
    workflow_status reflects the HITL pause.
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: BuildWorkflowOrchestrator = env["orchestrator"]

    api_run = _api_build_state("build_run_api_001")
    store.upsert_build_run(api_run)

    summary = await run_single_build_poll(store, orchestrator)

    assert summary["started"] == 1, f"Expected 1 started but got {summary}"
    assert summary["errors"] == 0, f"Expected 0 errors but got {summary}"

    # Re-read from the store — the orchestrator must have upserted the updated state.
    persisted = store.get_build_run("build_run_api_001")
    assert persisted is not None, "Expected store to have the build run after poll"

    assert persisted.assigned_developer == "alice@example.com", (
        f"Expected assigned_developer='alice@example.com' after real orchestrator ran, "
        f"got {persisted.assigned_developer!r}"
    )
    assert persisted.workflow_status in ("WAITING_DEV", "IMPLEMENTATION_TRACKING"), (
        f"Expected a HITL-pause status after first run, got {persisted.workflow_status!r}"
    )


@pytest.mark.asyncio
async def test_already_started_build_run_is_skipped_on_next_poll(integration_env):
    """GIVEN a real first poll has already driven a build run to HITL pause
    (assigned_developer is now set in the store)
    WHEN run_single_build_poll is called again on the same store
    THEN the run is NOT started again — started count is 0.
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: BuildWorkflowOrchestrator = env["orchestrator"]

    api_run = _api_build_state("build_run_api_002")
    store.upsert_build_run(api_run)

    # First poll — starts the run via real LangGraph.
    first_summary = await run_single_build_poll(store, orchestrator)
    assert first_summary["started"] == 1

    # Second poll — assigned_developer is now set; runner must skip.
    second_summary = await run_single_build_poll(store, orchestrator)

    assert second_summary["started"] == 0, (
        f"Expected 0 starts on second poll (run already started) but got {second_summary}"
    )
    assert second_summary["resumed"] == 0
    assert second_summary["errors"] == 0


@pytest.mark.asyncio
async def test_existing_run_id_is_used_so_store_record_is_reused(integration_env):
    """GIVEN an API-created run with a known run_id
    WHEN run_single_build_poll drives the real orchestrator
    THEN the store record at the ORIGINAL run_id is updated (not a new record created).
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: BuildWorkflowOrchestrator = env["orchestrator"]

    api_run = _api_build_state("build_run_api_003")
    store.upsert_build_run(api_run)

    await run_single_build_poll(store, orchestrator)

    # The original run_id must still resolve — no new orphan record created.
    persisted = store.get_build_run("build_run_api_003")
    assert persisted is not None, (
        "Expected the API run_id 'build_run_api_003' to still be the key after poll"
    )
    # And assigned_developer must be set — proving the orchestrator wrote to this record.
    assert persisted.assigned_developer is not None, (
        "Expected assigned_developer populated on the original run_id record"
    )
    # The total number of build runs must be 1, not 2 (no duplicate record).
    all_runs = store.list_build_runs()
    assert len(all_runs) == 1, (
        f"Expected exactly 1 build run record after poll but got {len(all_runs)}"
    )


# ── Tests: HITL resume ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_resume_pending_drives_real_langgraph_to_pr_review_pause(integration_env):
    """GIVEN a build run that was driven to the dev-tracking HITL pause by a real poll
    AND the API layer has since set resume_pending_context='dev_submitted_pr'
    WHEN run_single_build_poll is called again
    THEN real LangGraph resumes, advances to the PR-review HITL pause, the resume
    pending flags are cleared from the store, and the PR URL is persisted.
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: BuildWorkflowOrchestrator = env["orchestrator"]

    api_run = _api_build_state("build_run_api_004")
    store.upsert_build_run(api_run)

    # First poll — real LangGraph runs assignment + planning, pauses at dev tracking.
    await run_single_build_poll(store, orchestrator)

    # Simulate the API receiving a HITL response.
    pr_url = "https://github.com/example/repo/pull/99"
    store.set_build_resume_pending("build_run_api_004", "dev_submitted_pr", pr_url)

    # Second poll — must resume via real LangGraph.
    second_summary = await run_single_build_poll(store, orchestrator)

    assert second_summary["resumed"] == 1, (
        f"Expected 1 resumed on second poll but got {second_summary}"
    )
    assert second_summary["errors"] == 0

    # Store record must reflect the PR-review HITL pause.
    persisted = store.get_build_run("build_run_api_004")
    assert persisted is not None
    assert persisted.pr_url == pr_url, (
        f"Expected pr_url={pr_url!r} after resume but got {persisted.pr_url!r}"
    )
    assert persisted.workflow_status in ("WAITING_PR_REVIEW", "PR_REVIEW"), (
        f"Expected PR-review pause status after resume but got {persisted.workflow_status!r}"
    )

    # Resume pending must be cleared from the store.
    still_pending = store.get_build_resume_pending("build_run_api_004")
    assert still_pending is None, (
        f"Expected resume_pending cleared after runner processed it but got {still_pending!r}"
    )


@pytest.mark.asyncio
async def test_full_cycle_start_resume_pr_approve_reaches_deploying(integration_env):
    """GIVEN a build run driven through two real HITL resumes
    WHEN the PR review is approved
    THEN the workflow reaches DEPLOYING and the store reflects final state.
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: BuildWorkflowOrchestrator = env["orchestrator"]

    api_run = _api_build_state("build_run_api_005")
    store.upsert_build_run(api_run)

    # Poll 1: assignment + planning → dev tracking HITL.
    await run_single_build_poll(store, orchestrator)

    # API submits PR URL.
    store.set_build_resume_pending(
        "build_run_api_005", "dev_submitted_pr", "https://github.com/pr/1"
    )

    # Poll 2: resumes → PR review HITL.
    await run_single_build_poll(store, orchestrator)

    # API submits PR approval.
    store.set_build_resume_pending("build_run_api_005", "pr_review_decision", "approve")

    # Poll 3: resumes → merge + deploy → complete.
    third_summary = await run_single_build_poll(store, orchestrator)

    assert third_summary["resumed"] == 1
    assert third_summary["errors"] == 0

    persisted = store.get_build_run("build_run_api_005")
    assert persisted is not None
    assert persisted.workflow_status == "DEPLOYING", (
        f"Expected DEPLOYING after full happy-path approval but got {persisted.workflow_status!r}"
    )
    assert persisted.pr_review_decision == "approve", (
        f"Expected pr_review_decision='approve' but got {persisted.pr_review_decision!r}"
    )


# ── Tests: error handling ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_assignment_service_failure_is_counted_and_stored(integration_env):
    """GIVEN an assignment service that returns failure
    WHEN run_single_build_poll drives the real orchestrator
    THEN the error is counted, the workflow routes to ERROR, and the store record
    reflects the error status (so the runner does not retry it endlessly).
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: BuildWorkflowOrchestrator = env["orchestrator"]

    # Override assignment to fail.
    env["mock_assignment_service"].process_request = AsyncMock(
        return_value={"success": False, "error_message": "No developers available"}
    )

    api_run = _api_build_state("build_run_api_006")
    store.upsert_build_run(api_run)

    summary = await run_single_build_poll(store, orchestrator)

    # The orchestrator handles the failure gracefully (ERROR route, not an exception),
    # so the runner counts it as started (not errored) and the store shows ERROR.
    assert summary["errors"] == 0, (
        "Expected the orchestrator to handle assignment failure gracefully (no runner exception)"
    )
    persisted = store.get_build_run("build_run_api_006")
    assert persisted is not None
    assert persisted.workflow_status == "ERROR", (
        f"Expected workflow_status ERROR after assignment failure but got {persisted.workflow_status!r}"
    )
