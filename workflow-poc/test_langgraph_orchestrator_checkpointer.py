"""
Tests for the LangGraph-native checkpointer wiring on the intake orchestrator — Phase 2.

Phase 2 compiles the intake graph WITH a LangGraph checkpointer and scopes every run
to ``thread_id = run_id``, so workflow state persists natively per super-step. This runs
in parallel with the existing custom ``state_checkpointer`` (belt-and-suspenders) — both
must keep working, and the operator-visible result must be unchanged whether or not a
LangGraph checkpointer is injected.

These tests MUST FAIL on first run because the orchestrator does not yet accept a
``workflow_checkpointer`` (RED). They go GREEN once the wiring lands.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from checkpointer_factory import build_checkpointer
from langgraph_orchestrator import (
    FileStateCheckpointer,
    LangGraphWorkflowOrchestrator,
)
from schemas import TicketState, WorkflowStatus

# Reuse the proven service stubs and fixtures from the main orchestrator test module.
from test_langgraph_orchestrator import (
    StaticAsyncService,
    _build_minimal_jira_content,
)


def _build_ready_path_services() -> dict[str, StaticAsyncService]:
    """Service stubs that drive a ticket straight down the ready path to a created Jira issue."""
    intake_service = StaticAsyncService(
        [
            {
                "success": True,
                "normalized_data": {
                    "title": "Audit logging enhancement",
                    "description": "As a security analyst I need audit logging with clear acceptance criteria.",
                    "priority": "High",
                    "category": "security",
                    "requester_name": "Avery Kim",
                    "requester_role": "Security Analyst",
                    "additional_metadata": {},
                },
                "ticket_id": "INC100",
            }
        ]
    )
    validator_service = StaticAsyncService(
        [
            {
                "success": True,
                "validation_result": {
                    "is_ready": True,
                    "business_value_found": True,
                    "user_persona_identified": True,
                    "acceptance_criteria_explicit": True,
                    "system_constraints_identified": True,
                    "missing_criteria": [],
                    "justification": "Ready for implementation.",
                    "criteria_details": [],
                },
            }
        ]
    )
    jira_service = StaticAsyncService(
        [
            {
                "success": True,
                "jira_content": _build_minimal_jira_content("Audit logging enhancement"),
                "jira_issue_id": "INT-100",
                "jira_issue_url": "https://example.atlassian.net/browse/INT-100",
            }
        ]
    )
    return {
        "intake_service": intake_service,
        "validator_service": validator_service,
        "gap_service": StaticAsyncService([]),
        "jira_service": jira_service,
    }


@pytest.mark.asyncio
async def test_run_persists_graph_state_under_thread_id_equal_to_run_id():
    """GIVEN an injected LangGraph checkpointer WHEN a workflow runs THEN the graph state is
    persisted under thread_id == run_id and rehydrates as a real TicketState."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        checkpoint_database_path = os.path.join(temporary_directory, "langgraph_checkpoints.sqlite3")
        async with build_checkpointer(
            backend="sqlite", database_path=checkpoint_database_path
        ) as workflow_checkpointer:
            workflow_orchestrator = LangGraphWorkflowOrchestrator(
                **_build_ready_path_services(),
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
                workflow_checkpointer=workflow_checkpointer,
            )

            execution_result = await workflow_orchestrator.run_workflow(ticket_identifier="INC100")

            # The LangGraph checkpointer persisted the run under thread_id == run_id.
            thread_config = {"configurable": {"thread_id": execution_result.run_id}}
            snapshot = await workflow_orchestrator.compiled_workflow_graph.aget_state(thread_config)
            persisted_ticket_state = snapshot.values["ticket_state"]

            assert isinstance(persisted_ticket_state, TicketState)
            assert persisted_ticket_state.workflow_status == WorkflowStatus.COMPLETED
            assert persisted_ticket_state.jira_issue_id == "INT-100"


