"""
Tests for LangGraph-style orchestration and state management.

These tests verify external state persistence, conditional routing, interrupt/resume,
and robust state transitions across ready/not-ready/error paths.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from intake_logic import ServiceNowApiError
from langgraph_orchestrator import (
    FileStateCheckpointer,
    LangGraphWorkflowOrchestrator,
    MAX_CLARIFICATION_ROUNDS,
    SQLiteStateCheckpointer,
    _is_explicit_po_approval,
)
from schemas import WorkflowStatus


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


class StaticServiceNowOutboundStub:
    """Synchronous stub that records ServiceNow write-back attempts."""

    def __init__(self, should_raise_error: bool = False):
        self.should_raise_error = should_raise_error
        self.mark_ready_invocations: list[dict] = []
        self.auto_reject_invocations: list[dict] = []

    def mark_ticket_ready_for_development(
        self,
        ticket_record_identifier: str,
        jira_issue_id: str,
        jira_issue_url: str | None,
    ) -> None:
        self.mark_ready_invocations.append(
            {
                "ticket_record_identifier": ticket_record_identifier,
                "jira_issue_id": jira_issue_id,
                "jira_issue_url": jira_issue_url,
            }
        )
        if self.should_raise_error:
            raise ServiceNowApiError("ServiceNow write-back failed")

    def mark_ticket_auto_rejected(
        self,
        ticket_record_identifier: str,
        rejection_reason: str,
    ) -> None:
        self.auto_reject_invocations.append(
            {
                "ticket_record_identifier": ticket_record_identifier,
                "rejection_reason": rejection_reason,
            }
        )
        if self.should_raise_error:
            raise ServiceNowApiError("ServiceNow write-back failed")


def test_sqlite_checkpointer_round_trips_state_payload():
    """GIVEN a SQLite-backed store WHEN state is saved THEN the same payload can be reloaded."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = os.path.join(temporary_directory, "workflow_state.sqlite3")
        state_checkpointer = SQLiteStateCheckpointer(database_path=database_path)

        state_checkpointer.save_state(
            "run-123",
            {
                "workflow_status": "WAITING_PO_INPUT",
                "jira_issue_id": None,
                "po_questions": ["Please define acceptance criteria."],
            },
        )

        persisted_state = state_checkpointer.load_state("run-123")

        assert persisted_state is not None
        assert persisted_state["workflow_status"] == "WAITING_PO_INPUT"
        assert persisted_state["po_questions"] == ["Please define acceptance criteria."]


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
async def test_clarification_loop_is_bounded_and_parks_ticket_as_blocked():
    """GIVEN a ticket whose PO answers never satisfy the DoR WHEN resumed repeatedly THEN the
    workflow stops re-questioning after MAX_CLARIFICATION_ROUNDS and parks the ticket as BLOCKED
    instead of looping forever."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        # Validator ALWAYS reports not-ready (StaticAsyncService repeats its last response), so
        # without a loop bound the clarify→re-question cycle would never terminate.
        perpetually_not_ready_response = {
            "success": True,
            "validation_result": {
                "is_ready": False,
                "business_value_found": True,
                "user_persona_identified": True,
                "acceptance_criteria_explicit": False,
                "system_constraints_identified": True,
                "missing_criteria": ["Acceptance Criteria"],
                "justification": "Still missing acceptance criteria.",
                "criteria_details": [],
            },
        }
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "normalized_data": {
                            "title": "Vague request",
                            "description": "We need a little something for the team.",
                            "priority": "Medium",
                            "category": "workflow",
                            "requester_name": "Test User",
                            "requester_role": "Business Stakeholder",
                            "additional_metadata": {},
                        },
                        "ticket_id": "INC777",
                    }
                ]
            ),
            validator_service=StaticAsyncService([perpetually_not_ready_response]),
            gap_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "gap_analysis": {
                            "has_gaps": True,
                            "questions": [
                                {"question_text": "What are the acceptance criteria?", "related_criterion": "Acceptance Criteria", "priority": 1},
                            ],
                            "questions_json_array": ["What are the acceptance criteria?"],
                            "summary": "Missing acceptance criteria",
                        },
                    }
                ]
            ),
            jira_service=StaticAsyncService([{"success": True, "jira_content": _build_minimal_jira_content("INC777")}]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
        )

        execution = await workflow_orchestrator.run_workflow(ticket_identifier="INC777")
        assert execution.is_interrupted is True
        assert execution.route_name == "not_ready_path"

        # Resume with non-approval answers that never satisfy the DoR. The first
        # MAX_CLARIFICATION_ROUNDS-1 resumes re-interrupt; the final one must terminate as BLOCKED.
        for resume_index in range(1, MAX_CLARIFICATION_ROUNDS + 1):
            execution = await workflow_orchestrator.resume_workflow(
                run_id=execution.run_id,
                product_owner_response_text="Here is some more detail but still no testable criteria.",
            )
            if resume_index < MAX_CLARIFICATION_ROUNDS:
                assert execution.is_interrupted is True, f"resume {resume_index} should re-interrupt"
                assert execution.route_name == "not_ready_path"

        # After the budget is exhausted the loop must terminate, not pause again.
        assert execution.is_interrupted is False
        assert execution.route_name == "blocked_path"
        assert execution.ticket_state.workflow_status == WorkflowStatus.BLOCKED
        assert execution.ticket_state.clarification_round == MAX_CLARIFICATION_ROUNDS


@pytest.mark.parametrize("approval_text", [
    "Approve, looks good proceed with implementation",
    "approved — ship it",
    "LGTM",
    "looks good to me",
    "go ahead",
    "proceed",
    "  Approve  ",
])
def test_is_explicit_po_approval_detects_approval_phrases(approval_text):
    """GIVEN a PO response that starts with a known approval phrase WHEN checked THEN it is identified as an approval."""
    assert _is_explicit_po_approval(approval_text) is True


@pytest.mark.parametrize("non_approval_text", [
    "Acceptance criteria: export in CSV format.",
    "We need more details on the user persona.",
    "modify — add SLA constraint",
    "reject — out of scope",
    "",
])
def test_is_explicit_po_approval_rejects_non_approval_phrases(non_approval_text):
    """GIVEN a PO response that does not start with an approval phrase WHEN checked THEN it is not identified as an approval."""
    assert _is_explicit_po_approval(non_approval_text) is False


@pytest.mark.asyncio
async def test_resume_with_explicit_approval_bypasses_revalidation_and_completes():
    """GIVEN a workflow waiting for PO input WHEN the PO replies 'Approve' THEN the workflow skips re-validation and completes."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        not_ready_validation_response = {
            "success": True,
            "validation_result": {
                "is_ready": False,
                "business_value_found": False,
                "user_persona_identified": False,
                "acceptance_criteria_explicit": False,
                "system_constraints_identified": True,
                "missing_criteria": ["Business Value", "User Persona", "Acceptance Criteria"],
                "justification": "Ticket is not ready.",
                "criteria_details": [],
            },
        }
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "normalized_data": {
                            "title": "PO-UAT HITL Scenario: clarification required before execution",
                            "description": "Something needs to change in the system.",
                            "priority": "Medium",
                            "category": "workflow",
                            "requester_name": "Test User",
                            "requester_role": "Business Stakeholder",
                            "additional_metadata": {},
                        },
                        "ticket_id": "INC999",
                    }
                ]
            ),
            validator_service=StaticAsyncService([not_ready_validation_response]),
            gap_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "gap_analysis": {
                            "has_gaps": True,
                            "questions": [
                                {"question_text": "What business impact?", "related_criterion": "Business Value", "priority": 1},
                            ],
                            "questions_json_array": ["What business impact?"],
                            "summary": "Missing criteria",
                        },
                    }
                ]
            ),
            jira_service=StaticAsyncService([{"success": True, "jira_content": _build_minimal_jira_content("INC999")}]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
        )

        first_execution = await workflow_orchestrator.run_workflow(ticket_identifier="INC999")
        assert first_execution.is_interrupted is True

        # Approving with "Approve" should bypass re-validation entirely and complete.
        resumed_execution = await workflow_orchestrator.resume_workflow(
            run_id=first_execution.run_id,
            product_owner_response_text="Approve, looks good proceed with implementation",
        )

        assert resumed_execution.route_name == "ready_path"
        assert resumed_execution.is_interrupted is False


