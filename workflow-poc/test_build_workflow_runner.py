"""
Tests for build_workflow_runner — run_single_build_poll.

Uses a real SQLite store (in a temp directory) and a mock BuildWorkflowOrchestrator
so the poll logic is exercised end-to-end without requiring LangGraph or live AI services.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from admin_console_store import AdminConsoleStore
from build_workflow_runner import run_single_build_poll
from schemas import BuildState, WorkflowStatus


# ── Helpers ───────────────────────────────────────────────────────────────────


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_build_state(
    run_id: str,
    assigned_developer: str | None = None,
    audit_log: list | None = None,
) -> BuildState:
    return BuildState(
        build_run_id=run_id,
        intake_ticket_id="SNow-001",
        jira_issue_id="PROJ-1",
        jira_issue_url=None,
        assigned_developer=assigned_developer,
        workflow_status=WorkflowStatus.ASSIGNED,
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
        audit_log=audit_log or [],
    )


def _make_mock_orchestrator(
    *,
    is_interrupted: bool = True,
    checkpoint_id: str | None = "chk_001",
) -> MagicMock:
    """Return a mock orchestrator whose run/resume return a minimal result object."""
    result = MagicMock()
    result.is_interrupted = is_interrupted
    result.checkpoint_id = checkpoint_id
    result.build_state = MagicMock()
    result.build_state.workflow_status = WorkflowStatus.ASSIGNED

    orchestrator = MagicMock()
    orchestrator.run_workflow = AsyncMock(return_value=result)
    orchestrator.resume_workflow = AsyncMock(return_value=result)
    return orchestrator


@pytest.fixture()
def store_and_client():
    """Return an AdminConsoleStore backed by a fresh SQLite DB in a temp directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "test_runner.db")
        yield AdminConsoleStore(database_path=db_path)


# ── Tests: new run handling ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_new_build_run_calls_run_workflow(store_and_client):
    """GIVEN a build run with assigned_developer=None
    WHEN run_single_build_poll is called
    THEN orchestrator.run_workflow is called once with the API run_id as existing_run_id.
    """
    store = store_and_client
    build_state = _make_build_state("build_run_001")
    store.upsert_build_run(build_state)

    orchestrator = _make_mock_orchestrator(is_interrupted=True)
    summary = await run_single_build_poll(store, orchestrator)

    assert summary["started"] == 1, f"Expected 1 started but got {summary['started']}"
    assert summary["resumed"] == 0
    assert summary["errors"] == 0

    orchestrator.run_workflow.assert_called_once()
    call_kwargs = orchestrator.run_workflow.call_args.kwargs
    assert call_kwargs.get("existing_run_id") == "build_run_001", (
        f"Expected existing_run_id='build_run_001' but got {call_kwargs.get('existing_run_id')!r}"
    )


@pytest.mark.asyncio
async def test_already_started_build_run_is_skipped(store_and_client):
    """GIVEN a build run with assigned_developer already set
    WHEN run_single_build_poll is called
    THEN orchestrator.run_workflow is NOT called (run already started).
    """
    store = store_and_client
    build_state = _make_build_state("build_run_002", assigned_developer="Alice")
    store.upsert_build_run(build_state)

    orchestrator = _make_mock_orchestrator()
    summary = await run_single_build_poll(store, orchestrator)

    assert summary["started"] == 0
    assert summary["resumed"] == 0
    orchestrator.run_workflow.assert_not_called()


@pytest.mark.asyncio
async def test_empty_store_returns_zero_counts(store_and_client):
    """GIVEN no build runs in the store
    WHEN run_single_build_poll is called
    THEN summary is all zeros and neither orchestrator method is called.
    """
    store = store_and_client
    orchestrator = _make_mock_orchestrator()
    summary = await run_single_build_poll(store, orchestrator)

    assert summary == {"started": 0, "resumed": 0, "errors": 0}
    orchestrator.run_workflow.assert_not_called()
    orchestrator.resume_workflow.assert_not_called()


