"""
Tests for native LangGraph HITL in the build workflow — interrupt() + Command(resume) — Phase 6.

The build graph adopts the same LangGraph-native state management the intake graph already uses:
the compiled graph is wired with a checkpointer, every run is scoped by ``thread_id == build_run_id``,
the two HITL pauses (developer tracking → WAITING_DEV and PR review → WAITING_PR_REVIEW) suspend the
graph via the dynamic ``interrupt()`` primitive, and a paused run resumes with ``Command(resume=…)``
from the exact interrupt — NOT by re-invoking the whole graph from the top.

The headline acceptance criterion (plan §8): resume continues *from the interrupt node*, proven here
by asserting the assignment and planning services run exactly once across pause → resume → resume.

These tests MUST FAIL initially (RED): the native interrupt/resume path does not exist on the build
orchestrator yet (no ``workflow_checkpointer`` parameter, no checkpointer-compiled graph).
"""

from __future__ import annotations

import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest

from build_workflow_orchestrator import BuildWorkflowOrchestrator
from checkpointer_factory import build_checkpointer
from langgraph_orchestrator import FileStateCheckpointer

# ── Shared fixtures ─────────────────────────────────────────────────────────────

_JIRA_ISSUE_ID = "PROJ-1"
_JIRA_ISSUE_URL = "https://jira.example.com/PROJ-1"
_INTAKE_TICKET_ID = "SNow-001"
_JIRA_CONTENT = {"summary": "Test feature", "description": "Build it"}
_PR_URL = "https://github.com/example/repo/pull/42"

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


def _build_services() -> dict:
    """Return fresh AsyncMock assignment + planning services with call-count tracking."""
    assignment_service = AsyncMock()
    assignment_service.process_request = AsyncMock(return_value=_ASSIGNMENT_SUCCESS_RESPONSE)
    planning_service = AsyncMock()
    planning_service.process_request = AsyncMock(return_value=_PLANNING_SUCCESS_RESPONSE)
    return {"assignment_service": assignment_service, "planning_service": planning_service}


def _build_orchestrator(services: dict, saver, admin_console_store=None) -> BuildWorkflowOrchestrator:
    """Construct a checkpointer-wired BuildWorkflowOrchestrator (no hitl_coordinator → unique ids)."""
    return BuildWorkflowOrchestrator(
        assignment_service=services["assignment_service"],
        planning_service=services["planning_service"],
        state_checkpointer=FileStateCheckpointer(checkpoint_directory=tempfile.gettempdir()),
        admin_console_store=admin_console_store,
        workflow_checkpointer=saver,
    )


# ── Tests ───────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_native_pause_suspends_at_dev_tracking():
    """A new build run pauses natively at developer tracking: interrupted, WAITING_DEV, a checkpoint
    id, and the graph thread (thread_id == build_run_id) is genuinely suspended (not flag-paused)."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_build.sqlite3"
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services()
            orchestrator = _build_orchestrator(services, saver)

            result = await orchestrator.run_workflow(
                jira_issue_id=_JIRA_ISSUE_ID,
                jira_issue_url=_JIRA_ISSUE_URL,
                jira_content=_JIRA_CONTENT,
                intake_ticket_id=_INTAKE_TICKET_ID,
            )

            assert result.is_interrupted is True
            assert result.checkpoint_id
            assert result.build_state.workflow_status == "WAITING_DEV"

            # Genuinely suspended at the pause node (native interrupt), keyed by build_run_id.
            thread_config = {"configurable": {"thread_id": result.run_id}}
            snapshot = await orchestrator._compiled_graph.aget_state(thread_config)
            assert snapshot.next  # non-empty => suspended, not completed at END


@pytest.mark.asyncio
async def test_native_resume_dev_pr_continues_from_interrupt_assignment_runs_once():
    """THE acceptance criterion: resuming with the PR URL continues from the dev-tracking interrupt
    (advancing to PR review), and assignment + planning each ran exactly once — never replayed."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_build.sqlite3"
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services()
            orchestrator = _build_orchestrator(services, saver)

            paused = await orchestrator.run_workflow(
                jira_issue_id=_JIRA_ISSUE_ID,
                jira_issue_url=_JIRA_ISSUE_URL,
                jira_content=_JIRA_CONTENT,
                intake_ticket_id=_INTAKE_TICKET_ID,
            )
            assert paused.is_interrupted is True
            assert services["assignment_service"].process_request.call_count == 1
            assert services["planning_service"].process_request.call_count == 1

            resumed = await orchestrator.resume_workflow(
                run_id=paused.run_id,
                responder_input=_PR_URL,
                resume_context="dev_submitted_pr",
            )

            assert resumed.is_interrupted is True
            assert resumed.build_state.workflow_status == "WAITING_PR_REVIEW"
            assert resumed.build_state.pr_url == _PR_URL
            # Neither service re-ran on resume — execution continued from the interrupt, not the top.
            assert services["assignment_service"].process_request.call_count == 1
            assert services["planning_service"].process_request.call_count == 1