def test_sqlite_checkpointer_default_path_is_platform_safe(monkeypatch, tmp_path):
    """GIVEN the default SQLite checkpointer WHEN state is persisted THEN the database lives under .workflow_state on every platform."""
    monkeypatch.chdir(tmp_path)

    state_checkpointer = SQLiteStateCheckpointer()
    state_checkpointer.save_state("run-safe-default", {"status": "saved"})

    expected_database_path = tmp_path / ".workflow_state" / "workflow_state.sqlite3"
    assert expected_database_path.exists() is True


@pytest.mark.asyncio
async def test_orchestrator_calls_servicenow_writeback_after_jira_success_for_servicenow_ticket():
    """GIVEN a ready ServiceNow ticket WHEN Jira creation succeeds THEN the orchestrator writes back to ServiceNow."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        servicenow_outbound = StaticServiceNowOutboundStub()
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "normalized_data": {
                            "title": "Warehouse notification hardening",
                            "description": "Business value, persona, acceptance criteria, and constraints are explicit.",
                            "priority": "High",
                            "category": "operations",
                            "requester_name": "Taylor Brooks",
                            "requester_role": "Operations Lead",
                            "additional_metadata": {
                                "source": "ServiceNow",
                                "source_ticket_id": "sys-id-123",
                                "source_ticket_number": "INC200001",
                            },
                        },
                        "ticket_id": "INC200001",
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
                            "justification": "Ready for development.",
                            "criteria_details": [],
                        },
                    }
                ]
            ),
            gap_service=StaticAsyncService([]),
            jira_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "jira_content": _build_minimal_jira_content("Warehouse notification hardening"),
                        "jira_issue_id": "SBRO-200",
                        "jira_issue_url": "https://example.atlassian.net/browse/SBRO-200",
                    }
                ]
            ),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
            servicenow_outbound=servicenow_outbound,
        )

        execution_result = await workflow_orchestrator.run_workflow(ticket_identifier="INC200001")

        assert execution_result.ticket_state.workflow_status == "COMPLETED"
        assert execution_result.ticket_state.servicenow_writeback_timestamp is not None
        assert execution_result.ticket_state.servicenow_writeback_error is None
        assert servicenow_outbound.mark_ready_invocations == [
            {
                "ticket_record_identifier": "sys-id-123",
                "jira_issue_id": "SBRO-200",
                "jira_issue_url": "https://example.atlassian.net/browse/SBRO-200",
            }
        ]


@pytest.mark.asyncio
async def test_orchestrator_skips_servicenow_writeback_for_non_servicenow_ticket():
    """GIVEN a ready non-ServiceNow ticket WHEN Jira creation succeeds THEN no ServiceNow write-back is attempted."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        servicenow_outbound = StaticServiceNowOutboundStub()
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "normalized_data": {
                            "title": "Internal roadmap cleanup",
                            "description": "Business value, persona, acceptance criteria, and constraints are explicit.",
                            "priority": "Low",
                            "category": "planning",
                            "requester_name": "Parker Diaz",
                            "requester_role": "Product Manager",
                            "additional_metadata": {
                                "source": "Manual",
                                "source_ticket_id": "manual-123",
                            },
                        },
                        "ticket_id": "ROADMAP-1",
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
                            "justification": "Ready for development.",
                            "criteria_details": [],
                        },
                    }
                ]
            ),
            gap_service=StaticAsyncService([]),
            jira_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "jira_content": _build_minimal_jira_content("Internal roadmap cleanup"),
                        "jira_issue_id": "SBRO-201",
                        "jira_issue_url": "https://example.atlassian.net/browse/SBRO-201",
                    }
                ]
            ),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
            servicenow_outbound=servicenow_outbound,
        )

        execution_result = await workflow_orchestrator.run_workflow(ticket_identifier="ROADMAP-1")

        assert execution_result.ticket_state.workflow_status == "COMPLETED"
        assert execution_result.ticket_state.servicenow_writeback_timestamp is None
        assert servicenow_outbound.mark_ready_invocations == []


