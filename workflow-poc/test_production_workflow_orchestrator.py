"""
Tests for the ProductionWorkflowOrchestrator — TDD GREEN phase.

These tests define the expected behaviour of the Production Verification &
Monitoring Workflow: the single HITL pause at production verification, automated
monitoring scan, enhancement signal derivation, defect intake auto-spawn, and
error handling.

Test structure mirrors test_build_workflow_orchestrator.py so the two orchestrator
behaviours remain easy to compare and maintain in parallel.
"""

from __future__ import annotations

import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest

from production_workflow_orchestrator import (
    ProductionWorkflowExecutionResult,
    ProductionWorkflowOrchestrator,
    ProductionGraphState,
)
from langgraph_orchestrator import FileStateCheckpointer


# ── Module-level helpers ──────────────────────────────────────────────────────

_BUILD_RUN_ID = "build_run_20250101_120000_00000000_abcd1234"
_JIRA_ISSUE_ID = "PROJ-42"
_JIRA_ISSUE_URL = "https://jira.example.com/PROJ-42"
_DEPLOYED_VERSION = "v1.2.3"
_DEPLOYED_ENVIRONMENT = "production"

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

_MONITORING_DEFECTS_RESPONSE = {
    "success": True,
    "defects_found": True,
    "defect_signals": [
        {
            "type": "error",
            "severity": "high",
            "description": "NullPointerException in checkout flow",
            "environment": _DEPLOYED_ENVIRONMENT,
            "source_provider": "simulated",
            "raw_data": {},
        }
    ],
}


# ── Shared fixture ────────────────────────────────────────────────────────────


@pytest.fixture()
def orchestrator_components():
    """Build all mock dependencies used by the production workflow orchestrator.

    Returns a dict so individual tests can override specific mocks without
    rebuilding the whole set.  Default monitoring response is clean (no defects).
    """
    mock_verify_service = AsyncMock()
    mock_verify_service.process_request = AsyncMock(return_value=_VERIFY_SUCCESS_RESPONSE)

    mock_monitoring_service = AsyncMock()
    mock_monitoring_service.process_request = AsyncMock(
        return_value=_MONITORING_CLEAN_RESPONSE
    )

    mock_hitl_coordinator = MagicMock()
    mock_hitl_coordinator.create_checkpoint = MagicMock(return_value="ckpt_prod_001")

    mock_admin_console_store = MagicMock()
    mock_observability_tracer = MagicMock()
    mock_observability_tracer.emit_event = MagicMock()

    return {
        "verify_service": mock_verify_service,
        "monitoring_service": mock_monitoring_service,
        "hitl_coordinator": mock_hitl_coordinator,
        "admin_console_store": mock_admin_console_store,
        "observability_tracer": mock_observability_tracer,
    }


def _build_orchestrator(
    components: dict,
    state_checkpointer: FileStateCheckpointer,
    intake_workflow_trigger=None,
) -> ProductionWorkflowOrchestrator:
    """Construct a ProductionWorkflowOrchestrator from the component dict and checkpointer."""
    return ProductionWorkflowOrchestrator(
        production_verify_service=components["verify_service"],
        monitoring_scan_service=components["monitoring_service"],
        state_checkpointer=state_checkpointer,
        hitl_coordinator=components["hitl_coordinator"],
        admin_console_store=components["admin_console_store"],
        observability_tracer=components["observability_tracer"],
        intake_workflow_trigger=intake_workflow_trigger,
    )


