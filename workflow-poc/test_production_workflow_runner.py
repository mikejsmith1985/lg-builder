"""
Integration tests for production_workflow_runner — run_single_production_poll.

Uses the REAL ProductionWorkflowOrchestrator (and therefore real LangGraph graph
execution) with mock agent services at the process_request boundary — the same
pattern as test_production_workflow_orchestrator.py.  The store and checkpointer
are also real so assertions can be made on what the orchestrator actually wrote
rather than what a mock claims to have done.

This validates the full integration path:
  API creates record (empty audit_log) → runner starts real LangGraph →
  orchestrator populates audit_log and upserts → next poll skips the run →
  API sets resume_pending → runner resumes real LangGraph → workflow completes →
  store reflects final state, pending cleared.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from admin_console_store import AdminConsoleStore
from production_workflow_orchestrator import ProductionWorkflowOrchestrator
from production_workflow_runner import run_single_production_poll
from langgraph_orchestrator import FileStateCheckpointer
from schemas import ProductionState, WorkflowStatus


# ── Shared service responses ──────────────────────────────────────────────────

_VERIFY_SUCCESS = {
    "success": True,
    "decision": "verified",
    "production_run_id": "production_run_api_001",
    "jira_issue_id": "PROJ-10",
    "verifier_name": "ops@example.com",
    "notes": None,
}

_MONITORING_CLEAN = {
    "success": True,
    "defects_found": False,
    "defect_signals": [],
}

_MONITORING_DEFECTS = {
    "success": True,
    "defects_found": True,
    "defect_signals": [
        {
            "type": "error",
            "severity": "high",
            "description": "5xx spike in checkout service",
            "environment": "production",
            "source_provider": "simulated",
            "raw_data": {},
        }
    ],
}


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture()
def integration_env():
    """Return a real store, real checkpointer, and a real ProductionWorkflowOrchestrator.

    Agent services are mocked at the process_request level — no LLM or external
    monitoring service is invoked, but the real LangGraph StateGraph runs.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "production_runner_integration.db")
        checkpoint_dir = str(Path(tmpdir) / "checkpoints")

        store = AdminConsoleStore(database_path=db_path)
        checkpointer = FileStateCheckpointer(checkpoint_directory=checkpoint_dir)

        mock_verify_service = AsyncMock()
        mock_verify_service.process_request = AsyncMock(return_value=_VERIFY_SUCCESS)

        mock_monitoring_service = AsyncMock()
        mock_monitoring_service.process_request = AsyncMock(return_value=_MONITORING_CLEAN)

        orchestrator = ProductionWorkflowOrchestrator(
            production_verify_service=mock_verify_service,
            monitoring_scan_service=mock_monitoring_service,
            state_checkpointer=checkpointer,
            admin_console_store=store,
            # hitl_coordinator=None → falls back to generated checkpoint ID (safe for tests)
        )

        yield {
            "store": store,
            "checkpointer": checkpointer,
            "orchestrator": orchestrator,
            "mock_verify_service": mock_verify_service,
            "mock_monitoring_service": mock_monitoring_service,
        }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _api_production_state(run_id: str = "production_run_api_001") -> ProductionState:
    """Return a ProductionState as the API layer would create it — empty audit_log."""
    return ProductionState(
        production_run_id=run_id,
        build_run_id="build_run_parent_001",
        jira_issue_id="PROJ-10",
        jira_issue_url=None,
        deployed_version="v1.0.0",
        deployed_environment="production",
        workflow_status=WorkflowStatus.VERIFYING_PRODUCTION,
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
        audit_log=[],  # empty — API never appends to audit_log
    )


# ── Tests: new run start ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_new_production_run_drives_real_langgraph_to_hitl_pause(integration_env):
    """GIVEN an API-created ProductionState (empty audit_log) in the real store
    WHEN run_single_production_poll drives the real orchestrator
    THEN LangGraph executes the production_verification node, pauses at the HITL,
    and the store record is updated: audit_log is non-empty and the HITL checkpoint
    ID is recorded.
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: ProductionWorkflowOrchestrator = env["orchestrator"]

    api_run = _api_production_state("production_run_api_001")
    store.upsert_production_run(api_run)

    summary = await run_single_production_poll(store, orchestrator)

    assert summary["started"] == 1, f"Expected 1 started but got {summary}"
    assert summary["errors"] == 0, f"Expected 0 errors but got {summary}"

    # Re-read from the store — the orchestrator must have upserted updated state.
    persisted = store.get_production_run("production_run_api_001")
    assert persisted is not None, "Expected store to have the production run after poll"

    assert len(persisted.audit_log) > 0, (
        f"Expected audit_log to be non-empty after real orchestrator ran, "
        f"got {persisted.audit_log!r}"
    )
    assert persisted.workflow_status == "VERIFYING_PRODUCTION", (
        f"Expected workflow_status VERIFYING_PRODUCTION at HITL pause, "
        f"got {persisted.workflow_status!r}"
    )


@pytest.mark.asyncio
async def test_already_started_production_run_is_skipped_on_next_poll(integration_env):
    """GIVEN a real first poll has driven a production run to the HITL pause
    (audit_log is now non-empty in the store)
    WHEN run_single_production_poll is called again
    THEN the run is NOT started again — started count is 0.
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: ProductionWorkflowOrchestrator = env["orchestrator"]

    api_run = _api_production_state("production_run_api_002")
    store.upsert_production_run(api_run)

    # First poll — real LangGraph runs, populates audit_log.
    first_summary = await run_single_production_poll(store, orchestrator)
    assert first_summary["started"] == 1

    # Second poll — audit_log is now non-empty; runner must skip.
    second_summary = await run_single_production_poll(store, orchestrator)

    assert second_summary["started"] == 0, (
        f"Expected 0 starts on second poll (run already started) but got {second_summary}"
    )
    assert second_summary["resumed"] == 0
    assert second_summary["errors"] == 0