@pytest.mark.asyncio
async def test_native_full_happy_path_approve_reaches_deploying():
    """run → resume(PR) → resume(approve) completes on the merge path with DEPLOYING, and the
    assignment service still ran exactly once across all three invocations of the same thread."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_build.sqlite3"
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services()
            orchestrator = _build_orchestrator(services, saver)

            initial = await orchestrator.run_workflow(
                jira_issue_id=_JIRA_ISSUE_ID,
                jira_issue_url=_JIRA_ISSUE_URL,
                jira_content=_JIRA_CONTENT,
                intake_ticket_id=_INTAKE_TICKET_ID,
            )
            pr_result = await orchestrator.resume_workflow(
                run_id=initial.run_id, responder_input=_PR_URL, resume_context="dev_submitted_pr"
            )
            final = await orchestrator.resume_workflow(
                run_id=pr_result.run_id, responder_input="approve", resume_context="pr_review_decision"
            )

            assert final.is_interrupted is False
            assert final.route_name == "merge_path"
            assert final.build_state.workflow_status == "DEPLOYING"
            assert final.build_state.pr_review_decision == "approve"
            assert services["assignment_service"].process_request.call_count == 1
            # The same thread is now complete (no longer suspended).
            thread_config = {"configurable": {"thread_id": final.run_id}}
            assert not (await orchestrator._compiled_graph.aget_state(thread_config)).next


@pytest.mark.asyncio
async def test_native_reject_code_loops_back_to_dev_tracking_with_fresh_checkpoint():
    """reject_code resumes from the PR-review interrupt and loops back to a *new* dev-tracking pause
    (WAITING_DEV) with a distinct checkpoint id — the native analogue of the intake clarify loop."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_build.sqlite3"
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services()
            orchestrator = _build_orchestrator(services, saver)

            initial = await orchestrator.run_workflow(
                jira_issue_id=_JIRA_ISSUE_ID,
                jira_issue_url=_JIRA_ISSUE_URL,
                jira_content=_JIRA_CONTENT,
                intake_ticket_id=_INTAKE_TICKET_ID,
            )
            pr_result = await orchestrator.resume_workflow(
                run_id=initial.run_id, responder_input=_PR_URL, resume_context="dev_submitted_pr"
            )
            rejected = await orchestrator.resume_workflow(
                run_id=pr_result.run_id, responder_input="reject_code", resume_context="pr_review_decision"
            )

            assert rejected.is_interrupted is True
            assert rejected.build_state.workflow_status == "WAITING_DEV"
            assert rejected.build_state.pr_review_decision == "reject_code"
            assert rejected.checkpoint_id != pr_result.checkpoint_id  # a fresh review-queue item
            assert services["assignment_service"].process_request.call_count == 1


