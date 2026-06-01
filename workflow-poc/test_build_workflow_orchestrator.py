"""
Tests for the BuildWorkflowOrchestrator — TDD RED phase.

These tests define the expected behaviour of the AI-Augmented Build Workflow:
developer assignment, AI planning, HITL pauses at developer tracking and PR
review, merge/reject routing, stop-event recording, and error handling.

All tests MUST FAIL on first run because build_workflow_orchestrator.py does
not exist yet (RED state). Once the module is created and all tests pass the
phase transitions to GREEN.
"""

from __future__ import annotations

import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest

from build_workflow_orchestrator import (
    BuildWorkflowExecutionResult,
    BuildWorkflowOrchestrator,
    BuildGraphState,
    should_deploy_with_introduced_bug,
)
from hello_world_aca_deployment import ACADeploymentResult
from langgraph_orchestrator import FileStateCheckpointer


# ── Module-level helpers ──────────────────────────────────────────────────────

_JIRA_ISSUE_ID = "PROJ-1"
_JIRA_ISSUE_URL = "https://jira.example.com/PROJ-1"
_INTAKE_TICKET_ID = "SNow-001"
_JIRA_CONTENT = {"summary": "Test feature", "description": "Build it"}

_ASSIGNMENT_SUCCESS_RESPONSE = {
    "success": True,
    "assigned_developer": "alice@example.com",
    "assignment_mode": "fixed",
}

_PLANNING_SUCCESS_RESPONSE = {
    "success": True,
    "implementation_plan": {
        "summary": "Test plan",
        "approach": "TDD",
        "task_breakdown": ["Step 1"],
        "technical_notes": ["Note 1"],
        "suggested_test_cases": ["Test 1"],
    },
}


# ── Shared fixture ────────────────────────────────────────────────────────────


@pytest.fixture()
def orchestrator_components():
    """Build all mock dependencies used by the build workflow orchestrator.

    Returns a dict so individual tests can override specific mocks without
    rebuilding the whole set.
    """
    mock_assignment_service = AsyncMock()
    mock_assignment_service.process_request = AsyncMock(
        return_value=_ASSIGNMENT_SUCCESS_RESPONSE
    )

    mock_planning_service = AsyncMock()
    mock_planning_service.process_request = AsyncMock(
        return_value=_PLANNING_SUCCESS_RESPONSE
    )

    mock_hitl_coordinator = MagicMock()
    mock_hitl_coordinator.create_checkpoint = MagicMock(return_value="ckpt_test_001")

    mock_admin_console_store = MagicMock()
    mock_observability_tracer = MagicMock()
    mock_observability_tracer.emit_event = MagicMock()

    return {
        "assignment_service": mock_assignment_service,
        "planning_service": mock_planning_service,
        "hitl_coordinator": mock_hitl_coordinator,
        "admin_console_store": mock_admin_console_store,
        "observability_tracer": mock_observability_tracer,
    }


def _build_orchestrator(
    components: dict,
    state_checkpointer: FileStateCheckpointer,
) -> BuildWorkflowOrchestrator:
    """Construct a BuildWorkflowOrchestrator from the component dict and checkpointer."""
    return BuildWorkflowOrchestrator(
        assignment_service=components["assignment_service"],
        planning_service=components["planning_service"],
        state_checkpointer=state_checkpointer,
        hitl_coordinator=components["hitl_coordinator"],
        admin_console_store=components["admin_console_store"],
        observability_tracer=components["observability_tracer"],
    )