@pytest.mark.asyncio
async def test_orchestrator_keeps_completed_status_when_servicenow_writeback_fails():
    """GIVEN Jira creation succeeds WHEN ServiceNow write-back fails THEN the workflow still completes and records the error."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "normalized_data": {
                            "title": "Carrier SLA enforcement",
                            "description": "Business value, persona, acceptance criteria, and constraints are explicit.",
                            "priority": "High",
                            "category": "logistics",
                            "requester_name": "Morgan Reed",
                            "requester_role": "Support Manager",
                            "additional_metadata": {
                                "source": "ServiceNow",
                                "source_ticket_id": "sys-id-999",
                            },
                        },
                        "ticket_id": "INC200999",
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
                            "justification": "Ready for development.",
                            "criteria_details": [],
                        },
                    }
                ]
            ),
            gap_service=StaticAsyncService([]),
            jira_service=StaticAsyncService(
                [
                    {
                        "success": True,
                        "jira_content": _build_minimal_jira_content("Carrier SLA enforcement"),
                        "jira_issue_id": "SBRO-202",
                        "jira_issue_url": "https://example.atlassian.net/browse/SBRO-202",
                    }
                ]
            ),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
            servicenow_outbound=StaticServiceNowOutboundStub(should_raise_error=True),
        )

        execution_result = await workflow_orchestrator.run_workflow(ticket_identifier="INC200999")

        assert execution_result.ticket_state.workflow_status == "COMPLETED"
        assert execution_result.ticket_state.servicenow_writeback_timestamp is None
        assert execution_result.ticket_state.servicenow_writeback_error == "ServiceNow write-back failed"
        assert execution_result.ticket_state.jira_issue_id == "SBRO-202"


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


@pytest.mark.asyncio
async def test_writeback_auto_rejection_updates_servicenow_ticket():
    """GIVEN a ServiceNow-sourced ticket WHEN auto-rejected THEN the orchestrator writes the
    rejection back to ServiceNow and records the write-back timestamp."""
    from schemas import NormalizedTicketData, TicketState

    with tempfile.TemporaryDirectory() as temporary_directory:
        servicenow_outbound = StaticServiceNowOutboundStub()
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService([]),
            validator_service=StaticAsyncService([]),
            gap_service=StaticAsyncService([]),
            jira_service=StaticAsyncService([]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
            servicenow_outbound=servicenow_outbound,
        )
        ticket_state = TicketState(
            ticket_id="INC200001",
            raw_title="Warehouse notification hardening",
            raw_description="Needs clarification.",
            created_timestamp="2026-05-29T00:00:00+00:00",
            updated_timestamp="2026-05-29T00:00:00+00:00",
            normalized_data=NormalizedTicketData(
                title="Warehouse notification hardening",
                description="Needs clarification.",
                additional_metadata={"source": "ServiceNow", "source_ticket_id": "sys-id-123"},
            ),
        )

        did_write_back = await workflow_orchestrator.writeback_auto_rejection(
            ticket_state, "No Product Owner response within the SLA."
        )

        assert did_write_back is True
        assert servicenow_outbound.auto_reject_invocations == [
            {
                "ticket_record_identifier": "sys-id-123",
                "rejection_reason": "No Product Owner response within the SLA.",
            }
        ]
        assert ticket_state.servicenow_writeback_timestamp is not None


@pytest.mark.asyncio
async def test_writeback_auto_rejection_skips_non_servicenow_ticket():
    """GIVEN a non-ServiceNow ticket WHEN auto-rejected THEN no ServiceNow write-back is attempted."""
    from schemas import NormalizedTicketData, TicketState

    with tempfile.TemporaryDirectory() as temporary_directory:
        servicenow_outbound = StaticServiceNowOutboundStub()
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService([]),
            validator_service=StaticAsyncService([]),
            gap_service=StaticAsyncService([]),
            jira_service=StaticAsyncService([]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
            servicenow_outbound=servicenow_outbound,
        )
        ticket_state = TicketState(
            ticket_id="MANUAL-1",
            raw_title="Manual request",
            raw_description="No source system.",
            created_timestamp="2026-05-29T00:00:00+00:00",
            updated_timestamp="2026-05-29T00:00:00+00:00",
            normalized_data=NormalizedTicketData(
                title="Manual request",
                description="No source system.",
                additional_metadata={"source": "Manual", "source_ticket_id": "manual-1"},
            ),
        )

        did_write_back = await workflow_orchestrator.writeback_auto_rejection(ticket_state, "Timed out.")

        assert did_write_back is False
        assert servicenow_outbound.auto_reject_invocations == []


# ── Composable action-step execution ──────────────────────────────────────────

from admin_console_models import ActionStep, WorkflowBlueprintConfig  # noqa: E402
from connector_action_adapters import ActionResult, UnsupportedConnectorActionError  # noqa: E402


class _RecordingGitHubAdapter:
    """Minimal GitHub connector adapter that records calls and returns a fixed created reference."""

    connector = "github"

    def __init__(self) -> None:
        self.create_configs: list[dict] = []
        self.writeback_configs: list[dict] = []

    async def create(self, ticket_state, config):
        self.create_configs.append(config)
        return ActionResult(
            is_success=True,
            summary="Created GitHub issue #42",
            ref_key="42",
            ref_url="https://github.com/acme/repo/issues/42",
        )

    async def writeback(self, ticket_state, config):
        self.writeback_configs.append(config)
        return ActionResult(is_success=True, summary="Commented on GitHub issue")

    async def close(self, ticket_state, config):
        return ActionResult(is_success=True, summary="Closed GitHub issue")


def _build_dispatch_orchestrator(temporary_directory, *, jira_responses=None, adapters=None):
    """Construct an orchestrator wired only enough to exercise single action-step dispatch."""
    return LangGraphWorkflowOrchestrator(
        intake_service=StaticAsyncService([]),
        validator_service=StaticAsyncService([]),
        gap_service=StaticAsyncService([]),
        jira_service=StaticAsyncService(jira_responses or []),
        state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
        connector_action_adapters=adapters,
    )


def _build_ready_ticket_state():
    """A minimal ticket state that has passed validation and is ready for action steps."""
    from schemas import NormalizedTicketData, TicketState

    return TicketState(
        ticket_id="INC900",
        raw_title="Composable action ticket",
        raw_description="Ready for action steps.",
        created_timestamp="2026-05-29T00:00:00+00:00",
        updated_timestamp="2026-05-29T00:00:00+00:00",
        normalized_data=NormalizedTicketData(
            title="Composable action ticket",
            description="Ready for action steps.",
            additional_metadata={"source": "ServiceNow", "source_ticket_id": "sys-id-900"},
        ),
    )


@pytest.mark.asyncio
async def test_jira_create_action_records_created_ref_for_later_steps():
    """GIVEN a Create→Jira action WHEN executed THEN the new issue is recorded in created_refs."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        orchestrator = _build_dispatch_orchestrator(
            temporary_directory,
            jira_responses=[
                {
                    "success": True,
                    "jira_content": _build_minimal_jira_content("Composable action ticket"),
                    "jira_issue_id": "INT-900",
                    "jira_issue_url": "https://example.atlassian.net/browse/INT-900",
                }
            ],
        )
        ticket_state = _build_ready_ticket_state()

        await orchestrator._execute_action_step(
            ActionStep(instance_id="c1", action_kind="create", connector="jira"), ticket_state
        )

        assert ticket_state.created_refs["jira"] == {
            "key": "INT-900",
            "url": "https://example.atlassian.net/browse/INT-900",
        }


