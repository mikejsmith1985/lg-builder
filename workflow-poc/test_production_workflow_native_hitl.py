"""
Tests for native LangGraph HITL in the production workflow — interrupt() + Command(resume) — Phase 6.

The production graph adopts the same LangGraph-native state management as intake and build: the
compiled graph is wired with a checkpointer, every run is scoped by ``thread_id == production_run_id``,
the single HITL pause (human production verification → VERIFYING_PRODUCTION) suspends the graph via
the dynamic ``interrupt()`` primitive, and a paused run resumes with ``Command(resume=…)`` from the
exact interrupt — NOT by loading state and re-invoking the whole graph from the top.

These tests MUST FAIL initially (RED): the native interrupt/resume path does not exist on the
production orchestrator yet (no ``workflow_checkpointer`` parameter, no checkpointer-compiled graph).
"""

from __future__ import annotations

import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest

from checkpointer_factory import build_checkpointer
from production_workflow_orchestrator import ProductionWorkflowOrchestrator

# ── Shared fixtures ─────────────────────────────────────────────────────────────

_BUILD_RUN_ID = "build_run_20250101_120000_00000000_abcd1234"
_JIRA_ISSUE_ID = "PROJ-42"
_JIRA_ISSUE_URL = "https://jira.example.com/PROJ-42"

_VERIFY_SUCCESS_RESPONSE = {
    "success": True,
    "decision": "verified",
    "production_run_id": "production_run_test",
    "jira_issue_id": _JIRA_ISSUE_ID,
    "verifier_name": "ops-team@example.com",
    "notes": None,
}

_MONITORING_CLEAN_RESPONSE = {
    "success": True,
    "defects_found": False,
    "defect_signals": [],
}


def _build_services(verify_decision: str = "verified") -> dict:
    """Return fresh AsyncMock verify + monitoring services with call-count tracking."""
    verify_service = AsyncMock()
    verify_service.process_request = AsyncMock(
        return_value={**_VERIFY_SUCCESS_RESPONSE, "decision": verify_decision}
    )
    monitoring_service = AsyncMock()
    monitoring_service.process_request = AsyncMock(return_value=_MONITORING_CLEAN_RESPONSE)
    return {"verify_service": verify_service, "monitoring_service": monitoring_service}


def _build_orchestrator(services: dict, saver) -> ProductionWorkflowOrchestrator:
    """Construct a checkpointer-wired ProductionWorkflowOrchestrator (no hitl_coordinator)."""
    return ProductionWorkflowOrchestrator(
        production_verify_service=services["verify_service"],
        monitoring_scan_service=services["monitoring_service"],
        admin_console_store=MagicMock(),
        workflow_checkpointer=saver,
    )


# ── Tests ───────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_native_pause_suspends_at_production_verification():
    """A new production run pauses natively at verification: interrupted, VERIFYING_PRODUCTION, a
    checkpoint id, and the graph thread (thread_id == production_run_id) is genuinely suspended."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_prod.sqlite3"
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services()
            orchestrator = _build_orchestrator(services, saver)

            result = await orchestrator.run_workflow(
                build_run_id=_BUILD_RUN_ID,
                jira_issue_id=_JIRA_ISSUE_ID,
                jira_issue_url=_JIRA_ISSUE_URL,
            )

            assert result.is_interrupted is True
            assert result.checkpoint_id
            assert result.production_state.workflow_status == "VERIFYING_PRODUCTION"
            # The verify service is NOT called while merely pausing for the human.
            assert services["verify_service"].process_request.call_count == 0

            thread_config = {"configurable": {"thread_id": result.run_id}}
            snapshot = await orchestrator._compiled_graph.aget_state(thread_config)
            assert snapshot.next  # non-empty => suspended, not completed at END


@pytest.mark.asyncio
async def test_native_resume_verified_continues_from_interrupt_to_complete():
    """Resuming with 'verified' continues from the verification interrupt through monitoring to
    PRODUCTION_COMPLETE — the verify service runs exactly once (on resume), never replayed."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_prod.sqlite3"
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services()
            orchestrator = _build_orchestrator(services, saver)

            paused = await orchestrator.run_workflow(
                build_run_id=_BUILD_RUN_ID, jira_issue_id=_JIRA_ISSUE_ID
            )
            assert paused.is_interrupted is True

            final = await orchestrator.resume_workflow(
                run_id=paused.run_id, responder_input="verified", resume_context="production_verified"
            )

            assert final.is_interrupted is False
            assert final.route_name == "complete_path"
            assert final.production_state.workflow_status == "PRODUCTION_COMPLETE"
            assert final.production_state.verification_decision == "verified"
            assert services["verify_service"].process_request.call_count == 1
            assert services["monitoring_service"].process_request.call_count == 1
            # The same thread is now complete (no longer suspended).
            thread_config = {"configurable": {"thread_id": final.run_id}}
            assert not (await orchestrator._compiled_graph.aget_state(thread_config)).next