# ── Tests ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_interrupted_at_production_verification_on_first_run(
    orchestrator_components,
):
    """GIVEN a new production run triggered by a completed build deployment
    WHEN run_workflow is called for the first time
    THEN the workflow pauses at the production verification checkpoint with
    VERIFYING_PRODUCTION status and a non-None checkpoint_id.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID,
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
            deployed_version=_DEPLOYED_VERSION,
        )

        is_interrupted = result.is_interrupted
        actual_status = result.production_state.workflow_status
        actual_checkpoint_id = result.checkpoint_id

        assert is_interrupted is True, (
            f"Expected workflow to be interrupted at production verification "
            f"but is_interrupted={is_interrupted}"
        )
        assert actual_status == "VERIFYING_PRODUCTION", (
            f"Expected workflow_status VERIFYING_PRODUCTION but got {actual_status!r}"
        )
        assert actual_checkpoint_id is not None, (
            "Expected a non-None checkpoint_id when workflow is interrupted at verification"
        )


@pytest.mark.asyncio
async def test_resume_verified_reaches_production_complete(orchestrator_components):
    """GIVEN a workflow paused at production verification with clean monitoring
    WHEN resume_workflow is called with 'verified' and 'production_verified' context
    THEN the workflow completes on the complete_path with PRODUCTION_COMPLETE status.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        first_result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID,
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
        )

        final_result = await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input="verified",
            resume_context="production_verified",
        )

        is_workflow_complete = not final_result.is_interrupted
        actual_route = final_result.route_name
        actual_status = final_result.production_state.workflow_status
        actual_decision = final_result.production_state.verification_decision

        assert is_workflow_complete is True, (
            f"Expected workflow not interrupted after 'verified' but "
            f"is_interrupted={final_result.is_interrupted}"
        )
        assert actual_route == "complete_path", (
            f"Expected route_name 'complete_path' but got {actual_route!r}"
        )
        assert actual_status == "PRODUCTION_COMPLETE", (
            f"Expected workflow_status PRODUCTION_COMPLETE but got {actual_status!r}"
        )
        assert actual_decision == "verified", (
            f"Expected verification_decision 'verified' but got {actual_decision!r}"
        )


@pytest.mark.asyncio
async def test_resume_issue_found_still_reaches_production_complete(
    orchestrator_components,
):
    """GIVEN a workflow paused at production verification and monitoring returns clean
    WHEN resume_workflow is called with 'issue_found' and 'production_verified' context
    THEN the workflow still completes with PRODUCTION_COMPLETE and records 'issue_found'
    as the verification_decision so operators can review it.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        # Override verify response to return 'issue_found' decision.
        orchestrator_components["verify_service"].process_request = AsyncMock(
            return_value={
                "success": True,
                "decision": "issue_found",
                "production_run_id": "production_run_test",
                "jira_issue_id": _JIRA_ISSUE_ID,
                "verifier_name": "ops-team@example.com",
                "notes": "Latency spike observed on load test",
            }
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        first_result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID,
            jira_issue_id=_JIRA_ISSUE_ID,
        )

        final_result = await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input="issue_found",
            resume_context="production_verified",
        )

        is_workflow_complete = not final_result.is_interrupted
        actual_decision = final_result.production_state.verification_decision
        actual_status = final_result.production_state.workflow_status

        assert is_workflow_complete is True, (
            "Expected workflow to complete even when 'issue_found' was the decision"
        )
        assert actual_decision == "issue_found", (
            f"Expected verification_decision 'issue_found' but got {actual_decision!r}"
        )
        assert actual_status == "PRODUCTION_COMPLETE", (
            f"Expected workflow_status PRODUCTION_COMPLETE but got {actual_status!r}"
        )


@pytest.mark.asyncio
async def test_monitoring_defects_are_stored_in_production_state(
    orchestrator_components,
):
    """GIVEN a monitoring service that reports detected defects
    WHEN the workflow resumes and proceeds through monitoring
    THEN production_state.defects_detected contains the defect signal data.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        # Override monitoring to return one defect signal.
        orchestrator_components["monitoring_service"].process_request = AsyncMock(
            return_value=_MONITORING_DEFECTS_RESPONSE
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        first_result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID,
            jira_issue_id=_JIRA_ISSUE_ID,
        )

        final_result = await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input="verified",
            resume_context="production_verified",
        )

        actual_defects = final_result.production_state.defects_detected

        assert len(actual_defects) == 1, (
            f"Expected 1 defect in defects_detected but got {len(actual_defects)}"
        )
        actual_defect_type = actual_defects[0].get("type")
        assert actual_defect_type == "error", (
            f"Expected defect type 'error' but got {actual_defect_type!r}"
        )