@pytest.mark.asyncio
async def test_action_steps_are_repeatable_two_jira_creates_both_run():
    """GIVEN two Create→Jira actions WHEN executed THEN the Jira phase runs once per instance."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        jira_service = StaticAsyncService(
            [
                {"success": True, "jira_content": _build_minimal_jira_content("first"), "jira_issue_id": "INT-1"},
                {"success": True, "jira_content": _build_minimal_jira_content("second"), "jira_issue_id": "INT-2"},
            ]
        )
        orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService([]),
            validator_service=StaticAsyncService([]),
            gap_service=StaticAsyncService([]),
            jira_service=jira_service,
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
        )
        ticket_state = _build_ready_ticket_state()

        await orchestrator._execute_action_step(
            ActionStep(instance_id="c1", action_kind="create", connector="jira"), ticket_state
        )
        await orchestrator._execute_action_step(
            ActionStep(instance_id="c2", action_kind="create", connector="jira"), ticket_state
        )

        # Repeatable: a per-step-type node could not do this; the generic dispatch can.
        assert jira_service.invocation_count == 2
        # Last write wins per connector.
        assert ticket_state.created_refs["jira"]["key"] == "INT-2"


@pytest.mark.asyncio
async def test_registered_connector_adapter_runs_and_records_its_created_ref():
    """GIVEN a registered GitHub adapter WHEN a Create→GitHub action runs THEN its ref is recorded."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        github_adapter = _RecordingGitHubAdapter()
        orchestrator = _build_dispatch_orchestrator(
            temporary_directory, adapters={"github": github_adapter}
        )
        ticket_state = _build_ready_ticket_state()

        await orchestrator._execute_action_step(
            ActionStep(instance_id="g1", action_kind="create", connector="github", config={"repo": "acme/repo"}),
            ticket_state,
        )

        assert github_adapter.create_configs == [{"repo": "acme/repo"}]
        assert ticket_state.created_refs["github"] == {
            "key": "42",
            "url": "https://github.com/acme/repo/issues/42",
        }