@pytest.mark.asyncio
async def test_native_resume_issue_found_still_completes():
    """An 'issue_found' verdict still resumes from the interrupt and completes, recording the
    decision for operator review."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_prod.sqlite3"
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services(verify_decision="issue_found")
            orchestrator = _build_orchestrator(services, saver)

            paused = await orchestrator.run_workflow(
                build_run_id=_BUILD_RUN_ID, jira_issue_id=_JIRA_ISSUE_ID
            )
            final = await orchestrator.resume_workflow(
                run_id=paused.run_id, responder_input="issue_found", resume_context="production_verified"
            )

            assert final.is_interrupted is False
            assert final.production_state.workflow_status == "PRODUCTION_COMPLETE"
            assert final.production_state.verification_decision == "issue_found"


@pytest.mark.asyncio
async def test_has_persisted_state_reads_the_checkpointer():
    """``has_persisted_state`` reflects the LangGraph checkpointer: True for a suspended run's
    thread, False for an unknown run id (so the runner's orphaned-run guard still works)."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_prod.sqlite3"
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services()
            orchestrator = _build_orchestrator(services, saver)

            paused = await orchestrator.run_workflow(
                build_run_id=_BUILD_RUN_ID, jira_issue_id=_JIRA_ISSUE_ID
            )

            assert await orchestrator.has_persisted_state(paused.run_id) is True
            assert await orchestrator.has_persisted_state("production_run_does_not_exist") is False


@pytest.mark.asyncio
async def test_native_resume_survives_process_restart_via_durable_checkpointer():
    """Plan §8 — a mid-run restart resumes from the last checkpoint. Run to the verification pause
    with one saver/orchestrator, drop both (simulating a restart), reopen a fresh checkpointer over
    the same on-disk DB, and a brand-new orchestrator resumes the suspended thread to completion."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_prod.sqlite3"

        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services()
            orchestrator = _build_orchestrator(services, saver)
            paused = await orchestrator.run_workflow(
                build_run_id=_BUILD_RUN_ID, jira_issue_id=_JIRA_ISSUE_ID
            )
            assert paused.is_interrupted is True
            run_id = paused.run_id

        async with build_checkpointer(backend="sqlite", database_path=database_path) as reopened_saver:
            fresh_services = _build_services()
            resumed_orchestrator = _build_orchestrator(fresh_services, reopened_saver)

            assert await resumed_orchestrator.has_persisted_state(run_id) is True
            final = await resumed_orchestrator.resume_workflow(
                run_id=run_id, responder_input="verified", resume_context="production_verified"
            )

            assert final.is_interrupted is False
            assert final.route_name == "complete_path"
            assert final.production_state.workflow_status == "PRODUCTION_COMPLETE"
            # The fresh process resumed from the durable checkpoint — verify ran once (this process),
            # nothing was replayed from the top.
            assert fresh_services["verify_service"].process_request.call_count == 1


@pytest.mark.asyncio
async def test_default_in_memory_checkpointer_pauses_and_resumes_natively():
    """With no explicit checkpointer the production orchestrator defaults to an in-memory saver and
    still pauses + resumes natively end-to-end."""
    services = _build_services()
    orchestrator = ProductionWorkflowOrchestrator(
        production_verify_service=services["verify_service"],
        monitoring_scan_service=services["monitoring_service"],
    )

    paused = await orchestrator.run_workflow(build_run_id=_BUILD_RUN_ID, jira_issue_id=_JIRA_ISSUE_ID)
    assert paused.is_interrupted is True
    assert paused.checkpoint_id

    final = await orchestrator.resume_workflow(
        run_id=paused.run_id, responder_input="verified", resume_context="production_verified"
    )
    assert final.is_interrupted is False
    assert final.route_name == "complete_path"
    assert final.production_state.workflow_status == "PRODUCTION_COMPLETE"
