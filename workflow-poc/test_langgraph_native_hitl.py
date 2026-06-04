"""
Tests for native LangGraph HITL — interrupt() pause + Command(resume) — Phase 3+4.

When a LangGraph checkpointer is wired, the intake graph pauses for the Product Owner via
the framework's dynamic ``interrupt()`` and resumes with ``Command(resume=…)`` from the
interrupt node — NOT by re-invoking the whole graph from the top. The custom checkpointer
and the legacy flag-based pause remain for the unwired path (belt-and-suspenders) until a
later phase retires them.

The headline acceptance criterion (plan §8): resume continues *from the interrupt node*,
proven here by asserting intake runs exactly once across a pause→resume→completion.

These tests MUST FAIL initially (RED): the native interrupt/resume path does not exist yet.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from checkpointer_factory import build_checkpointer
from langgraph_orchestrator import (
    FileStateCheckpointer,
    LangGraphWorkflowOrchestrator,
    MAX_CLARIFICATION_ROUNDS,
)
from schemas import WorkflowStatus

from test_langgraph_orchestrator import StaticAsyncService, _build_minimal_jira_content


_NOT_READY_VALIDATION = {
    "success": True,
    "validation_result": {
        "is_ready": False,
        "business_value_found": True,
        "user_persona_identified": True,
        "acceptance_criteria_explicit": False,
        "system_constraints_identified": True,
        "missing_criteria": ["acceptance criteria"],
        "justification": "Acceptance criteria are not explicit.",
        "criteria_details": [],
    },
}

_GAP_RESULT = {
    "success": True,
    "gap_analysis": {
        "has_gaps": True,
        "questions": [
            {
                "question_text": "What are the explicit acceptance criteria?",
                "related_criterion": "acceptance criteria",
                "priority": 1,
            }
        ],
        "summary": "Acceptance criteria missing.",
    },
}


def _build_intake_response() -> dict:
    return {
        "success": True,
        "normalized_data": {
            "title": "Add SSO",
            "description": "As an admin I want SSO.",
            "priority": "High",
            "category": "security",
            "requester_name": "Avery Kim",
            "requester_role": "Security Analyst",
            "additional_metadata": {},
        },
        "ticket_id": "INC200",
    }


def _build_jira_response() -> dict:
    return {
        "success": True,
        "jira_content": _build_minimal_jira_content("Add SSO"),
        "jira_issue_id": "INT-200",
        "jira_issue_url": "https://example.atlassian.net/browse/INT-200",
    }


def _build_not_ready_services() -> dict[str, StaticAsyncService]:
    """Services that send a ticket down the not-ready path; the validator stays not-ready on every
    call (so only an explicit PO approval can make it ready)."""
    return {
        "intake_service": StaticAsyncService([_build_intake_response()]),
        "validator_service": StaticAsyncService([_NOT_READY_VALIDATION]),
        "gap_service": StaticAsyncService([_GAP_RESULT]),
        "jira_service": StaticAsyncService([_build_jira_response()]),
    }


@pytest.mark.asyncio
async def test_native_pause_suspends_and_returns_checkpoint():
    """A not-ready ticket pauses natively: the run returns interrupted with a checkpoint id and the
    PO questions, and the graph thread is genuinely suspended at the pause node."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = os.path.join(temporary_directory, "lg.sqlite3")
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_not_ready_services()
            orchestrator = LangGraphWorkflowOrchestrator(
                **services,
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
                workflow_checkpointer=saver,
            )

            result = await orchestrator.run_workflow(ticket_identifier="INC200")

            assert result.is_interrupted is True
            assert result.checkpoint_id
            assert result.ticket_state.po_questions  # questions generated for the PO
            assert result.ticket_state.workflow_status == WorkflowStatus.WAITING_PO_INPUT

            # The thread is genuinely suspended at the pause node (native interrupt, not a flag).
            thread_config = {"configurable": {"thread_id": result.run_id}}
            snapshot = await orchestrator.compiled_workflow_graph.aget_state(thread_config)
            assert snapshot.next  # non-empty => suspended, not completed at END


@pytest.mark.asyncio
async def test_native_resume_continues_from_interrupt_intake_runs_once():
    """THE acceptance criterion: resume continues from the interrupt node, not from the top —
    proven by intake running exactly once across pause → resume → completion."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = os.path.join(temporary_directory, "lg.sqlite3")
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_not_ready_services()
            orchestrator = LangGraphWorkflowOrchestrator(
                **services,
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
                workflow_checkpointer=saver,
            )

            paused = await orchestrator.run_workflow(ticket_identifier="INC200")
            assert paused.is_interrupted is True
            assert services["intake_service"].invocation_count == 1
            thread_config = {"configurable": {"thread_id": paused.run_id}}
            assert (await orchestrator.compiled_workflow_graph.aget_state(thread_config)).next  # suspended

            # PO explicitly approves → validation bypasses re-checking → ready → Jira.
            resumed = await orchestrator.resume_workflow(
                run_id=paused.run_id,
                product_owner_response_text="Approve, looks good.",
            )

            assert resumed.is_interrupted is False
            assert resumed.route_name == "ready_path"
            assert resumed.ticket_state.jira_issue_id == "INT-200"
            # The SAME suspended thread is now complete (Command(resume) advanced it from the
            # interrupt) — and intake never re-ran. Together: resume continued from the interrupt.
            assert services["intake_service"].invocation_count == 1
            assert not (await orchestrator.compiled_workflow_graph.aget_state(thread_config)).next


@pytest.mark.asyncio
async def test_native_resume_revalidates_and_pauses_again_with_new_checkpoint():
    """A non-approval answer re-validates in-graph and, still not ready, pauses again with a fresh
    checkpoint and an incremented clarification round."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = os.path.join(temporary_directory, "lg.sqlite3")
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_not_ready_services()
            orchestrator = LangGraphWorkflowOrchestrator(
                **services,
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
                workflow_checkpointer=saver,
            )

            paused = await orchestrator.run_workflow(ticket_identifier="INC200")
            assert paused.ticket_state.clarification_round == 0

            resumed = await orchestrator.resume_workflow(
                run_id=paused.run_id,
                product_owner_response_text="Here are some more details about the request.",
            )

            assert resumed.is_interrupted is True
            assert resumed.checkpoint_id
            assert resumed.checkpoint_id != paused.checkpoint_id  # a fresh review-queue item
            assert resumed.ticket_state.clarification_round == 1
            assert services["intake_service"].invocation_count == 1  # still never re-ran intake