@pytest.mark.asyncio
async def test_native_reject_requirements_records_stop_event():
    """reject_requirements resumes from PR review and terminates on reject_requirements_path,
    recording a stop event for PO follow-up."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_build.sqlite3"
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services()
            admin_console_store = MagicMock()
            orchestrator = _build_orchestrator(services, saver, admin_console_store=admin_console_store)

            initial = await orchestrator.run_workflow(
                jira_issue_id=_JIRA_ISSUE_ID,
                jira_issue_url=_JIRA_ISSUE_URL,
                jira_content=_JIRA_CONTENT,
                intake_ticket_id=_INTAKE_TICKET_ID,
            )
            pr_result = await orchestrator.resume_workflow(
                run_id=initial.run_id, responder_input=_PR_URL, resume_context="dev_submitted_pr"
            )
            rejected = await orchestrator.resume_workflow(
                run_id=pr_result.run_id,
                responder_input="reject_requirements",
                resume_context="pr_review_decision",
            )

            assert rejected.is_interrupted is False
            assert rejected.route_name == "reject_requirements_path"
            assert admin_console_store.record_stop_event.called is True


@pytest.mark.asyncio
async def test_native_resume_survives_process_restart_via_durable_checkpointer():
    """Plan §8 — a mid-run restart resumes from the last checkpoint. Run to the dev-tracking pause
    with one saver/orchestrator, then DROP both (simulating a process restart) and reopen a fresh
    checkpointer against the same on-disk database; a brand-new orchestrator resumes the suspended
    thread to completion — proving the suspended state is durable, not in-process."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/lg_build.sqlite3"

        # First "process": run to the dev-tracking pause, then let the saver context close.
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_services()
            orchestrator = _build_orchestrator(services, saver)
            paused = await orchestrator.run_workflow(
                jira_issue_id=_JIRA_ISSUE_ID,
                jira_issue_url=_JIRA_ISSUE_URL,
                jira_content=_JIRA_CONTENT,
                intake_ticket_id=_INTAKE_TICKET_ID,
            )
            assert paused.is_interrupted is True
            run_id = paused.run_id

        # Second "process": a brand-new saver (new connection to the same DB file) + new orchestrator
        # with fresh mock services — none of the in-memory state from the first process survives.
        async with build_checkpointer(backend="sqlite", database_path=database_path) as reopened_saver:
            fresh_services = _build_services()
            resumed_orchestrator = _build_orchestrator(fresh_services, reopened_saver)

            pr_result = await resumed_orchestrator.resume_workflow(
                run_id=run_id, responder_input=_PR_URL, resume_context="dev_submitted_pr"
            )
            final = await resumed_orchestrator.resume_workflow(
                run_id=pr_result.run_id, responder_input="approve", resume_context="pr_review_decision"
            )

            assert final.is_interrupted is False
            assert final.route_name == "merge_path"
            assert final.build_state.workflow_status == "DEPLOYING"
            # The fresh process never re-ran assignment/planning — it resumed from the durable
            # checkpoint, not from the top (those services were never invoked in process two).
            assert fresh_services["assignment_service"].process_request.call_count == 0
            assert fresh_services["planning_service"].process_request.call_count == 0


@pytest.mark.asyncio
async def test_default_in_memory_checkpointer_pauses_and_resumes_natively():
    """With no explicit checkpointer the build orchestrator defaults to an in-memory saver and still
    pauses + resumes natively end-to-end (a checkpointer is always present)."""
    services = _build_services()
    orchestrator = BuildWorkflowOrchestrator(
        assignment_service=services["assignment_service"],
        planning_service=services["planning_service"],
    )

    paused = await orchestrator.run_workflow(
        jira_issue_id=_JIRA_ISSUE_ID,
        jira_issue_url=_JIRA_ISSUE_URL,
        jira_content=_JIRA_CONTENT,
        intake_ticket_id=_INTAKE_TICKET_ID,
    )
    assert paused.is_interrupted is True
    assert paused.checkpoint_id

    pr_result = await orchestrator.resume_workflow(
        run_id=paused.run_id, responder_input=_PR_URL, resume_context="dev_submitted_pr"
    )
    final = await orchestrator.resume_workflow(
        run_id=pr_result.run_id, responder_input="approve", resume_context="pr_review_decision"
    )
    assert final.is_interrupted is False
    assert final.route_name == "merge_path"
    assert final.build_state.workflow_status == "DEPLOYING"