# ── Tests ─────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_interrupted_at_dev_tracking_on_first_run(orchestrator_components):
    """GIVEN a new build run with valid Jira content
    WHEN run_workflow is called for the first time
    THEN the workflow pauses at the developer tracking checkpoint with WAITING_DEV status.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        result = await orchestrator.run_workflow(
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
            jira_content=_JIRA_CONTENT,
            intake_ticket_id=_INTAKE_TICKET_ID,
        )

        is_interrupted = result.is_interrupted
        actual_status = result.build_state.workflow_status
        actual_checkpoint_id = result.checkpoint_id

        assert is_interrupted is True, (
            f"Expected workflow to be interrupted at dev tracking but is_interrupted={is_interrupted}"
        )
        assert actual_status == "WAITING_DEV", (
            f"Expected workflow_status WAITING_DEV but got {actual_status!r}"
        )
        assert actual_checkpoint_id is not None, (
            "Expected a non-None checkpoint_id when workflow is interrupted"
        )


@pytest.mark.asyncio
async def test_resume_dev_submits_pr_advances_to_pr_review(orchestrator_components):
    """GIVEN a workflow interrupted at the developer tracking pause
    WHEN resume_workflow is called with a PR URL and dev_submitted_pr context
    THEN the workflow records the PR URL and pauses at the PR review checkpoint.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        first_result = await orchestrator.run_workflow(
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
            jira_content=_JIRA_CONTENT,
            intake_ticket_id=_INTAKE_TICKET_ID,
        )

        pr_url = "https://github.com/example/repo/pull/42"
        resumed_result = await orchestrator.resume_workflow(
            run_id=first_result.run_id,
            responder_input=pr_url,
            resume_context="dev_submitted_pr",
        )

        is_interrupted_at_pr_review = resumed_result.is_interrupted
        actual_pr_url = resumed_result.build_state.pr_url
        actual_status = resumed_result.build_state.workflow_status

        assert is_interrupted_at_pr_review is True, (
            f"Expected workflow to be interrupted at PR review but is_interrupted={is_interrupted_at_pr_review}"
        )
        assert actual_pr_url == pr_url, (
            f"Expected pr_url {pr_url!r} but got {actual_pr_url!r}"
        )
        assert actual_status == "WAITING_PR_REVIEW", (
            f"Expected workflow_status WAITING_PR_REVIEW but got {actual_status!r}"
        )


@pytest.mark.asyncio
async def test_full_happy_path_approve_reaches_deploying(orchestrator_components):
    """GIVEN a workflow that passes through assignment, planning, dev tracking, and PR review
    WHEN the PR review decision is 'approve'
    THEN the workflow completes on the merge path with DEPLOYING status and the approval recorded.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        initial_result = await orchestrator.run_workflow(
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
            jira_content=_JIRA_CONTENT,
            intake_ticket_id=_INTAKE_TICKET_ID,
        )

        pr_result = await orchestrator.resume_workflow(
            run_id=initial_result.run_id,
            responder_input="https://github.com/example/repo/pull/42",
            resume_context="dev_submitted_pr",
        )

        final_result = await orchestrator.resume_workflow(
            run_id=pr_result.run_id,
            responder_input="approve",
            resume_context="pr_review_decision",
        )

        is_workflow_complete = not final_result.is_interrupted
        actual_route = final_result.route_name
        actual_status = final_result.build_state.workflow_status
        actual_decision = final_result.build_state.pr_review_decision

        assert is_workflow_complete is True, (
            f"Expected workflow not interrupted after approve but is_interrupted={final_result.is_interrupted}"
        )
        assert actual_route == "merge_path", (
            f"Expected route_name 'merge_path' but got {actual_route!r}"
        )
        assert actual_status == "DEPLOYING", (
            f"Expected workflow_status DEPLOYING but got {actual_status!r}"
        )
        assert actual_decision == "approve", (
            f"Expected pr_review_decision 'approve' but got {actual_decision!r}"
        )


@pytest.mark.asyncio
async def test_pr_rejected_code_loops_back_to_dev_tracking(orchestrator_components):
    """GIVEN a workflow paused at PR review
    WHEN the PR review decision is 'reject_code'
    THEN the workflow loops back to WAITING_DEV so the developer can resubmit.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        initial_result = await orchestrator.run_workflow(
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
            jira_content=_JIRA_CONTENT,
            intake_ticket_id=_INTAKE_TICKET_ID,
        )

        pr_result = await orchestrator.resume_workflow(
            run_id=initial_result.run_id,
            responder_input="https://github.com/example/repo/pull/42",
            resume_context="dev_submitted_pr",
        )

        reject_code_result = await orchestrator.resume_workflow(
            run_id=pr_result.run_id,
            responder_input="reject_code",
            resume_context="pr_review_decision",
        )

        is_still_interrupted = reject_code_result.is_interrupted
        actual_status = reject_code_result.build_state.workflow_status
        actual_decision = reject_code_result.build_state.pr_review_decision

        assert is_still_interrupted is True, (
            f"Expected workflow to be re-interrupted after reject_code but is_interrupted={is_still_interrupted}"
        )
        assert actual_status == "WAITING_DEV", (
            f"Expected workflow_status WAITING_DEV after reject_code loop but got {actual_status!r}"
        )
        assert actual_decision == "reject_code", (
            f"Expected pr_review_decision 'reject_code' but got {actual_decision!r}"
        )