@pytest.mark.asyncio
async def test_native_resume_blocks_after_max_clarification_rounds():
    """The clarify loop is bounded: after MAX_CLARIFICATION_ROUNDS non-approval answers the ticket
    is parked BLOCKED rather than paused forever."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = os.path.join(temporary_directory, "lg.sqlite3")
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            services = _build_not_ready_services()
            orchestrator = LangGraphWorkflowOrchestrator(
                **services,
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
                workflow_checkpointer=saver,
            )

            result = await orchestrator.run_workflow(ticket_identifier="INC200")
            for _ in range(MAX_CLARIFICATION_ROUNDS):
                if not result.is_interrupted:
                    break
                result = await orchestrator.resume_workflow(
                    run_id=result.run_id,
                    product_owner_response_text="Still working on the details, here is partial info.",
                )

            assert result.is_interrupted is False
            assert result.ticket_state.workflow_status == WorkflowStatus.BLOCKED


@pytest.mark.asyncio
async def test_native_resume_drives_through_the_runner_resolve_loop():
    """Integration: the runner's real ``_resolve_interrupted_execution`` loop resolves a natively
    paused run via native ``resume_workflow`` (auto-resume), completing once validation passes.

    This exercises the actual runner machinery against the real LangGraph interrupt/resume runtime,
    not just the orchestrator in isolation — proving the WorkflowExecutionResult contract the loop
    depends on (is_interrupted / checkpoint_id / run_id / ticket_state) holds on the native path.
    """
    from continuous_live_runner import _resolve_interrupted_execution

    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = os.path.join(temporary_directory, "lg.sqlite3")
        async with build_checkpointer(backend="sqlite", database_path=database_path) as saver:
            # Validator is not-ready for the first two checks, then ready — so two auto-resumes
            # drive it to completion (each non-approval resume re-validates in-graph natively).
            ready_validation = {
                "success": True,
                "validation_result": {
                    "is_ready": True,
                    "business_value_found": True,
                    "user_persona_identified": True,
                    "acceptance_criteria_explicit": True,
                    "system_constraints_identified": True,
                    "missing_criteria": [],
                    "justification": "Now ready.",
                    "criteria_details": [],
                },
            }
            services = _build_not_ready_services()
            services["validator_service"] = StaticAsyncService(
                [_NOT_READY_VALIDATION, _NOT_READY_VALIDATION, ready_validation]
            )
            orchestrator = LangGraphWorkflowOrchestrator(
                **services,
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
                workflow_checkpointer=saver,
            )

            initial_execution = await orchestrator.run_workflow(ticket_identifier="INC200")
            assert initial_execution.is_interrupted is True

            selected_execution, was_auto_resumed, _should_mark = await _resolve_interrupted_execution(
                ticket_identifier="INC200",
                initial_execution=initial_execution,
                workflow_orchestrator=orchestrator,
                auto_resume_not_ready=True,
                checkpoint_directory=temporary_directory,
                human_decision_wait_seconds=0.0,
                max_auto_resume_attempts=5,
            )

            assert was_auto_resumed is True
            assert selected_execution.is_interrupted is False
            assert selected_execution.route_name == "ready_path"
            assert selected_execution.ticket_state.jira_issue_id == "INT-200"
            assert services["intake_service"].invocation_count == 1  # never replayed from the top


@pytest.mark.asyncio
async def test_legacy_unwired_path_still_pauses_and_resumes_to_ready():
    """Belt-and-suspenders: WITHOUT a checkpointer the legacy flag-based pause + re-invoke-from-top
    resume still works end-to-end (the unwired path is unchanged by the native wiring)."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        services = _build_not_ready_services()
        orchestrator = LangGraphWorkflowOrchestrator(
            **services,
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
        )

        paused = await orchestrator.run_workflow(ticket_identifier="INC200")
        assert paused.is_interrupted is True
        assert paused.checkpoint_id

        resumed = await orchestrator.resume_workflow(
            run_id=paused.run_id,
            product_owner_response_text="Approve, looks good.",
        )
        assert resumed.is_interrupted is False
        assert resumed.route_name == "ready_path"
        assert resumed.ticket_state.jira_issue_id == "INT-200"
