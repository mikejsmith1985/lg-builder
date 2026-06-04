"""
Test the production runner's graceful handling of an orphaned run (B4).

A run whose LangGraph state was lost (e.g. after an ephemeral-storage restart) but which
still has a queued resume must be failed once and dropped from polling — not retried and
errored on every cycle.
"""

from __future__ import annotations

import tempfile

import pytest

from admin_console_store import AdminConsoleStore
from production_workflow_runner import run_single_production_poll
from schemas import ProductionState, WorkflowStatus


class _OrphanOrchestrator:
    """Fake orchestrator with no persisted state — resume/start must never be called."""

    async def has_persisted_state(self, run_id: str) -> bool:
        return False

    async def resume_workflow(self, **_kwargs):  # pragma: no cover - must not be reached
        raise AssertionError("resume_workflow should not be called for an orphaned run")

    async def run_workflow(self, **_kwargs):  # pragma: no cover - must not be reached
        raise AssertionError("run_workflow should not be called for an orphaned run")


@pytest.mark.asyncio
async def test_orphaned_production_run_is_marked_error_and_dropped():
    """GIVEN a run with a queued resume but no persisted state WHEN polled THEN it is marked
    ERROR, its pending resume is cleared, and resume is never attempted."""
    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")
        now_iso = "2026-05-31T19:25:34Z"
        store.upsert_production_run(
            ProductionState(
                production_run_id="production_run_orphan_1",
                build_run_id="build_1",
                jira_issue_id="SBRO-1",
                workflow_status=WorkflowStatus.VERIFYING_PRODUCTION,
                created_timestamp=now_iso,
                updated_timestamp=now_iso,
                audit_log=[{"node": "verify"}],
            )
        )
        store.set_production_resume_pending("production_run_orphan_1", "production_verified", "verified")

        result = await run_single_production_poll(store, _OrphanOrchestrator())

        assert result["errors"] == 1
        assert result["resumed"] == 0
        updated_run = store.get_production_run("production_run_orphan_1")
        assert updated_run.workflow_status == WorkflowStatus.ERROR.value
        # The pending resume was dropped so the run won't be retried next cycle.
        assert store.get_production_resume_pending("production_run_orphan_1") is None


@pytest.mark.asyncio
async def test_healthy_production_run_with_state_is_resumed_not_failed():
    """GIVEN a queued resume WITH persisted state THEN the run is resumed normally, not failed."""

    class _HealthyOrchestrator:
        def __init__(self) -> None:
            self.resumed = False

        async def has_persisted_state(self, run_id: str) -> bool:
            return True

        async def resume_workflow(self, **_kwargs):
            self.resumed = True

            class _Result:
                is_interrupted = False

                class production_state:  # noqa: N801 - simple stand-in
                    workflow_status = "PRODUCTION_COMPLETE"

            return _Result()

    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")
        now_iso = "2026-06-02T10:00:00Z"
        store.upsert_production_run(
            ProductionState(
                production_run_id="production_run_healthy_1",
                build_run_id="build_2",
                jira_issue_id="SBRO-2",
                workflow_status=WorkflowStatus.VERIFYING_PRODUCTION,
                created_timestamp=now_iso,
                updated_timestamp=now_iso,
                audit_log=[{"node": "verify"}],
            )
        )
        store.set_production_resume_pending("production_run_healthy_1", "production_verified", "verified")

        orchestrator = _HealthyOrchestrator()
        result = await run_single_production_poll(store, orchestrator)

        assert orchestrator.resumed is True
        assert result["resumed"] == 1
        assert result["errors"] == 0
        # A healthy run is not marked ERROR by the orphan guard.
        assert store.get_production_run("production_run_healthy_1").workflow_status != WorkflowStatus.ERROR.value