@pytest.mark.asyncio
async def test_pr_rejected_requirements_records_stop_event_and_errors(
    orchestrator_components,
):
    """GIVEN a workflow paused at PR review
    WHEN the PR review decision is 'reject_requirements'
    THEN the workflow emits a stop event with stop_reason='requirements_unclear'
    and the payload includes both the intake_ticket_id and jira_issue_id.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        initial_result = await orchestrator.run_workflow(
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
            jira_content=_JIRA_CONTENT,
            intake_ticket_id=_INTAKE_TICKET_ID,
        )

        pr_result = await orchestrator.resume_workflow(
            run_id=initial_result.run_id,
            responder_input="https://github.com/example/repo/pull/42",
            resume_context="dev_submitted_pr",
        )

        reject_requirements_result = await orchestrator.resume_workflow(
            run_id=pr_result.run_id,
            responder_input="reject_requirements",
            resume_context="pr_review_decision",
        )

        actual_route = reject_requirements_result.route_name
        is_stop_event_recorded = (
            orchestrator_components["admin_console_store"].record_stop_event.called
        )

        assert actual_route == "reject_requirements_path", (
            f"Expected route_name 'reject_requirements_path' but got {actual_route!r}"
        )
        assert is_stop_event_recorded is True, (
            "Expected admin_console_store.record_stop_event to have been called"
        )

        call_args = (
            orchestrator_components["admin_console_store"]
            .record_stop_event
            .call_args
        )
        stop_event_argument = call_args[0][0] if call_args[0] else call_args[1].get("stop_event")
        actual_stop_reason = stop_event_argument.stop_reason
        actual_payload = stop_event_argument.payload

        assert actual_stop_reason == "requirements_unclear", (
            f"Expected stop_reason 'requirements_unclear' but got {actual_stop_reason!r}"
        )
        assert _INTAKE_TICKET_ID in str(actual_payload), (
            f"Expected intake_ticket_id {_INTAKE_TICKET_ID!r} in stop_event payload but got {actual_payload}"
        )
        assert _JIRA_ISSUE_ID in str(actual_payload), (
            f"Expected jira_issue_id {_JIRA_ISSUE_ID!r} in stop_event payload but got {actual_payload}"
        )


@pytest.mark.asyncio
async def test_error_handling_when_assignment_service_fails(orchestrator_components):
    """GIVEN an assignment service that returns a failure response
    WHEN run_workflow is called
    THEN the workflow routes to error_path with ERROR status and is not interrupted.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator_components["assignment_service"].process_request = AsyncMock(
            return_value={"success": False, "error_message": "No developers available"}
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        result = await orchestrator.run_workflow(
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
            jira_content=_JIRA_CONTENT,
            intake_ticket_id=_INTAKE_TICKET_ID,
        )

        actual_route = result.route_name
        actual_status = result.build_state.workflow_status
        is_interrupted = result.is_interrupted

        assert actual_route == "error_path", (
            f"Expected route_name 'error_path' after assignment failure but got {actual_route!r}"
        )
        assert actual_status == "ERROR", (
            f"Expected workflow_status ERROR after assignment failure but got {actual_status!r}"
        )
        assert is_interrupted is False, (
            f"Expected is_interrupted False on error path but got {is_interrupted}"
        )


@pytest.mark.asyncio
async def test_planning_service_failure_falls_back_and_continues(
    orchestrator_components,
):
    """GIVEN a planning service that returns a failure response
    WHEN run_workflow is called
    THEN the workflow uses a fallback plan and still reaches the developer tracking pause.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator_components["planning_service"].process_request = AsyncMock(
            return_value={"success": False, "error_message": "LLM unavailable"}
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        result = await orchestrator.run_workflow(
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
            jira_content=_JIRA_CONTENT,
            intake_ticket_id=_INTAKE_TICKET_ID,
        )

        is_interrupted_at_dev_tracking = result.is_interrupted
        actual_status = result.build_state.workflow_status

        assert is_interrupted_at_dev_tracking is True, (
            f"Expected workflow to reach dev tracking pause after planning fallback "
            f"but is_interrupted={is_interrupted_at_dev_tracking}"
        )
        assert actual_status == "WAITING_DEV", (
            f"Expected workflow_status WAITING_DEV after planning fallback but got {actual_status!r}"
        )


@pytest.mark.asyncio
async def test_state_is_persisted_to_store_at_both_hitl_pauses(
    orchestrator_components,
):
    """GIVEN a build workflow progressing through two HITL checkpoints
    WHEN the workflow pauses at developer tracking and then at PR review
    THEN admin_console_store.upsert_build_run is called at least once per pause.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(
            checkpoint_directory=temporary_directory
        )
        orchestrator = _build_orchestrator(orchestrator_components, state_checkpointer)

        dev_pause_result = await orchestrator.run_workflow(
            jira_issue_id=_JIRA_ISSUE_ID,
            jira_issue_url=_JIRA_ISSUE_URL,
            jira_content=_JIRA_CONTENT,
            intake_ticket_id=_INTAKE_TICKET_ID,
        )

        upsert_count_after_dev_pause = (
            orchestrator_components["admin_console_store"].upsert_build_run.call_count
        )
        assert upsert_count_after_dev_pause >= 1, (
            f"Expected upsert_build_run called at least once after dev pause "
            f"but call_count={upsert_count_after_dev_pause}"
        )

        await orchestrator.resume_workflow(
            run_id=dev_pause_result.run_id,
            responder_input="https://github.com/example/repo/pull/42",
            resume_context="dev_submitted_pr",
        )

        upsert_count_after_pr_pause = (
            orchestrator_components["admin_console_store"].upsert_build_run.call_count
        )
        assert upsert_count_after_pr_pause >= 2, (
            f"Expected upsert_build_run called at least twice (once per HITL pause) "
            f"but call_count={upsert_count_after_pr_pause}"
        )


# ── Genuine-defect deploy decision (the real-App-Insights production loop) ──────


def test_should_deploy_with_bug_is_false_when_demo_gate_disabled():
    # Normal operation: never deliberately ship a defect, regardless of build identity.
    assert should_deploy_with_introduced_bug("PROJ-1", "SNow-001", is_demo_defect_enabled=False) is False


def test_should_deploy_with_bug_is_true_for_initial_build_when_gate_enabled():
    # The initial feature build genuinely ships the missing-'!' defect so production
    # monitoring (real App Insights failed_request) has something to detect.
    assert should_deploy_with_introduced_bug("PROJ-1", "SNow-001", is_demo_defect_enabled=True) is True


def test_should_deploy_with_bug_is_false_for_auto_spawned_bug_fix_build():
    # Bug-fix builds carry synthetic DEFECT-/AUTO-DEFECT ids and must deploy the FIX so the
    # failed_request clears and the production run completes cleanly.
    assert should_deploy_with_introduced_bug("DEFECT-ERROR-AB12", "AUTO-DEFECT-AB12", is_demo_defect_enabled=True) is False
    assert should_deploy_with_introduced_bug("PROJ-9", "AUTO-DEFECT-CD34", is_demo_defect_enabled=True) is False


def _build_orchestrator_with_deploy(
    components: dict,
    state_checkpointer: FileStateCheckpointer,
    aca_deployment_service,
    is_demo_defect_enabled: bool,
) -> BuildWorkflowOrchestrator:
    """Construct an orchestrator wired with an ACA deployment service and the demo gate."""
    return BuildWorkflowOrchestrator(
        assignment_service=components["assignment_service"],
        planning_service=components["planning_service"],
        state_checkpointer=state_checkpointer,
        hitl_coordinator=components["hitl_coordinator"],
        admin_console_store=components["admin_console_store"],
        observability_tracer=components["observability_tracer"],
        aca_deployment_service=aca_deployment_service,
        is_demo_defect_enabled=is_demo_defect_enabled,
    )


async def _drive_to_deploy(orchestrator, jira_issue_id: str, intake_ticket_id: str) -> None:
    """Run a build all the way through both HITL gates to the merge/deploy node."""
    initial_result = await orchestrator.run_workflow(
        jira_issue_id=jira_issue_id,
        jira_issue_url=_JIRA_ISSUE_URL,
        jira_content=_JIRA_CONTENT,
        intake_ticket_id=intake_ticket_id,
    )
    pr_result = await orchestrator.resume_workflow(
        run_id=initial_result.run_id,
        responder_input="https://github.com/example/repo/pull/42",
        resume_context="dev_submitted_pr",
    )
    await orchestrator.resume_workflow(
        run_id=pr_result.run_id,
        responder_input="approve",
        resume_context="pr_review_decision",
    )


@pytest.mark.asyncio
async def test_initial_build_deploys_buggy_app_when_demo_gate_enabled(orchestrator_components):
    """GIVEN the demo defect gate is enabled and this is an initial feature build
    WHEN the build reaches the merge/deploy node
    THEN the ACA deployment service is asked to deploy the BUGGY app (introduce_bug=True)."""
    mock_aca_service = MagicMock()
    mock_aca_service.deploy = MagicMock(
        return_value=ACADeploymentResult(success=True, app_url="https://hello/hello", introduce_bug=True)
    )
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(checkpoint_directory=temporary_directory)
        orchestrator = _build_orchestrator_with_deploy(
            orchestrator_components, state_checkpointer, mock_aca_service, is_demo_defect_enabled=True
        )
        await _drive_to_deploy(orchestrator, _JIRA_ISSUE_ID, _INTAKE_TICKET_ID)

    mock_aca_service.deploy.assert_called_once_with(introduce_bug=True)


@pytest.mark.asyncio
async def test_bug_fix_build_deploys_clean_app_even_when_demo_gate_enabled(orchestrator_components):
    """GIVEN the demo defect gate is enabled but this is an auto-spawned bug-fix build
    WHEN the build reaches the merge/deploy node
    THEN the ACA deployment service is asked to deploy the CLEAN app (introduce_bug=False)."""
    mock_aca_service = MagicMock()
    mock_aca_service.deploy = MagicMock(
        return_value=ACADeploymentResult(success=True, app_url="https://hello/hello", introduce_bug=False)
    )
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(checkpoint_directory=temporary_directory)
        orchestrator = _build_orchestrator_with_deploy(
            orchestrator_components, state_checkpointer, mock_aca_service, is_demo_defect_enabled=True
        )
        await _drive_to_deploy(orchestrator, "DEFECT-ERROR-AB12", "AUTO-DEFECT-AB12")

    mock_aca_service.deploy.assert_called_once_with(introduce_bug=False)


@pytest.mark.asyncio
async def test_deploy_is_clean_when_demo_gate_disabled(orchestrator_components):
    """GIVEN the demo defect gate is disabled (normal operation)
    WHEN any build reaches the merge/deploy node
    THEN the ACA deployment service is asked to deploy the CLEAN app (introduce_bug=False)."""
    mock_aca_service = MagicMock()
    mock_aca_service.deploy = MagicMock(
        return_value=ACADeploymentResult(success=True, app_url="https://hello/hello", introduce_bug=False)
    )
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(checkpoint_directory=temporary_directory)
        orchestrator = _build_orchestrator_with_deploy(
            orchestrator_components, state_checkpointer, mock_aca_service, is_demo_defect_enabled=False
        )
        await _drive_to_deploy(orchestrator, _JIRA_ISSUE_ID, _INTAKE_TICKET_ID)

    mock_aca_service.deploy.assert_called_once_with(introduce_bug=False)