@pytest.mark.asyncio
async def test_unwired_connector_action_raises_unsupported_error():
    """GIVEN no adapter for a pair WHEN that action runs THEN a clear UnsupportedConnectorActionError is raised."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        orchestrator = _build_dispatch_orchestrator(temporary_directory)
        ticket_state = _build_ready_ticket_state()

        with pytest.raises(UnsupportedConnectorActionError):
            await orchestrator._execute_action_step(
                ActionStep(instance_id="x1", action_kind="writeback", connector="github"), ticket_state
            )


@pytest.mark.asyncio
async def test_action_steps_node_runs_full_ready_path_and_sets_completed():
    """GIVEN a composed ready path WHEN the action node runs THEN every step runs and status is COMPLETED."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        github_adapter = _RecordingGitHubAdapter()
        blueprint = WorkflowBlueprintConfig.from_dict(
            {
                "pipeline_steps": ["intake", "validation", "jira_create", "servicenow_writeback"],
                "is_not_ready_path_enabled": False,
                "ready_path_steps": ["jira_create", "servicenow_writeback"],
                "not_ready_path_steps": [],
                "action_steps": [
                    {"instance_id": "g1", "action_kind": "create", "connector": "github", "config": {}},
                    {"instance_id": "c1", "action_kind": "create", "connector": "jira", "config": {}},
                    {"instance_id": "w1", "action_kind": "writeback", "connector": "servicenow", "config": {}},
                ],
            }
        )
        servicenow_outbound = StaticServiceNowOutboundStub()
        orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=StaticAsyncService([]),
            validator_service=StaticAsyncService([]),
            gap_service=StaticAsyncService([]),
            jira_service=StaticAsyncService(
                [{"success": True, "jira_content": _build_minimal_jira_content("x"), "jira_issue_id": "INT-7",
                  "jira_issue_url": "https://example.atlassian.net/browse/INT-7"}]
            ),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=temporary_directory),
            servicenow_outbound=servicenow_outbound,
            workflow_blueprint=blueprint,
            connector_action_adapters={"github": github_adapter},
        )
        graph_state = {"run_id": "run-900", "ticket_state": _build_ready_ticket_state()}

        result_state = await orchestrator._run_graph_action_steps_node(graph_state)

        ticket_state = result_state["ticket_state"]
        assert result_state["route_name"] == "ready_path"
        assert ticket_state.workflow_status == WorkflowStatus.COMPLETED
        assert ticket_state.created_refs["github"]["key"] == "42"
        assert ticket_state.created_refs["jira"]["key"] == "INT-7"
        # ServiceNow writeback fired against the originating ticket using the Jira ref.
        assert servicenow_outbound.mark_ready_invocations[0]["jira_issue_id"] == "INT-7"