@pytest.mark.asyncio
async def test_monitoring_scan_failure_is_recorded_inconclusive_not_clean(orchestrator_components):
    """GIVEN a monitoring scan that could not query telemetry (e.g. an App Insights 403)
    WHEN the workflow proceeds through monitoring
    THEN the run is recorded MONITORING_INCONCLUSIVE (not a false 'clean'), so a monitoring
    outage is visible to the operator instead of masquerading as a healthy deployment.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(checkpoint_directory=temporary_directory)
        # Provider could not query telemetry: no defects found, but scan_error is set.
        orchestrator_components["monitoring_service"].process_request = AsyncMock(
            return_value={
                "success": False,
                "defects_found": False,
                "defect_signals": [],
                "scan_error": "403, message='Forbidden'",
            }
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        first_result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID,
            jira_issue_id=_JIRA_ISSUE_ID,
        )
        final_result = await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input="verified",
            resume_context="production_verified",
        )

        recorded_events = [entry.get("event") for entry in final_result.production_state.audit_log]
        assert "MONITORING_INCONCLUSIVE" in recorded_events, (
            f"a failed scan must be recorded inconclusive; events={recorded_events}"
        )
        assert "MONITORING_CLEAN" not in recorded_events, (
            "a scan that could not query telemetry must NOT be recorded as clean"
        )
        assert final_result.production_state.defects_detected == []


@pytest.mark.asyncio
async def test_defect_intake_auto_spawn_calls_intake_trigger(orchestrator_components):
    """GIVEN a monitoring service that returns defects and an intake_workflow_trigger
    WHEN the workflow completes
    THEN the intake trigger is called once per defect and the run ID is recorded in
    spawned_intake_run_ids.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator_components["monitoring_service"].process_request = AsyncMock(
            return_value=_MONITORING_DEFECTS_RESPONSE
        )
        mock_intake_trigger = AsyncMock(return_value="intake_run_spawned_001")
        orchestrator = _build_orchestrator(
            orchestrator_components, state_checkpointer, intake_workflow_trigger=mock_intake_trigger
        )

        first_result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID,
            jira_issue_id=_JIRA_ISSUE_ID,
        )
        final_result = await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input="verified",
            resume_context="production_verified",
        )

        is_trigger_called = mock_intake_trigger.called
        actual_spawned_ids = final_result.production_state.spawned_intake_run_ids

        assert is_trigger_called is True, (
            "Expected intake_workflow_trigger to have been called for the detected defect"
        )
        assert "intake_run_spawned_001" in actual_spawned_ids, (
            f"Expected 'intake_run_spawned_001' in spawned_intake_run_ids but got {actual_spawned_ids}"
        )


