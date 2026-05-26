"""
Tests for LangGraph-style orchestration and state management.

These tests verify external state persistence, conditional routing, interrupt/resume,
and robust state transitions across ready/not-ready/error paths.
"""

from __future__ import annotations

import tempfile

import pytest

from langgraph_orchestrator import FileStateCheckpointer, LangGraphWorkflowOrchestrator


class StaticAsyncService:
    """Async service stub that returns static responses in sequence."""

    def __init__(self, response_sequence: list[dict]):
        self.response_sequence = response_sequence
        self.invocation_count = 0

    async def process_request(self, request_payload: dict) -> dict:
        del request_payload
        if self.invocation_count >= len(self.response_sequence):
            return self.response_sequence[-1]
        selected_response = self.response_sequence[self.invocation_count]
        self.invocation_count += 1
        return selected_response


def _build_minimal_jira_content(summary_text: str) -> dict:
    return {
        "summary": summary_text,
        "business_context": "Business context present.",
        "user_story": "As a user I want validated implementation so that delivery is predictable.",
        "technical_scope": ["Implement service update"],
        "constraints": ["Preserve existing auth controls"],
        "acceptance_criteria": ["Behavior is test-covered."],
        "edge_cases": ["Handle dependency timeout."],
        "markdown_body": f"# {summary_text}",
    }


@pytest.mark.asyncio
async def test_orchestrator_persists_state_in_external_checkpointer():
    """GIVEN a workflow run WHEN state updates THEN external checkpointer persists state."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        state_checkpointer = FileStateCheckpointer(checkpoint_directory=temporary_directory)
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
        gap_service = StaticAsyncService([])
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

        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=intake_service,
            validator_service=validator_service,
            gap_service=gap_service,
            jira_service=jira_service,
            state_checkpointer=state_checkpointer,
        )

        execution_result = await workflow_orchestrator.run_workflow(ticket_identifier="INC100")
        persisted_state = state_checkpointer.load_state(execution_result.run_id)

        assert persisted_state is not None
        assert persisted_state["workflow_status"] == "COMPLETED"
        assert persisted_state["jira_issue_id"] == "INT-100"
        assert persisted_state["jira_issue_url"].endswith("/INT-100")


@pytest.mark.asyncio
async def test_orchestrator_routes_to_ready_path_when_validation_passes():
    """GIVEN ready validation WHEN workflow runs THEN route goes to Jira creation path."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "normalized_data": {
                            "title": "Release note automation",
                            "description": "As a release manager I need automated release note summaries.",
                            "priority": "Medium",
                            "category": "automation",
                            "requester_name": "Jordan Lee",
                            "requester_role": "Release Manager",
                            "additional_metadata": {},
                        },
                        "ticket_id": "INC101",
                    }
                ]
            ),
            validator_service=StaticAsyncService(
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
                            "justification": "Ready path.",
                            "criteria_details": [],
                        },
                    }
                ]
            ),
            gap_service=StaticAsyncService([]),
            jira_service=StaticAsyncService([{"success": True, "jira_content": _build_minimal_jira_content("done")}]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
        )

        execution_result = await workflow_orchestrator.run_workflow(ticket_identifier="INC101")

        assert execution_result.route_name == "ready_path"
        assert execution_result.is_interrupted is False


@pytest.mark.asyncio
async def test_orchestrator_interrupts_not_ready_path_and_resumes_with_po_input():
    """GIVEN not-ready validation WHEN resumed with PO input THEN workflow continues from checkpoint."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        validator_service = StaticAsyncService(
            [
                {
                    "success": True,
                    "validation_result": {
                        "is_ready": False,
                        "business_value_found": True,
                        "user_persona_identified": True,
                        "acceptance_criteria_explicit": False,
                        "system_constraints_identified": False,
                        "missing_criteria": ["Acceptance Criteria", "System Constraints"],
                        "justification": "Needs clarification.",
                        "criteria_details": [],
                    },
                },
                {
                    "success": True,
                    "validation_result": {
                        "is_ready": True,
                        "business_value_found": True,
                        "user_persona_identified": True,
                        "acceptance_criteria_explicit": True,
                        "system_constraints_identified": True,
                        "missing_criteria": [],
                        "justification": "PO responses resolved gaps.",
                        "criteria_details": [],
                    },
                },
            ]
        )
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "normalized_data": {
                            "title": "Partner invoice exports",
                            "description": "As a finance analyst I need export reliability.",
                            "priority": "High",
                            "category": "finance",
                            "requester_name": "Riley Chen",
                            "requester_role": "Finance Analyst",
                            "additional_metadata": {},
                        },
                        "ticket_id": "INC102",
                    }
                ]
            ),
            validator_service=validator_service,
            gap_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "gap_analysis": {
                            "has_gaps": True,
                            "questions": [{"question_text": "Please define acceptance criteria.", "related_criterion": "Acceptance Criteria", "priority": 1}],
                            "questions_json_array": ["Please define acceptance criteria."],
                            "summary": "Need details",
                        },
                    }
                ]
            ),
            jira_service=StaticAsyncService([{"success": True, "jira_content": _build_minimal_jira_content("done")}]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
        )

        first_execution = await workflow_orchestrator.run_workflow(ticket_identifier="INC102")
        resumed_execution = await workflow_orchestrator.resume_workflow(
            run_id=first_execution.run_id,
            product_owner_response_text="Acceptance criteria: export in CSV and PDF. Constraint: 5-minute SLA.",
        )

        assert first_execution.is_interrupted is True
        assert first_execution.route_name == "not_ready_path"
        assert resumed_execution.route_name == "ready_path"
        assert resumed_execution.is_interrupted is False


@pytest.mark.asyncio
async def test_orchestrator_transitions_to_error_status_when_service_fails():
    """GIVEN a downstream failure WHEN workflow runs THEN status transitions to ERROR."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService(
                [
                    {
                        "success": False,
                        "error_message": "ServiceNow API unavailable",
                    }
                ]
            ),
            validator_service=StaticAsyncService([]),
            gap_service=StaticAsyncService([]),
            jira_service=StaticAsyncService([]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
        )

        execution_result = await workflow_orchestrator.run_workflow(ticket_identifier="INC103")
        persisted_state = workflow_orchestrator.state_checkpointer.load_state(execution_result.run_id)

        assert execution_result.route_name == "error_path"
        assert persisted_state["workflow_status"] == "ERROR"
