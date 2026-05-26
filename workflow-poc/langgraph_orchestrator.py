"""
Thin LangGraph-style workflow orchestration and state management layer.

This module manages state persistence, conditional routing, and interrupt/resume
behavior while keeping domain logic in independent agent services.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from typing import Any, Optional, Protocol
from uuid import uuid4

from hitl_coordinator import HITLCoordinator
from observability import WorkflowObservabilityTracer
from schemas import (
    GapAnalysisResult,
    JiraContent,
    NormalizedTicketData,
    TicketState,
    ValidationResult,
    WorkflowStatus,
)


class ExternalStateCheckpointer(Protocol):
    """Protocol for external state storage used by the orchestrator."""

    def save_state(self, run_id: str, state_payload: dict[str, Any]) -> None:
        """Persist workflow state for a run identifier."""

    def load_state(self, run_id: str) -> Optional[dict[str, Any]]:
        """Load persisted workflow state for a run identifier."""


@dataclass
class WorkflowExecutionResult:
    """Result metadata returned for each orchestration run or resume call."""

    run_id: str
    route_name: str
    is_interrupted: bool
    checkpoint_id: Optional[str]
    ticket_state: TicketState


class FileStateCheckpointer:
    """File-backed external checkpointer for workflow state persistence."""

    def __init__(self, checkpoint_directory: str = ".workflow_state"):
        self.checkpoint_directory = checkpoint_directory
        os.makedirs(self.checkpoint_directory, exist_ok=True)

    def save_state(self, run_id: str, state_payload: dict[str, Any]) -> None:
        state_file_path = os.path.join(self.checkpoint_directory, f"{run_id}.json")
        with open(state_file_path, "w", encoding="utf-8") as state_file:
            json.dump(state_payload, state_file, indent=2)

    def load_state(self, run_id: str) -> Optional[dict[str, Any]]:
        state_file_path = os.path.join(self.checkpoint_directory, f"{run_id}.json")
        if not os.path.exists(state_file_path):
            return None
        with open(state_file_path, "r", encoding="utf-8") as state_file:
            return json.load(state_file)


class LangGraphWorkflowOrchestrator:
    """State-driven orchestrator with ready/not-ready routing and HITL resume support."""

    def __init__(
        self,
        intake_service: Any,
        validator_service: Any,
        gap_service: Any,
        jira_service: Any,
        state_checkpointer: ExternalStateCheckpointer,
        hitl_coordinator: Optional[HITLCoordinator] = None,
        observability_tracer: Optional[WorkflowObservabilityTracer] = None,
    ):
        self.intake_service = intake_service
        self.validator_service = validator_service
        self.gap_service = gap_service
        self.jira_service = jira_service
        self.state_checkpointer = state_checkpointer
        self.hitl_coordinator = hitl_coordinator
        self.observability_tracer = observability_tracer or WorkflowObservabilityTracer.from_environment()

    async def run_workflow(self, ticket_identifier: str) -> WorkflowExecutionResult:
        run_id = self._create_run_id()
        ticket_state = self._create_initial_state(ticket_identifier=ticket_identifier)
        self._emit_trace_event(run_id, "WORKFLOW_STARTED", "ORCHESTRATION", {"ticket_id": ticket_identifier})
        try:
            await self._run_intake_phase(ticket_state)
            await self._run_validation_phase(ticket_state)
            if ticket_state.is_ready:
                await self._run_jira_phase(ticket_state)
                await self._persist_state(run_id, ticket_state)
                self._emit_trace_event(run_id, "WORKFLOW_COMPLETED", "ORCHESTRATION", {"route": "ready_path"})
                return WorkflowExecutionResult(run_id, "ready_path", False, None, ticket_state)
            checkpoint_id = await self._run_not_ready_phase(run_id, ticket_state)
            self._emit_trace_event(
                run_id,
                "WORKFLOW_INTERRUPTED",
                "ORCHESTRATION",
                {"route": "not_ready_path", "checkpoint_id": checkpoint_id},
            )
            return WorkflowExecutionResult(run_id, "not_ready_path", True, checkpoint_id, ticket_state)
        except Exception as workflow_error:
            self._set_error_state(ticket_state, error_phase="ORCHESTRATION", error_message=str(workflow_error))
            await self._persist_state(run_id, ticket_state)
            self._emit_trace_event(
                run_id,
                "WORKFLOW_FAILED",
                "ORCHESTRATION",
                {"error_message": str(workflow_error)},
            )
            return WorkflowExecutionResult(run_id, "error_path", False, None, ticket_state)

    async def resume_workflow(
        self,
        run_id: str,
        product_owner_response_text: str,
    ) -> WorkflowExecutionResult:
        persisted_state_payload = self.state_checkpointer.load_state(run_id)
        if persisted_state_payload is None:
            raise ValueError(f"No persisted workflow state found for run_id '{run_id}'.")

        ticket_state = TicketState.model_validate(persisted_state_payload)
        if ticket_state.workflow_status != WorkflowStatus.WAITING_PO_INPUT:
            raise ValueError("Workflow is not in WAITING_PO_INPUT state and cannot be resumed.")

        ticket_state.po_responses = product_owner_response_text
        self._emit_trace_event(run_id, "WORKFLOW_RESUMED", "HITL", {"has_po_response": bool(product_owner_response_text)})
        await self._run_validation_phase(ticket_state)
        if ticket_state.is_ready:
            await self._run_jira_phase(ticket_state)
            await self._persist_state(run_id, ticket_state)
            self._emit_trace_event(run_id, "WORKFLOW_COMPLETED", "ORCHESTRATION", {"route": "ready_path"})
            return WorkflowExecutionResult(run_id, "ready_path", False, None, ticket_state)

        checkpoint_id = await self._run_not_ready_phase(run_id, ticket_state)
        self._emit_trace_event(
            run_id,
            "WORKFLOW_INTERRUPTED",
            "ORCHESTRATION",
            {"route": "not_ready_path", "checkpoint_id": checkpoint_id},
        )
        return WorkflowExecutionResult(run_id, "not_ready_path", True, checkpoint_id, ticket_state)

    async def _run_intake_phase(self, ticket_state: TicketState) -> None:
        ticket_state.workflow_status = WorkflowStatus.NORMALIZING
        intake_response = await self.intake_service.process_request(
            {"ticket_id": ticket_state.ticket_id, "fetch_raw_data": False, "raw_ticket_payload": self._build_fallback_raw_ticket(ticket_state.ticket_id)}
        )
        if not intake_response.get("success"):
            self._set_error_state(ticket_state, "INTAKE", intake_response.get("error_message", "Intake failed"))
            raise RuntimeError(ticket_state.error_message or "Intake failed")

        normalized_data_payload = intake_response["normalized_data"]
        normalized_data = NormalizedTicketData.model_validate(normalized_data_payload)
        ticket_state.normalized_data = normalized_data
        ticket_state.raw_title = normalized_data.title
        ticket_state.raw_description = normalized_data.description
        ticket_state.workflow_status = WorkflowStatus.INTAKE
        self._append_audit_entry(ticket_state, "INTAKE_COMPLETE", "Ticket normalized successfully.")
        self._emit_trace_event(
            ticket_state.ticket_id,
            "INTAKE_COMPLETE",
            "INTAKE",
            {"title": normalized_data.title},
        )

    async def _run_validation_phase(self, ticket_state: TicketState) -> None:
        ticket_state.workflow_status = WorkflowStatus.VALIDATING
        validator_request_payload = {
            "raw_title": ticket_state.raw_title,
            "raw_description": self._build_validation_description(ticket_state),
            "normalized_data": self._normalized_data_to_dict(ticket_state),
        }
        validator_response = await self.validator_service.process_request(validator_request_payload)
        if not validator_response.get("success"):
            self._set_error_state(ticket_state, "VALIDATION", validator_response.get("error_message", "Validation failed"))
            raise RuntimeError(ticket_state.error_message or "Validation failed")

        validation_result_payload = validator_response["validation_result"]
        validation_result = ValidationResult.model_validate(validation_result_payload)
        ticket_state.validation_result = validation_result
        ticket_state.validation_timestamp = self._create_timestamp()
        ticket_state.is_ready = validation_result.is_ready
        ticket_state.missing_requirements = list(validation_result.missing_criteria)
        ticket_state.workflow_status = WorkflowStatus.READY if validation_result.is_ready else WorkflowStatus.NOT_READY
        self._append_audit_entry(ticket_state, "VALIDATION_COMPLETE", validation_result.justification)
        self._emit_trace_event(
            ticket_state.ticket_id,
            "VALIDATION_COMPLETE",
            "VALIDATION",
            {
                "is_ready": validation_result.is_ready,
                "missing_requirements": list(validation_result.missing_criteria),
            },
        )

    async def _run_not_ready_phase(self, run_id: str, ticket_state: TicketState) -> str:
        gap_response = await self.gap_service.process_request(
            {
                "ticket_title": ticket_state.raw_title,
                "ticket_description": ticket_state.raw_description,
                "missing_criteria": ticket_state.missing_requirements,
            }
        )
        if not gap_response.get("success"):
            self._set_error_state(ticket_state, "GAP_ANALYSIS", gap_response.get("error_message", "Gap analysis failed"))
            raise RuntimeError(ticket_state.error_message or "Gap analysis failed")

        gap_analysis = GapAnalysisResult.model_validate(gap_response["gap_analysis"])
        ticket_state.gap_analysis = gap_analysis
        ticket_state.po_questions = [question.question_text for question in gap_analysis.questions]
        ticket_state.workflow_status = WorkflowStatus.WAITING_PO_INPUT
        checkpoint_id = self._create_interrupt_checkpoint(ticket_state)
        self._append_audit_entry(ticket_state, "INTERRUPT_FOR_PO_INPUT", f"Checkpoint: {checkpoint_id}")
        self._emit_trace_event(
            run_id,
            "GAP_QUESTIONS_GENERATED",
            "GAP_ANALYSIS",
            {"question_count": len(ticket_state.po_questions), "checkpoint_id": checkpoint_id},
        )
        await self._persist_state(run_id, ticket_state)
        return checkpoint_id

    async def _run_jira_phase(self, ticket_state: TicketState) -> None:
        ticket_state.workflow_status = WorkflowStatus.CREATING_JIRA
        normalized_data_payload = self._normalized_data_to_dict(ticket_state) or {}
        additional_metadata = normalized_data_payload.get("additional_metadata", {})
        jira_project_key = additional_metadata.get("jira_project_key")
        jira_response = await self.jira_service.process_request(
            {
                "normalized_data": normalized_data_payload,
                "validation_result": ticket_state.validation_result.model_dump() if ticket_state.validation_result else {},
                "po_responses": ticket_state.po_responses,
                "project_key": jira_project_key,
                "create_issue": True,
            }
        )
        if not jira_response.get("success"):
            self._set_error_state(ticket_state, "JIRA_CREATION", jira_response.get("error_message", "Jira creation failed"))
            raise RuntimeError(ticket_state.error_message or "Jira creation failed")

        ticket_state.jira_content = JiraContent.model_validate(jira_response["jira_content"])
        ticket_state.jira_issue_id = jira_response.get("jira_issue_id")
        ticket_state.jira_issue_url = jira_response.get("jira_issue_url")
        ticket_state.jira_creation_timestamp = self._create_timestamp()
        ticket_state.workflow_status = WorkflowStatus.COMPLETED
        self._append_audit_entry(
            ticket_state,
            "JIRA_COMPLETE",
            (
                f"Developer-ready Jira content generated and issue created: {ticket_state.jira_issue_id}."
                if ticket_state.jira_issue_id
                else "Developer-ready Jira content generated."
            ),
        )
        self._emit_trace_event(
            ticket_state.ticket_id,
            "JIRA_COMPLETE",
            "JIRA_CREATION",
            {"jira_issue_id": ticket_state.jira_issue_id, "has_issue_url": bool(ticket_state.jira_issue_url)},
        )

    async def _persist_state(self, run_id: str, ticket_state: TicketState) -> None:
        ticket_state.updated_timestamp = self._create_timestamp()
        self.state_checkpointer.save_state(run_id, ticket_state.model_dump())

    def _create_initial_state(self, ticket_identifier: str) -> TicketState:
        timestamp = self._create_timestamp()
        return TicketState(
            ticket_id=ticket_identifier,
            raw_title="",
            raw_description="",
            created_timestamp=timestamp,
            updated_timestamp=timestamp,
        )

    def _create_interrupt_checkpoint(self, ticket_state: TicketState) -> str:
        if self.hitl_coordinator is None:
            return f"checkpoint_{uuid4().hex[:12]}"
        checkpoint = self.hitl_coordinator.create_checkpoint(
            task_name="waiting_po_input",
            agent_role="LangGraphOrchestrator",
            task_output=ticket_state.model_dump_json(),
            requires_approval=True,
        )
        return checkpoint.checkpoint_id

    def _set_error_state(self, ticket_state: TicketState, error_phase: str, error_message: str) -> None:
        ticket_state.workflow_status = WorkflowStatus.ERROR
        ticket_state.error_phase = error_phase
        ticket_state.error_message = error_message
        self._append_audit_entry(ticket_state, "ERROR", f"{error_phase}: {error_message}")
        self._emit_trace_event(
            ticket_state.ticket_id,
            "WORKFLOW_ERROR",
            error_phase,
            {"error_message": error_message},
        )

    def _append_audit_entry(self, ticket_state: TicketState, event_name: str, details: str) -> None:
        ticket_state.audit_log.append(
            {"timestamp": self._create_timestamp(), "event": event_name, "details": details}
        )

    def _build_validation_description(self, ticket_state: TicketState) -> str:
        if not ticket_state.po_responses:
            return ticket_state.raw_description
        return f"{ticket_state.raw_description}\n\nProduct Owner Responses:\n{ticket_state.po_responses}"

    def _normalized_data_to_dict(self, ticket_state: TicketState) -> Optional[dict[str, Any]]:
        if ticket_state.normalized_data is None:
            return None
        if isinstance(ticket_state.normalized_data, dict):
            return ticket_state.normalized_data
        return ticket_state.normalized_data.model_dump()

    def _build_fallback_raw_ticket(self, ticket_identifier: str) -> dict[str, Any]:
        return {
            "sys_id": ticket_identifier,
            "number": ticket_identifier,
            "short_description": f"Ticket {ticket_identifier}",
            "description": "Business value: workflow orchestration reliability.",
            "priority": "3",
            "category": "workflow",
            "caller_id": {"display_value": "Workflow Requester"},
            "u_requester_role": "Product Owner",
        }

    def _create_run_id(self) -> str:
        return f"run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}_{uuid4().hex[:8]}"

    def _create_timestamp(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def _emit_trace_event(
        self,
        trace_id: str,
        event_name: str,
        workflow_phase: str,
        event_details: Optional[dict[str, Any]] = None,
    ) -> None:
        self.observability_tracer.emit_event(
            trace_id=trace_id,
            event_name=event_name,
            workflow_phase=workflow_phase,
            event_details=event_details or {},
        )