@pytest.mark.asyncio
async def test_duplicate_defect_signals_spawn_only_one_bugfix(orchestrator_components):
    """GIVEN a monitoring scan that returns many identical defect signals (one per failed-request row)
    WHEN the workflow auto-spawns bug-fix intakes
    THEN the signals collapse to one distinct defect and exactly one bug-fix intake is spawned
    (a single recurring fault must not create dozens of identical bug-fix runs).
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(checkpoint_directory=temporary_directory)
        identical_signal = {
            "type": "failed_request",
            "severity": "medium",
            "description": "GET /hello failed with 500",
            "environment": "production",
            "source_provider": "azure_app_insights",
            "raw_data": {},
        }
        orchestrator_components["monitoring_service"].process_request = AsyncMock(
            return_value={
                "success": True,
                "defects_found": True,
                "defect_signals": [dict(identical_signal) for _ in range(50)],
            }
        )
        mock_intake_trigger = AsyncMock(return_value="bugfix_run_001")
        orchestrator = _build_orchestrator(
            orchestrator_components, state_checkpointer, intake_workflow_trigger=mock_intake_trigger
        )

        first_result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID,
            jira_issue_id=_JIRA_ISSUE_ID,
        )
        final_result = await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input="verified",
            resume_context="production_verified",
        )

        assert len(final_result.production_state.defects_detected) == 1, (
            "50 identical signals should collapse to 1 distinct defect; got "
            f"{len(final_result.production_state.defects_detected)}"
        )
        assert mock_intake_trigger.call_count == 1, (
            f"one distinct defect must spawn exactly one bug-fix intake; got {mock_intake_trigger.call_count}"
        )
        assert final_result.production_state.spawned_intake_run_ids == ["bugfix_run_001"]


@pytest.mark.asyncio
async def test_no_auto_spawn_when_intake_trigger_is_none(orchestrator_components):
    """GIVEN a monitoring service that returns defects but no intake_workflow_trigger
    WHEN the workflow completes
    THEN spawned_intake_run_ids remains empty and the workflow still reaches
    PRODUCTION_COMPLETE without error.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator_components["monitoring_service"].process_request = AsyncMock(
            return_value=_MONITORING_DEFECTS_RESPONSE
        )
        # intake_workflow_trigger=None (the default).
        orchestrator = _build_orchestrator(
            orchestrator_components, state_checkpointer, intake_workflow_trigger=None
        )

        first_result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID,
            jira_issue_id=_JIRA_ISSUE_ID,
        )
        final_result = await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input="verified",
            resume_context="production_verified",
        )

        actual_spawned_ids = final_result.production_state.spawned_intake_run_ids
        actual_status = final_result.production_state.workflow_status

        assert actual_spawned_ids == [], (
            f"Expected empty spawned_intake_run_ids when no trigger configured "
            f"but got {actual_spawned_ids}"
        )
        assert actual_status == "PRODUCTION_COMPLETE", (
            f"Expected PRODUCTION_COMPLETE without trigger but got {actual_status!r}"
        )


@pytest.mark.asyncio
async def test_enhancement_signals_recorded_when_defects_found(orchestrator_components):
    """GIVEN a monitoring service that returns detected defects
    WHEN the workflow proceeds through the analytics_signal node
    THEN production_state.enhancement_signals is non-empty and each signal
    includes a 'source_defect' reference to the originating defect.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator_components["monitoring_service"].process_request = AsyncMock(
            return_value=_MONITORING_DEFECTS_RESPONSE
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        first_result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID,
            jira_issue_id=_JIRA_ISSUE_ID,
        )
        final_result = await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input="verified",
            resume_context="production_verified",
        )

        actual_enhancement_signals = final_result.production_state.enhancement_signals

        assert len(actual_enhancement_signals) >= 1, (
            f"Expected at least 1 enhancement signal when defects found "
            f"but got {len(actual_enhancement_signals)}"
        )
        first_signal = actual_enhancement_signals[0]
        has_source_defect = "source_defect" in first_signal
        assert has_source_defect is True, (
            f"Expected 'source_defect' key in enhancement signal but got keys: "
            f"{list(first_signal.keys())}"
        )


@pytest.mark.asyncio
async def test_state_is_persisted_to_store_at_hitl_pause(orchestrator_components):
    """GIVEN a new production workflow run
    WHEN run_workflow is called and the workflow pauses at the verification checkpoint
    THEN admin_console_store.upsert_production_run is called at least once so the
    admin console can display the paused run in the live timeline.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID,
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
        )

        upsert_call_count = (
            orchestrator_components["admin_console_store"].upsert_production_run.call_count
        )

        assert upsert_call_count >= 1, (
            f"Expected upsert_production_run called at least once at the HITL pause "
            f"but call_count={upsert_call_count}"
        )