# ── Tests: HITL resume handling ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_resume_pending_calls_resume_workflow_and_clears_pending(store_and_client):
    """GIVEN a build run with resume_pending_context set in the store
    WHEN run_single_build_poll is called
    THEN orchestrator.resume_workflow is called and the pending flags are cleared.
    """
    store = store_and_client
    build_state = _make_build_state("build_run_003", assigned_developer="Bob")
    store.upsert_build_run(build_state)
    store.set_build_resume_pending("build_run_003", "dev_submitted_pr", "https://github.com/example/pr/1")

    orchestrator = _make_mock_orchestrator(is_interrupted=False, checkpoint_id=None)
    summary = await run_single_build_poll(store, orchestrator)

    assert summary["resumed"] == 1, f"Expected 1 resumed but got {summary['resumed']}"
    assert summary["started"] == 0
    orchestrator.resume_workflow.assert_called_once()

    call_kwargs = orchestrator.resume_workflow.call_args.kwargs
    assert call_kwargs.get("run_id") == "build_run_003"
    assert call_kwargs.get("resume_context") == "dev_submitted_pr"
    assert call_kwargs.get("responder_input") == "https://github.com/example/pr/1"

    # Pending flags must be cleared after the resume.
    stored_pending = store.get_build_resume_pending("build_run_003")
    assert stored_pending is None, (
        f"Expected resume_pending to be cleared but store still has: {stored_pending!r}"
    )


@pytest.mark.asyncio
async def test_resume_takes_priority_over_new_run_start(store_and_client):
    """GIVEN a build run with assigned_developer=None AND resume_pending_context set
    WHEN run_single_build_poll is called
    THEN resume_workflow is called (not run_workflow), since resume has higher priority.
    """
    store = store_and_client
    # assigned_developer=None would normally trigger a new start.
    build_state = _make_build_state("build_run_004", assigned_developer=None)
    store.upsert_build_run(build_state)
    store.set_build_resume_pending("build_run_004", "dev_submitted_pr", "https://github.com/pr/2")

    orchestrator = _make_mock_orchestrator(is_interrupted=False)
    summary = await run_single_build_poll(store, orchestrator)

    assert summary["resumed"] == 1
    assert summary["started"] == 0
    orchestrator.resume_workflow.assert_called_once()
    orchestrator.run_workflow.assert_not_called()


# ── Tests: error handling ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_orchestrator_start_error_is_counted_and_does_not_crash(store_and_client):
    """GIVEN the orchestrator raises during run_workflow
    WHEN run_single_build_poll is called
    THEN the error is counted and the runner does not propagate the exception.
    """
    store = store_and_client
    build_state = _make_build_state("build_run_005")
    store.upsert_build_run(build_state)

    orchestrator = MagicMock()
    orchestrator.run_workflow = AsyncMock(side_effect=RuntimeError("LangGraph exploded"))
    orchestrator.resume_workflow = AsyncMock()

    summary = await run_single_build_poll(store, orchestrator)

    assert summary["errors"] == 1
    assert summary["started"] == 0


@pytest.mark.asyncio
async def test_orchestrator_resume_error_is_counted_and_does_not_crash(store_and_client):
    """GIVEN the orchestrator raises during resume_workflow
    WHEN run_single_build_poll is called with a pending resume
    THEN the error is counted and the runner does not propagate the exception.
    """
    store = store_and_client
    build_state = _make_build_state("build_run_006", assigned_developer="Carol")
    store.upsert_build_run(build_state)
    store.set_build_resume_pending("build_run_006", "pr_review_decision", "approve")

    orchestrator = MagicMock()
    orchestrator.run_workflow = AsyncMock()
    orchestrator.resume_workflow = AsyncMock(side_effect=ValueError("bad resume_context"))

    summary = await run_single_build_poll(store, orchestrator)

    assert summary["errors"] == 1
    assert summary["resumed"] == 0