@pytest.mark.asyncio
async def test_unknown_thread_id_has_no_persisted_state():
    """State is scoped per thread — a thread_id that was never run holds nothing."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        checkpoint_database_path = os.path.join(temporary_directory, "langgraph_checkpoints.sqlite3")
        async with build_checkpointer(
            backend="sqlite", database_path=checkpoint_database_path
        ) as workflow_checkpointer:
            workflow_orchestrator = LangGraphWorkflowOrchestrator(
                **_build_ready_path_services(),
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
                workflow_checkpointer=workflow_checkpointer,
            )
            await workflow_orchestrator.run_workflow(ticket_identifier="INC100")

            other_thread_config = {"configurable": {"thread_id": "run_never_happened"}}
            snapshot = await workflow_orchestrator.compiled_workflow_graph.aget_state(other_thread_config)

            assert snapshot.values == {}


@pytest.mark.asyncio
async def test_custom_checkpointer_still_persists_alongside_langgraph_checkpointer():
    """Belt-and-suspenders: the existing custom state_checkpointer keeps persisting the run even
    while the LangGraph checkpointer runs in parallel."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        custom_checkpointer = FileStateCheckpointer(checkpoint_directory=temporary_directory)
        checkpoint_database_path = os.path.join(temporary_directory, "langgraph_checkpoints.sqlite3")
        async with build_checkpointer(
            backend="sqlite", database_path=checkpoint_database_path
        ) as workflow_checkpointer:
            workflow_orchestrator = LangGraphWorkflowOrchestrator(
                **_build_ready_path_services(),
                state_checkpointer=custom_checkpointer,
                workflow_checkpointer=workflow_checkpointer,
            )

            execution_result = await workflow_orchestrator.run_workflow(ticket_identifier="INC100")

            custom_persisted_state = custom_checkpointer.load_state(execution_result.run_id)
            assert custom_persisted_state is not None
            assert custom_persisted_state["workflow_status"] == "COMPLETED"
            assert custom_persisted_state["jira_issue_id"] == "INT-100"


@pytest.mark.asyncio
async def test_run_result_is_identical_with_and_without_langgraph_checkpointer():
    """Parity: injecting a LangGraph checkpointer does not change the operator-visible result."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        # Run WITHOUT a LangGraph checkpointer (the unchanged path).
        orchestrator_without = LangGraphWorkflowOrchestrator(
            **_build_ready_path_services(),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
        )
        result_without = await orchestrator_without.run_workflow(ticket_identifier="INC100")

        # Run WITH a LangGraph checkpointer.
        checkpoint_database_path = os.path.join(temporary_directory, "langgraph_checkpoints.sqlite3")
        async with build_checkpointer(
            backend="sqlite", database_path=checkpoint_database_path
        ) as workflow_checkpointer:
            orchestrator_with = LangGraphWorkflowOrchestrator(
                **_build_ready_path_services(),
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
                workflow_checkpointer=workflow_checkpointer,
            )
            result_with = await orchestrator_with.run_workflow(ticket_identifier="INC100")

        assert result_with.route_name == result_without.route_name == "ready_path"
        assert result_with.is_interrupted == result_without.is_interrupted is False
        assert result_with.ticket_state.workflow_status == result_without.ticket_state.workflow_status
        assert result_with.ticket_state.jira_issue_id == result_without.ticket_state.jira_issue_id == "INT-100"


@pytest.mark.asyncio
async def test_persisted_state_survives_a_fresh_checkpointer_over_the_same_database():
    """Durability: a new checkpointer opened over the same DB file reads a prior run's state —
    the foundation for resuming a run after a process restart."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        checkpoint_database_path = os.path.join(temporary_directory, "langgraph_checkpoints.sqlite3")

        async with build_checkpointer(
            backend="sqlite", database_path=checkpoint_database_path
        ) as first_checkpointer:
            first_orchestrator = LangGraphWorkflowOrchestrator(
                **_build_ready_path_services(),
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
                workflow_checkpointer=first_checkpointer,
            )
            execution_result = await first_orchestrator.run_workflow(ticket_identifier="INC100")
            run_identifier = execution_result.run_id

        # Simulate a restart: open a brand-new checkpointer over the same database file.
        async with build_checkpointer(
            backend="sqlite", database_path=checkpoint_database_path
        ) as second_checkpointer:
            second_orchestrator = LangGraphWorkflowOrchestrator(
                **_build_ready_path_services(),
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
                workflow_checkpointer=second_checkpointer,
            )
            thread_config = {"configurable": {"thread_id": run_identifier}}
            snapshot = await second_orchestrator.compiled_workflow_graph.aget_state(thread_config)

        assert isinstance(snapshot.values["ticket_state"], TicketState)
        assert snapshot.values["ticket_state"].jira_issue_id == "INT-100"