# ── B2: monitoring scan retry for late-ingesting telemetry ─────────────────────


def _build_orchestrator_with_retry(
    components: dict,
    state_checkpointer: FileStateCheckpointer,
    *,
    max_attempts: int,
    retry_delay_seconds: float,
    sleep_function,
) -> ProductionWorkflowOrchestrator:
    """Construct an orchestrator with monitoring-scan retry enabled (B2)."""
    from admin_console_models import ProductionWorkflowConfig

    return ProductionWorkflowOrchestrator(
        production_verify_service=components["verify_service"],
        monitoring_scan_service=components["monitoring_service"],
        state_checkpointer=state_checkpointer,
        hitl_coordinator=components["hitl_coordinator"],
        admin_console_store=components["admin_console_store"],
        observability_tracer=components["observability_tracer"],
        production_config=ProductionWorkflowConfig(
            monitoring_scan_max_attempts=max_attempts,
            monitoring_scan_retry_delay_seconds=retry_delay_seconds,
        ),
        sleep_function=sleep_function,
    )


@pytest.mark.asyncio
async def test_monitoring_scan_retries_while_clean_then_detects_late_defect(orchestrator_components):
    """GIVEN App Insights returns clean on the first scan but defects on the second (ingest lag)
    WHEN monitoring runs with retry enabled
    THEN the orchestrator waits the retry delay, re-scans, and records the late-ingesting defect.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(checkpoint_directory=temporary_directory)
        orchestrator_components["monitoring_service"].process_request = AsyncMock(
            side_effect=[_MONITORING_CLEAN_RESPONSE, _MONITORING_DEFECTS_RESPONSE]
        )
        slept: list[float] = []

        async def _fake_sleep(seconds: float) -> None:
            slept.append(seconds)

        orchestrator = _build_orchestrator_with_retry(
            orchestrator_components,
            state_checkpointer,
            max_attempts=2,
            retry_delay_seconds=30.0,
            sleep_function=_fake_sleep,
        )

        first_result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID, jira_issue_id=_JIRA_ISSUE_ID
        )
        final_result = await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input="verified",
            resume_context="production_verified",
        )

        assert orchestrator_components["monitoring_service"].process_request.call_count == 2, (
            "a clean first scan must trigger exactly one re-scan when max_attempts=2"
        )
        assert slept == [30.0], "the configured retry delay must be awaited once between scans"
        descriptions = [d.get("description") for d in final_result.production_state.defects_detected]
        assert any("NullPointerException" in (d or "") for d in descriptions), (
            f"the late-ingesting defect must be detected on the retry; got {descriptions}"
        )


@pytest.mark.asyncio
async def test_monitoring_scan_does_not_retry_when_first_scan_finds_defects(orchestrator_components):
    """A confirmed defect on the first scan must short-circuit retrying (no wasted delay)."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(checkpoint_directory=temporary_directory)
        orchestrator_components["monitoring_service"].process_request = AsyncMock(
            return_value=_MONITORING_DEFECTS_RESPONSE
        )
        slept: list[float] = []

        async def _fake_sleep(seconds: float) -> None:
            slept.append(seconds)

        orchestrator = _build_orchestrator_with_retry(
            orchestrator_components,
            state_checkpointer,
            max_attempts=3,
            retry_delay_seconds=30.0,
            sleep_function=_fake_sleep,
        )

        first_result = await orchestrator.run_workflow(
            build_run_id=_BUILD_RUN_ID, jira_issue_id=_JIRA_ISSUE_ID
        )
        await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input="verified",
            resume_context="production_verified",
        )

        assert orchestrator_components["monitoring_service"].process_request.call_count == 1, (
            "defects on the first scan must not trigger additional scans"
        )
        assert slept == [], "no retry delay should be awaited when the first scan is decisive"