@pytest.mark.asyncio
async def test_existing_run_id_is_used_so_store_record_is_reused(integration_env):
    """GIVEN an API-created run with a known production_run_id
    WHEN run_single_production_poll drives the real orchestrator
    THEN the store record at the ORIGINAL production_run_id is updated — no
    duplicate record is created with a new orchestrator-generated ID.
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: ProductionWorkflowOrchestrator = env["orchestrator"]

    api_run = _api_production_state("production_run_api_003")
    store.upsert_production_run(api_run)

    await run_single_production_poll(store, orchestrator)

    # Original run_id must still resolve.
    persisted = store.get_production_run("production_run_api_003")
    assert persisted is not None, (
        "Expected the API run_id 'production_run_api_003' to still be the key after poll"
    )
    # audit_log must be non-empty — proving the orchestrator wrote to this record.
    assert len(persisted.audit_log) > 0, (
        "Expected audit_log populated on the original run_id record"
    )
    # Total production runs must be 1, not 2 (no orphan record from orchestrator).
    all_runs = store.list_production_runs()
    assert len(all_runs) == 1, (
        f"Expected exactly 1 production run record after poll but got {len(all_runs)}"
    )


# ── Tests: HITL resume ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_resume_pending_verified_drives_real_langgraph_to_completion(integration_env):
    """GIVEN a production run that was driven to the verification HITL by a real poll
    AND the API layer has since set resume_pending_context='production_verified'
    WHEN run_single_production_poll is called again
    THEN real LangGraph resumes, runs monitoring + analytics, completes with
    PRODUCTION_COMPLETE, and the resume pending flags are cleared from the store.
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: ProductionWorkflowOrchestrator = env["orchestrator"]

    api_run = _api_production_state("production_run_api_004")
    store.upsert_production_run(api_run)

    # First poll — real LangGraph runs, pauses at production verification HITL.
    await run_single_production_poll(store, orchestrator)

    # Simulate the API receiving a HITL response.
    store.set_production_resume_pending("production_run_api_004", "production_verified", "verified")

    # Second poll — must resume via real LangGraph.
    second_summary = await run_single_production_poll(store, orchestrator)

    assert second_summary["resumed"] == 1, (
        f"Expected 1 resumed on second poll but got {second_summary}"
    )
    assert second_summary["errors"] == 0

    # Store record must reflect workflow completion.
    persisted = store.get_production_run("production_run_api_004")
    assert persisted is not None
    assert persisted.workflow_status == "PRODUCTION_COMPLETE", (
        f"Expected PRODUCTION_COMPLETE after resume with 'verified' but got {persisted.workflow_status!r}"
    )
    assert persisted.verification_decision == "verified", (
        f"Expected verification_decision='verified' but got {persisted.verification_decision!r}"
    )

    # Resume pending must be cleared.
    still_pending = store.get_production_resume_pending("production_run_api_004")
    assert still_pending is None, (
        f"Expected production resume_pending cleared after runner processed it but got {still_pending!r}"
    )


@pytest.mark.asyncio
async def test_resume_with_defects_records_defects_and_enhancement_signals(integration_env):
    """GIVEN a production run resumed after verification AND the monitoring service
    returns defect signals
    WHEN run_single_production_poll drives the real orchestrator through completion
    THEN the store record contains the detected defects and derived enhancement signals.
    """
    env = integration_env
    store: AdminConsoleStore = env["store"]
    orchestrator: ProductionWorkflowOrchestrator = env["orchestrator"]

    # Override monitoring to return defects.
    env["mock_monitoring_service"].process_request = AsyncMock(return_value=_MONITORING_DEFECTS)

    api_run = _api_production_state("production_run_api_005")
    store.upsert_production_run(api_run)

    # Poll 1: HITL pause.
    await run_single_production_poll(store, orchestrator)

    # API submits verification.
    store.set_production_resume_pending("production_run_api_005", "production_verified", "verified")

    # Poll 2: resume → monitoring detects defects → analytics → complete.
    await run_single_production_poll(store, orchestrator)

    persisted = store.get_production_run("production_run_api_005")
    assert persisted is not None
    assert len(persisted.defects_detected) == 1, (
        f"Expected 1 defect in defects_detected but got {persisted.defects_detected!r}"
    )
    assert len(persisted.enhancement_signals) >= 1, (
        f"Expected at least 1 enhancement signal derived from defect but got "
        f"{persisted.enhancement_signals!r}"
    )
    assert persisted.workflow_status == "PRODUCTION_COMPLETE", (
        f"Expected PRODUCTION_COMPLETE after defect detection but got {persisted.workflow_status!r}"
    )
