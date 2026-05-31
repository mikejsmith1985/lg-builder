"""
Tests for production_workflow_runner — run_single_production_poll.

Uses a real SQLite store (in a temp directory) and a mock
ProductionWorkflowOrchestrator so the poll logic is exercised end-to-end
without requiring LangGraph or live monitoring services.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from admin_console_store import AdminConsoleStore
from production_workflow_runner import run_single_production_poll
from schemas import ProductionState, WorkflowStatus


# ── Helpers ───────────────────────────────────────────────────────────────────


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_production_state(
    run_id: str,
    audit_log: list | None = None,
    workflow_status: WorkflowStatus = WorkflowStatus.VERIFYING_PRODUCTION,
) -> ProductionState:
    return ProductionState(
        production_run_id=run_id,
        build_run_id="build_run_parent_001",
        jira_issue_id="PROJ-10",
        jira_issue_url=None,
        deployed_version="v1.0.0",
        deployed_environment="production",
        workflow_status=workflow_status,
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
        audit_log=audit_log or [],
    )


def _make_mock_orchestrator(
    *,
    is_interrupted: bool = True,
    checkpoint_id: str | None = "chk_prod_001",
) -> MagicMock:
    result = MagicMock()
    result.is_interrupted = is_interrupted
    result.checkpoint_id = checkpoint_id
    result.production_state = MagicMock()
    result.production_state.workflow_status = WorkflowStatus.VERIFYING_PRODUCTION

    orchestrator = MagicMock()
    orchestrator.run_workflow = AsyncMock(return_value=result)
    orchestrator.resume_workflow = AsyncMock(return_value=result)
    return orchestrator


@pytest.fixture()
def store():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "test_production_runner.db")
        yield AdminConsoleStore(database_path=db_path)


# ── Tests: new run handling ───────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_new_production_run_calls_run_workflow(store):
    """GIVEN a production run with an empty audit_log (API-created, not yet started)
    WHEN run_single_production_poll is called
    THEN orchestrator.run_workflow is called with the API run_id as existing_run_id.
    """
    production_state = _make_production_state("production_run_001")
    store.upsert_production_run(production_state)

    orchestrator = _make_mock_orchestrator(is_interrupted=True)
    summary = await run_single_production_poll(store, orchestrator)

    assert summary["started"] == 1, f"Expected 1 started but got {summary['started']}"
    assert summary["resumed"] == 0
    assert summary["errors"] == 0

    orchestrator.run_workflow.assert_called_once()
    call_kwargs = orchestrator.run_workflow.call_args.kwargs
    assert call_kwargs.get("existing_run_id") == "production_run_001", (
        f"Expected existing_run_id='production_run_001' but got {call_kwargs.get('existing_run_id')!r}"
    )


@pytest.mark.asyncio
async def test_already_started_production_run_is_skipped(store):
    """GIVEN a production run with a non-empty audit_log (orchestrator already started it)
    WHEN run_single_production_poll is called
    THEN orchestrator.run_workflow is NOT called.
    """
    production_state = _make_production_state(
        "production_run_002",
        audit_log=[{"event": "WAITING_PRODUCTION_VERIFY", "message": "paused"}],
    )
    store.upsert_production_run(production_state)

    orchestrator = _make_mock_orchestrator()
    summary = await run_single_production_poll(store, orchestrator)

    assert summary["started"] == 0
    assert summary["resumed"] == 0
    orchestrator.run_workflow.assert_not_called()


@pytest.mark.asyncio
async def test_empty_store_returns_zero_counts(store):
    """GIVEN no production runs in the store
    WHEN run_single_production_poll is called
    THEN summary is all zeros and neither orchestrator method is called.
    """
    orchestrator = _make_mock_orchestrator()
    summary = await run_single_production_poll(store, orchestrator)

    assert summary == {"started": 0, "resumed": 0, "errors": 0}
    orchestrator.run_workflow.assert_not_called()
    orchestrator.resume_workflow.assert_not_called()


# ── Tests: HITL resume handling ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_resume_pending_calls_resume_workflow_and_clears_pending(store):
    """GIVEN a production run with resume_pending_context set in the store
    WHEN run_single_production_poll is called
    THEN orchestrator.resume_workflow is called and the pending flags are cleared.
    """
    production_state = _make_production_state(
        "production_run_003",
        audit_log=[{"event": "WAITING_PRODUCTION_VERIFY"}],
    )
    store.upsert_production_run(production_state)
    store.set_production_resume_pending("production_run_003", "production_verified", "verified")

    orchestrator = _make_mock_orchestrator(is_interrupted=False, checkpoint_id=None)
    summary = await run_single_production_poll(store, orchestrator)

    assert summary["resumed"] == 1, f"Expected 1 resumed but got {summary['resumed']}"
    assert summary["started"] == 0

    orchestrator.resume_workflow.assert_called_once()
    call_kwargs = orchestrator.resume_workflow.call_args.kwargs
    assert call_kwargs.get("run_id") == "production_run_003"
    assert call_kwargs.get("resume_context") == "production_verified"
    assert call_kwargs.get("responder_input") == "verified"

    stored_pending = store.get_production_resume_pending("production_run_003")
    assert stored_pending is None, (
        f"Expected production resume_pending to be cleared but got: {stored_pending!r}"
    )


@pytest.mark.asyncio
async def test_resume_takes_priority_over_new_run_start(store):
    """GIVEN a production run with empty audit_log AND resume_pending_context set
    WHEN run_single_production_poll is called
    THEN resume_workflow is called (not run_workflow), since resume has higher priority.
    """
    production_state = _make_production_state("production_run_004", audit_log=[])
    store.upsert_production_run(production_state)
    store.set_production_resume_pending("production_run_004", "production_verified", "verified")

    orchestrator = _make_mock_orchestrator(is_interrupted=False)
    summary = await run_single_production_poll(store, orchestrator)

    assert summary["resumed"] == 1
    assert summary["started"] == 0
    orchestrator.resume_workflow.assert_called_once()
    orchestrator.run_workflow.assert_not_called()


# ── Tests: error handling ─────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_orchestrator_start_error_is_counted_and_does_not_crash(store):
    """GIVEN the orchestrator raises during run_workflow
    WHEN run_single_production_poll is called
    THEN the error is counted and the exception does not propagate.
    """
    production_state = _make_production_state("production_run_005")
    store.upsert_production_run(production_state)

    orchestrator = MagicMock()
    orchestrator.run_workflow = AsyncMock(side_effect=RuntimeError("monitoring provider offline"))
    orchestrator.resume_workflow = AsyncMock()

    summary = await run_single_production_poll(store, orchestrator)

    assert summary["errors"] == 1
    assert summary["started"] == 0


@pytest.mark.asyncio
async def test_orchestrator_resume_error_is_counted_and_does_not_crash(store):
    """GIVEN the orchestrator raises during resume_workflow
    WHEN run_single_production_poll is called with a pending resume
    THEN the error is counted and the exception does not propagate.
    """
    production_state = _make_production_state(
        "production_run_006",
        audit_log=[{"event": "WAITING_PRODUCTION_VERIFY"}],
    )
    store.upsert_production_run(production_state)
    store.set_production_resume_pending("production_run_006", "production_verified", "issue_found")

    orchestrator = MagicMock()
    orchestrator.run_workflow = AsyncMock()
    orchestrator.resume_workflow = AsyncMock(side_effect=ValueError("invalid resume_context"))

    summary = await run_single_production_poll(store, orchestrator)

    assert summary["errors"] == 1
    assert summary["resumed"] == 0
