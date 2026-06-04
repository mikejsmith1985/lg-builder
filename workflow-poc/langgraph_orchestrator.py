"""
Thin LangGraph-style workflow orchestration and state management layer.

This module manages state persistence, conditional routing, and interrupt/resume
behavior while keeping domain logic in independent agent services.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
import sqlite3
from contextlib import closing
from typing import Any, Optional, Protocol, TypedDict
from uuid import uuid4

logger = logging.getLogger(__name__)

from intake_logic import ServiceNowApiError
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt
from hitl_coordinator import HITLCoordinator
from observability import WorkflowObservabilityTracer, set_current_workflow_trace_id
from admin_console_models import (
    LOG_EVENT_DOR_VALIDATION,
    LOG_EVENT_GAP_ANALYSIS,
    LOG_EVENT_HITL_CHECKPOINT,
    LOG_EVENT_WORKFLOW_COMPLETED,
    LOG_EVENT_WORKFLOW_FAILED,
    LOG_EVENT_WORKFLOW_RESUMED,
    LOG_EVENT_WORKFLOW_STARTED,
    LOG_LEVEL_ERROR,
    LOG_LEVEL_INFO,
    LOG_LEVEL_SUCCESS,
    LOG_LEVEL_WARNING,
    WORKFLOW_STEP_GAP_ANALYSIS,
    WORKFLOW_STEP_HITL_PAUSE,
    WORKFLOW_STEP_INTAKE,
    WORKFLOW_STEP_JIRA_CREATE,
    WORKFLOW_STEP_SERVICENOW_WRITEBACK,
    WORKFLOW_STEP_VALIDATION,
    ActionStep,
    WorkflowBlueprintConfig,
    WorkflowExecutionLogEntry,
)
from connector_action_adapters import (
    ACTION_CONNECTOR_JIRA,
    ACTION_CONNECTOR_SERVICENOW,
    ACTION_KIND_CREATE,
    ACTION_KIND_WRITEBACK,
    ActionResult,
    ConnectorActionAdapter,
    UnsupportedConnectorActionError,
)
from workflow_step_catalog import STEP_CATALOG, step_node_mapping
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


class OrchestrationGraphState(TypedDict, total=False):
    """State payload exchanged between nodes in the compiled LangGraph workflow."""

    run_id: str
    ticket_state: TicketState
    route_name: str
    is_interrupted: bool
    interruption_checkpoint_id: Optional[str]
    intake_fetch_raw_data: bool
    intake_raw_ticket_payload: Optional[dict[str, Any]]
    should_skip_intake: bool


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


class SQLiteStateCheckpointer:
    """SQLite-backed external checkpointer for restart-safe workflow state persistence."""

    def __init__(self, database_path: str = os.path.join(".workflow_state", "workflow_state.sqlite3")):
        self.database_path = database_path
        database_directory = os.path.dirname(self.database_path)
        if database_directory:
            os.makedirs(database_directory, exist_ok=True)
        self._initialize_database()

    def _initialize_database(self) -> None:
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_state (
                    run_id TEXT PRIMARY KEY,
                    state_payload TEXT NOT NULL,
                    updated_timestamp TEXT NOT NULL
                )
                """
            )
            database_connection.commit()

    def save_state(self, run_id: str, state_payload: dict[str, Any]) -> None:
        serialized_state_payload = json.dumps(state_payload)
        updated_timestamp = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO workflow_state (run_id, state_payload, updated_timestamp)
                VALUES (?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    state_payload = excluded.state_payload,
                    updated_timestamp = excluded.updated_timestamp
                """,
                (run_id, serialized_state_payload, updated_timestamp),
            )
            database_connection.commit()

    def load_state(self, run_id: str) -> Optional[dict[str, Any]]:
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT state_payload FROM workflow_state WHERE run_id = ?",
                (run_id,),
            ).fetchone()
        if selected_row is None:
            return None
        return json.loads(selected_row[0])


_PO_APPROVAL_PREFIXES = ("approve", "approved", "lgtm", "looks good", "go ahead", "proceed")

# How many Product Owner clarification cycles a ticket may go through before the workflow
# stops re-questioning and parks the ticket as BLOCKED for senior/human review. Without this
# bound a ticket whose answers never satisfy the Definition of Ready loops forever, posting a
# fresh checkpoint and burning LLM tokens on every cycle. Three rounds is generous for a real
# Product Owner conversation while still guaranteeing the loop terminates.
MAX_CLARIFICATION_ROUNDS = 3

# Name of the single generic graph node that runs the blueprint's ordered action steps on the
# ready path. One node (rather than one node per action) is what makes actions repeatable — the
# same connector/action can appear many times in one flow.
ACTION_STEPS_NODE_NAME = "action_steps_node"


def _is_explicit_po_approval(po_response_text: str) -> bool:
    """Return True when a PO reply is an unambiguous explicit approval.

    Detects common approval phrases so the orchestrator can bypass keyword-based
    re-validation on resume — "Approve, looks good" contains no DoR keywords and
    would otherwise cause an infinite HITL loop.
    """
    normalized_response_text = po_response_text.strip().lower()
    return any(
        normalized_response_text.startswith(approval_prefix)
        for approval_prefix in _PO_APPROVAL_PREFIXES
    )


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
        servicenow_outbound: Optional[Any] = None,
        observability_tracer: Optional[WorkflowObservabilityTracer] = None,
        workflow_blueprint: Optional[WorkflowBlueprintConfig] = None,
        admin_console_store: Optional[Any] = None,
        connector_action_adapters: Optional[dict[str, ConnectorActionAdapter]] = None,
        workflow_checkpointer: Optional[BaseCheckpointSaver] = None,
    ):
        self.intake_service = intake_service
        self.validator_service = validator_service
        self.gap_service = gap_service
        self.jira_service = jira_service
        self.state_checkpointer = state_checkpointer
        self.hitl_coordinator = hitl_coordinator
        self.servicenow_outbound = servicenow_outbound
        self.observability_tracer = observability_tracer or WorkflowObservabilityTracer.from_environment()
        self.workflow_blueprint = workflow_blueprint or WorkflowBlueprintConfig.default()
        # Optional admin console store: stamps stop events resolved on auto-reject AND
        # records execution-log entries for the live observability timeline.
        self.admin_console_store = admin_console_store
        # Registry of pluggable connector adapters keyed by connector name. New connectors (GitHub
        # in Phase 2) register here; the Jira-create and ServiceNow-writeback pairs the default
        # workflow uses are dispatched directly to the existing phase methods for byte-for-byte
        # identical behavior, so the registry starts empty and is extended per phase.
        self.connector_action_adapters: dict[str, ConnectorActionAdapter] = dict(
            connector_action_adapters or {}
        )
        # Optional LangGraph-native checkpointer. When provided, the graph is compiled with it and
        # every run is scoped to thread_id == run_id, so workflow state persists natively per
        # super-step (durable execution). When absent, the graph compiles exactly as before — this
        # keeps the refactor incremental and the no-checkpointer path byte-for-byte unchanged.
        self.workflow_checkpointer = workflow_checkpointer
        self.compiled_workflow_graph = self._create_compiled_workflow_graph()

    def _record_log(
        self,
        ticket_id: str,
        level: str,
        event_type: str,
        message: str,
        checkpoint_id: str | None = None,
        actor: str | None = None,
        detail: dict | None = None,
    ) -> None:
        """Write one execution log entry — always non-fatal."""
        if self.admin_console_store is None:
            return
        try:
            self.admin_console_store.record_execution_log_entry(
                WorkflowExecutionLogEntry(
                    ticket_id=ticket_id,
                    level=level,
                    event_type=event_type,
                    message=message,
                    checkpoint_id=checkpoint_id,
                    actor="system",
                    detail=detail or {},
                )
            )
        except Exception as log_error:
            logger.debug("Execution log write failed: %s", log_error)

    async def run_workflow(
        self,
        ticket_identifier: str,
        intake_fetch_raw_data: bool = False,
        intake_raw_ticket_payload: Optional[dict[str, Any]] = None,
    ) -> WorkflowExecutionResult:
        run_id = self._create_run_id()
        # Publish run_id into the context so LLM generation spans are nested under this trace.
        set_current_workflow_trace_id(run_id)
        ticket_state = self._create_initial_state(ticket_identifier=ticket_identifier)
        self._emit_trace_event(run_id, "WORKFLOW_STARTED", "ORCHESTRATION", {"ticket_id": ticket_identifier})
        self._record_log(ticket_identifier, LOG_LEVEL_INFO, LOG_EVENT_WORKFLOW_STARTED,
                         f"Workflow started for {ticket_identifier}")
        try:
            initial_graph_state: OrchestrationGraphState = {
                "run_id": run_id,
                "ticket_state": ticket_state,
                "route_name": "error_path",
                "is_interrupted": False,
                "interruption_checkpoint_id": None,
                "intake_fetch_raw_data": intake_fetch_raw_data,
                "intake_raw_ticket_payload": intake_raw_ticket_payload,
                "should_skip_intake": False,
            }
            final_graph_state = await self.compiled_workflow_graph.ainvoke(
                initial_graph_state, config=self._build_thread_config(run_id)
            )
            return await self._finalize_invocation(run_id, final_graph_state)
        except Exception as workflow_error:
            self._set_error_state(ticket_state, error_phase="ORCHESTRATION", error_message=str(workflow_error))
            await self._persist_state(run_id, ticket_state)
            self._emit_trace_event(
                run_id,
                "WORKFLOW_FAILED",
                "ORCHESTRATION",
                {"error_message": str(workflow_error)},
            )
            self._record_log(
                ticket_state.ticket_id, LOG_LEVEL_ERROR, LOG_EVENT_WORKFLOW_FAILED,
                f"Workflow error: {str(workflow_error)[:200]}",
                detail={"error": str(workflow_error)},
            )
            return WorkflowExecutionResult(run_id, "error_path", False, None, ticket_state)

    async def resume_workflow(
        self,
        run_id: str,
        product_owner_response_text: str,
    ) -> WorkflowExecutionResult:
        # Re-establish the trace ID context for the resumed run so LLM spans link to the same trace.
        set_current_workflow_trace_id(run_id)
        # Native path: resume the suspended thread in place with Command(resume=…). Legacy path
        # (no checkpointer): load custom state, rebuild, and re-invoke the graph from the top.
        if self.workflow_checkpointer is not None:
            return await self._resume_workflow_native(run_id, product_owner_response_text)
        return await self._resume_workflow_legacy(run_id, product_owner_response_text)

    async def _resume_workflow_native(
        self,
        run_id: str,
        product_owner_response_text: str,
    ) -> WorkflowExecutionResult:
        """Resume a natively-suspended run from its interrupt with the Product Owner's answer.

        The graph thread (thread_id == run_id) is paused at the HITL pause node; passing
        ``Command(resume=answer)`` returns that answer from ``interrupt()`` and continues execution
        from that exact point — re-validating in-graph rather than replaying from the top. The
        clarification bookkeeping is applied inside the pause node when ``interrupt()`` returns.
        """
        thread_config = self._build_thread_config(run_id)
        # Read the suspended state purely to emit the same resume observability the legacy path did.
        pre_resume_snapshot = await self.compiled_workflow_graph.aget_state(thread_config)
        pre_resume_ticket_state = pre_resume_snapshot.values.get("ticket_state")
        cycle_number = (
            pre_resume_ticket_state.clarification_round + 1 if pre_resume_ticket_state is not None else 1
        )
        resume_ticket_id = pre_resume_ticket_state.ticket_id if pre_resume_ticket_state is not None else run_id
        logger.info("HITL native resume received for run_id=%s (cycle %d)", run_id, cycle_number)
        self._emit_trace_event(
            run_id,
            "PO_RESPONSE_RECEIVED",
            "HITL",
            {"cycle": cycle_number, "response_length": len(product_owner_response_text)},
        )
        self._emit_trace_event(run_id, "WORKFLOW_RESUMED", "HITL", {"has_po_response": bool(product_owner_response_text)})
        self._record_log(
            resume_ticket_id, LOG_LEVEL_INFO, LOG_EVENT_WORKFLOW_RESUMED,
            f"Workflow resumed — HITL cycle {cycle_number} PO response received "
            f"({len(product_owner_response_text)} chars)",
            detail={"cycle": cycle_number, "response_preview": product_owner_response_text[:300]},
        )
        try:
            final_graph_state = await self.compiled_workflow_graph.ainvoke(
                Command(resume=product_owner_response_text), config=thread_config
            )
            return await self._finalize_invocation(run_id, final_graph_state)
        except Exception as workflow_error:
            # Recover the latest known state from the checkpointer so the error result is meaningful.
            error_snapshot = await self.compiled_workflow_graph.aget_state(thread_config)
            ticket_state = error_snapshot.values.get("ticket_state") or self._create_initial_state(resume_ticket_id)
            self._set_error_state(ticket_state, error_phase="ORCHESTRATION", error_message=str(workflow_error))
            await self._persist_state(run_id, ticket_state)
            self._emit_trace_event(run_id, "WORKFLOW_FAILED", "ORCHESTRATION", {"error_message": str(workflow_error)})
            return WorkflowExecutionResult(run_id, "error_path", False, None, ticket_state)

    async def _resume_workflow_legacy(
        self,
        run_id: str,
        product_owner_response_text: str,
    ) -> WorkflowExecutionResult:
        """Legacy resume (no checkpointer): load custom state and re-invoke the graph from the top."""
        persisted_state_payload = self.state_checkpointer.load_state(run_id)
        if persisted_state_payload is None:
            raise ValueError(f"No persisted workflow state found for run_id '{run_id}'.")

        ticket_state = TicketState.model_validate(persisted_state_payload)
        if ticket_state.workflow_status != WorkflowStatus.WAITING_PO_INPUT:
            raise ValueError("Workflow is not in WAITING_PO_INPUT state and cannot be resumed.")

        # Fold the answer into state (append, count the cycle, audit) — same bookkeeping the native
        # path does inside the pause node when interrupt() returns.
        self._apply_po_response_to_state(ticket_state, product_owner_response_text)
        cycle_number = ticket_state.po_responses.count("---") + 1 if ticket_state.po_responses else 1
        logger.info(
            "HITL resume received for run_id=%s; po_responses length=%d",
            run_id,
            len(ticket_state.po_responses),
        )
        self._emit_trace_event(
            run_id,
            "PO_RESPONSE_RECEIVED",
            "HITL",
            {"cycle": cycle_number, "response_length": len(product_owner_response_text)},
        )
        self._emit_trace_event(run_id, "WORKFLOW_RESUMED", "HITL", {"has_po_response": bool(product_owner_response_text)})
        self._record_log(
            ticket_state.ticket_id, LOG_LEVEL_INFO, LOG_EVENT_WORKFLOW_RESUMED,
            f"Workflow resumed — HITL cycle {cycle_number} PO response received "
            f"({len(product_owner_response_text)} chars)",
            detail={"cycle": cycle_number, "response_preview": product_owner_response_text[:300]},
        )
        try:
            resume_graph_state: OrchestrationGraphState = {
                "run_id": run_id,
                "ticket_state": ticket_state,
                "route_name": "error_path",
                "is_interrupted": False,
                "interruption_checkpoint_id": None,
                "intake_fetch_raw_data": False,
                "intake_raw_ticket_payload": None,
                "should_skip_intake": True,
            }
            final_graph_state = await self.compiled_workflow_graph.ainvoke(
                resume_graph_state, config=self._build_thread_config(run_id)
            )
            return await self._finalize_invocation(run_id, final_graph_state)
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

    async def _finalize_invocation(
        self,
        run_id: str,
        final_graph_state: OrchestrationGraphState,
    ) -> WorkflowExecutionResult:
        """Turn a finished/suspended graph invocation into a WorkflowExecutionResult.

        Handles all three terminal shapes uniformly for both run and resume:
        - **Native interrupt** — the graph suspended at ``interrupt()`` (a ``__interrupt__`` marker
          is present). The Review Queue checkpoint + PO notification are created here, exactly once
          per suspension, via the shared ``_run_hitl_pause_phase`` (which also persists to the
          custom checkpointer for belt-and-suspenders parity with the runner machinery).
        - **Legacy interrupt** — the flag-based pause set ``is_interrupted`` and already created its
          checkpoint inside the node; the graph ran to END.
        - **Completion / failure** — ready path persists + logs success; anything else persists +
          logs failure (unchanged from the original behavior, including the blocked path).
        """
        native_interrupt = final_graph_state.get("__interrupt__")
        if native_interrupt:
            interrupted_ticket_state = final_graph_state["ticket_state"]
            checkpoint_id = await self._run_hitl_pause_phase(run_id, interrupted_ticket_state)
            self._emit_trace_event(
                run_id,
                "WORKFLOW_INTERRUPTED",
                "ORCHESTRATION",
                {"route": "not_ready_path", "checkpoint_id": checkpoint_id},
            )
            return WorkflowExecutionResult(
                run_id=run_id,
                route_name="not_ready_path",
                is_interrupted=True,
                checkpoint_id=checkpoint_id,
                ticket_state=interrupted_ticket_state,
            )

        finalized_ticket_state = final_graph_state["ticket_state"]
        finalized_route_name = final_graph_state.get("route_name", "error_path")
        was_interrupted = final_graph_state.get("is_interrupted", False)
        final_checkpoint_id = final_graph_state.get("interruption_checkpoint_id")

        if finalized_route_name == "ready_path":
            await self._persist_state(run_id, finalized_ticket_state)
            self._emit_trace_event(run_id, "WORKFLOW_COMPLETED", "ORCHESTRATION", {"route": "ready_path"})
            self._record_log(
                finalized_ticket_state.ticket_id, LOG_LEVEL_SUCCESS, LOG_EVENT_WORKFLOW_COMPLETED,
                f"Workflow completed — Jira {finalized_ticket_state.jira_issue_id or 'ticket'} created",
                detail={"jira_id": finalized_ticket_state.jira_issue_id,
                        "jira_url": finalized_ticket_state.jira_issue_url},
            )
        elif was_interrupted:
            self._emit_trace_event(
                run_id,
                "WORKFLOW_INTERRUPTED",
                "ORCHESTRATION",
                {"route": "not_ready_path", "checkpoint_id": final_checkpoint_id},
            )
        else:
            await self._persist_state(run_id, finalized_ticket_state)
            self._emit_trace_event(run_id, "WORKFLOW_FAILED", "ORCHESTRATION", {"route": finalized_route_name})
            self._record_log(
                finalized_ticket_state.ticket_id, LOG_LEVEL_ERROR, LOG_EVENT_WORKFLOW_FAILED,
                f"Workflow failed on {finalized_route_name}",
                detail={"error": finalized_ticket_state.error_message},
            )

        return WorkflowExecutionResult(
            run_id=run_id,
            route_name=finalized_route_name,
            is_interrupted=was_interrupted,
            checkpoint_id=final_checkpoint_id,
            ticket_state=finalized_ticket_state,
        )

    async def _run_intake_phase(
        self,
        ticket_state: TicketState,
        intake_fetch_raw_data: bool,
        intake_raw_ticket_payload: Optional[dict[str, Any]],
    ) -> None:
        ticket_state.workflow_status = WorkflowStatus.NORMALIZING
        intake_response = await self.intake_service.process_request(
            {
                "ticket_id": ticket_state.ticket_id,
                "fetch_raw_data": intake_fetch_raw_data,
                "raw_ticket_payload": intake_raw_ticket_payload
                if intake_raw_ticket_payload is not None
                else self._build_fallback_raw_ticket(ticket_state.ticket_id),
            }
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

    def _create_compiled_workflow_graph(self):
        # Node identity and wiring are derived from the single-source-of-truth step
        # catalog: each catalog step contributes one graph node bound to its node method.
        # Adding a step is a catalog entry + its node method — no edits here.
        step_id_to_node_name = step_node_mapping()
        ready_path_node_names = [
            step_id_to_node_name[step_id]
            for step_id in self.workflow_blueprint.ready_path_steps
            if step_id in step_id_to_node_name
        ]
        not_ready_path_node_names = [
            step_id_to_node_name[step_id]
            for step_id in self.workflow_blueprint.not_ready_path_steps
            if step_id in step_id_to_node_name
        ]
        workflow_graph = StateGraph(OrchestrationGraphState)
        for descriptor in STEP_CATALOG.values():
            # Deferred steps (e.g. close-on-production) run via a trigger, not the graph.
            if not descriptor.runs_in_pipeline_graph:
                continue
            workflow_graph.add_node(descriptor.node_name, getattr(self, descriptor.node_method))
        # The ready path is now a single generic node that runs the ordered, composable action
        # steps on the shared ticket state — this is what lets "Create -> Jira" and "Create ->
        # GitHub" and two Writebacks coexist in one flow (a per-step-type node could not repeat).
        workflow_graph.add_node(ACTION_STEPS_NODE_NAME, self._run_graph_action_steps_node)
        # Control nodes are not configurable steps, so they stay hardwired.
        workflow_graph.add_node("error_node", self._run_graph_error_node)
        workflow_graph.add_node("blocked_node", self._run_graph_blocked_node)
        workflow_graph.set_entry_point("intake_node")
        workflow_graph.add_edge("intake_node", "validation_node")
        # Prefer the composable action list for the ready path; fall back to the legacy per-step
        # node chain only if a blueprint somehow has no action steps (it always does after the
        # from_dict migration), so older saved configurations can never become unreachable.
        if self.workflow_blueprint.action_steps:
            ready_path_entry_node_name = ACTION_STEPS_NODE_NAME
        else:
            ready_path_entry_node_name = ready_path_node_names[0] if ready_path_node_names else "error_node"
        not_ready_path_entry_node_name = (
            not_ready_path_node_names[0]
            if self.workflow_blueprint.is_not_ready_path_enabled and not_ready_path_node_names
            else "error_node"
        )
        workflow_graph.add_conditional_edges(
            "validation_node",
            self._determine_post_validation_route,
            {
                "ready_path": ready_path_entry_node_name,
                "not_ready_path": not_ready_path_entry_node_name,
                "blocked_path": "blocked_node",
                "error_path": "error_node",
            },
        )
        self._add_linear_path_edges(workflow_graph, ready_path_node_names)
        self._add_not_ready_path_edges(
            workflow_graph,
            not_ready_path_node_names,
            step_id_to_node_name.get(WORKFLOW_STEP_HITL_PAUSE),
        )
        # The generic action-steps node runs the whole ready path itself, then terminates.
        workflow_graph.add_edge(ACTION_STEPS_NODE_NAME, END)
        workflow_graph.add_edge("error_node", END)
        workflow_graph.add_edge("blocked_node", END)
        # Compile WITH the LangGraph checkpointer when one is wired, so state is persisted
        # automatically per super-step under the run's thread_id. Without one, compile as before.
        if self.workflow_checkpointer is not None:
            return workflow_graph.compile(checkpointer=self.workflow_checkpointer)
        return workflow_graph.compile()

    def _add_linear_path_edges(self, workflow_graph: StateGraph, path_node_names: list[str]) -> None:
        """Attach consecutive edges for one route path and terminate at END."""
        if not path_node_names:
            return
        for current_node_name, next_node_name in zip(path_node_names, path_node_names[1:]):
            workflow_graph.add_edge(current_node_name, next_node_name)
        workflow_graph.add_edge(path_node_names[-1], END)

    def _add_not_ready_path_edges(
        self,
        workflow_graph: StateGraph,
        path_node_names: list[str],
        hitl_pause_node_name: Optional[str],
    ) -> None:
        """Wire the not-ready path, whose terminal node is the HITL pause.

        When a LangGraph checkpointer is wired, the pause node uses native ``interrupt()`` and the
        run is resumed in place — so after the Product Owner answers, the graph must re-validate.
        The pause node therefore loops back to validation. Without a checkpointer the legacy
        flag-based pause terminates the run at END and resume re-invokes the graph from the top, so
        the edge stays the original pause -> END. This is the only topology difference between the
        wired (native) and unwired (legacy) graphs.
        """
        if not path_node_names:
            return
        for current_node_name, next_node_name in zip(path_node_names, path_node_names[1:]):
            workflow_graph.add_edge(current_node_name, next_node_name)
        terminal_node_name = path_node_names[-1]
        if terminal_node_name == hitl_pause_node_name and self.workflow_checkpointer is not None:
            workflow_graph.add_edge(terminal_node_name, "validation_node")
        else:
            workflow_graph.add_edge(terminal_node_name, END)

    async def _run_graph_intake_node(self, graph_state: OrchestrationGraphState) -> OrchestrationGraphState:
        if graph_state.get("should_skip_intake"):
            return graph_state

        await self._run_intake_phase(
            ticket_state=graph_state["ticket_state"],
            intake_fetch_raw_data=graph_state.get("intake_fetch_raw_data", False),
            intake_raw_ticket_payload=graph_state.get("intake_raw_ticket_payload"),
        )
        return graph_state

    async def _run_graph_validation_node(self, graph_state: OrchestrationGraphState) -> OrchestrationGraphState:
        await self._run_validation_phase(graph_state["ticket_state"])
        return graph_state

    async def _run_graph_jira_create_node(self, graph_state: OrchestrationGraphState) -> OrchestrationGraphState:
        await self._run_jira_phase(graph_state["ticket_state"])
        return graph_state

    async def _run_graph_servicenow_writeback_node(self, graph_state: OrchestrationGraphState) -> OrchestrationGraphState:
        await self._run_servicenow_writeback_phase(graph_state["ticket_state"])
        graph_state["ticket_state"].workflow_status = WorkflowStatus.COMPLETED
        graph_state["route_name"] = "ready_path"
        graph_state["is_interrupted"] = False
        graph_state["interruption_checkpoint_id"] = None
        return graph_state

    async def _run_graph_action_steps_node(self, graph_state: OrchestrationGraphState) -> OrchestrationGraphState:
        """Run the blueprint's ordered, composable action steps for a Ready ticket.

        Replaces the old fixed Jira-create -> ServiceNow-writeback node chain with one node that
        iterates ``action_steps`` on the shared ticket state, so authors can compose multiple
        Creates/Writebacks/Closes bound to different connectors, in any order. Terminal status is set
        once at the end to mirror the previous final-node behavior exactly.
        """
        ticket_state = graph_state["ticket_state"]
        for action_step in self.workflow_blueprint.action_steps:
            await self._execute_action_step(action_step, ticket_state)
        ticket_state.workflow_status = WorkflowStatus.COMPLETED
        graph_state["route_name"] = "ready_path"
        graph_state["is_interrupted"] = False
        graph_state["interruption_checkpoint_id"] = None
        return graph_state

    async def _execute_action_step(self, action_step: ActionStep, ticket_state: TicketState) -> None:
        """Dispatch one action step to the code that performs it against its connector.

        The two pairs the default workflow has always used — Create on Jira and Writeback on
        ServiceNow — run through the existing phase methods unchanged, so migrated workflows behave
        identically. Every other pair resolves through the pluggable connector adapter registry,
        which is how new connectors (GitHub) and actions are added without touching this dispatch.
        """
        connector = action_step.connector
        action_kind = action_step.action_kind

        # ── Reused pairs: dispatch straight to the proven phase methods (zero behavior change) ──
        if connector == ACTION_CONNECTOR_JIRA and action_kind == ACTION_KIND_CREATE:
            await self._run_jira_phase(ticket_state)
            self._record_created_ref(
                ticket_state, ACTION_CONNECTOR_JIRA, ticket_state.jira_issue_id, ticket_state.jira_issue_url
            )
            return
        if connector == ACTION_CONNECTOR_SERVICENOW and action_kind == ACTION_KIND_WRITEBACK:
            await self._run_servicenow_writeback_phase(ticket_state)
            return

        # ── Everything else: resolve a registered connector adapter for the generic action ──
        adapter = self.connector_action_adapters.get(connector)
        action_method = getattr(adapter, action_kind, None) if adapter is not None else None
        if adapter is None or action_method is None:
            raise UnsupportedConnectorActionError(
                f"No adapter wired for action '{action_kind}' on connector '{connector}'. "
                "Supported pairs are offered by the Workflow Builder palette."
            )
        action_result = await action_method(ticket_state, dict(action_step.config))
        self._apply_action_result(ticket_state, connector, action_kind, action_result)

    def _apply_action_result(
        self,
        ticket_state: TicketState,
        connector: str,
        action_kind: str,
        action_result: ActionResult,
    ) -> None:
        """Fold an adapter's ActionResult back into the shared ticket state (refs + audit trail)."""
        if action_result.is_success and action_result.ref_key:
            self._record_created_ref(ticket_state, connector, action_result.ref_key, action_result.ref_url)
        event_name = (
            f"{connector.upper()}_{action_kind.upper()}_"
            f"{'COMPLETE' if action_result.is_success else 'FAILED'}"
        )
        self._append_audit_entry(
            ticket_state,
            event_name,
            action_result.summary or action_result.error_message or "",
        )

    def _record_created_ref(
        self,
        ticket_state: TicketState,
        connector: str,
        ref_key: Optional[str],
        ref_url: Optional[str],
    ) -> None:
        """Record what a Create produced so a later Writeback/Close for the same connector finds it.

        Last write wins per connector — the simplest rule that satisfies the common case (one Create
        then a Writeback to it). No-op when there is no key to record.
        """
        if not ref_key:
            return
        ticket_state.created_refs[connector] = {"key": ref_key, "url": ref_url}

    async def _run_graph_gap_analysis_node(self, graph_state: OrchestrationGraphState) -> OrchestrationGraphState:
        await self._run_gap_analysis_phase(graph_state["ticket_state"])
        return graph_state

    async def _run_graph_hitl_pause_node(self, graph_state: OrchestrationGraphState) -> OrchestrationGraphState:
        ticket_state = graph_state["ticket_state"]
        if self.workflow_checkpointer is None:
            # ── Legacy path (no checkpointer): simulate the pause with flags and let the graph run
            # to END; resume re-invokes the whole graph from the top with should_skip_intake. ──
            checkpoint_id = await self._run_hitl_pause_phase(graph_state["run_id"], ticket_state)
            graph_state["route_name"] = "not_ready_path"
            graph_state["is_interrupted"] = True
            graph_state["interruption_checkpoint_id"] = checkpoint_id
            return graph_state

        # ── Native path: genuinely suspend the graph with LangGraph's dynamic interrupt(). The
        # checkpointer persists the suspended state under thread_id == run_id; the Review Queue
        # checkpoint + notification are created once by the caller when it sees the interrupt
        # (placing them here would re-fire them, because the node re-runs up to interrupt() on
        # resume). On resume, interrupt() returns the Product Owner's answer and execution
        # continues from this exact point back to re-validation. ──
        ticket_state.workflow_status = WorkflowStatus.WAITING_PO_INPUT
        product_owner_response_text = interrupt(
            {
                "questions": list(ticket_state.po_questions),
                "ticket_id": ticket_state.ticket_id,
            }
        )
        # Reached only on resume — fold the answer into the shared state and loop to validation.
        self._apply_po_response_to_state(ticket_state, product_owner_response_text)
        graph_state["route_name"] = "not_ready_path"
        graph_state["is_interrupted"] = False
        graph_state["interruption_checkpoint_id"] = None
        return graph_state

    def _apply_po_response_to_state(self, ticket_state: TicketState, product_owner_response_text: str) -> None:
        """Fold a Product Owner clarification answer into the shared ticket state.

        Appends the answer to the running conversation, counts the clarification cycle (so the
        post-validation router can bound the clarify→re-question loop), and records the audit entry.
        This is the same bookkeeping the legacy ``resume_workflow`` did before re-invoking; on the
        native path it happens inside the pause node when ``interrupt()`` returns the answer.
        """
        if ticket_state.po_responses:
            ticket_state.po_responses = ticket_state.po_responses + "\n---\n" + product_owner_response_text
        else:
            ticket_state.po_responses = product_owner_response_text
        ticket_state.clarification_round += 1
        cycle_number = ticket_state.po_responses.count("---") + 1 if ticket_state.po_responses else 1
        self._append_audit_entry(
            ticket_state,
            "PO_RESPONSE_RECEIVED",
            f"HITL cycle {cycle_number}: {product_owner_response_text[:200]}",
        )

    async def _run_graph_error_node(self, graph_state: OrchestrationGraphState) -> OrchestrationGraphState:
        self._set_error_state(
            graph_state["ticket_state"],
            "WORKFLOW_BLUEPRINT",
            "Workflow blueprint cannot execute this route. Update Workflow Builder configuration.",
        )
        graph_state["route_name"] = "error_path"
        graph_state["is_interrupted"] = False
        graph_state["interruption_checkpoint_id"] = None
        return graph_state

    async def _run_graph_blocked_node(self, graph_state: OrchestrationGraphState) -> OrchestrationGraphState:
        """Park a ticket that exhausted its clarification budget without meeting the DoR.

        Reached only after MAX_CLARIFICATION_ROUNDS Product Owner cycles still leave the ticket
        not ready. Instead of posting another checkpoint (which would loop forever), the workflow
        marks the ticket BLOCKED so the admin console surfaces it for senior/human review and the
        runner stops auto-resuming it.
        """
        ticket_state = graph_state["ticket_state"]
        ticket_state.workflow_status = WorkflowStatus.BLOCKED
        outstanding_criteria = ", ".join(ticket_state.missing_requirements) or "unspecified Definition of Ready criteria"
        blocked_reason = (
            f"Parked for senior review after {ticket_state.clarification_round} Product Owner "
            f"clarification round(s) without meeting the Definition of Ready "
            f"(still missing: {outstanding_criteria})."
        )
        self._append_audit_entry(ticket_state, "CLARIFICATION_EXHAUSTED", blocked_reason)
        self._emit_trace_event(
            ticket_state.ticket_id,
            "CLARIFICATION_EXHAUSTED",
            "VALIDATION",
            {
                "clarification_round": ticket_state.clarification_round,
                "missing_requirements": list(ticket_state.missing_requirements),
            },
        )
        self._record_log(
            ticket_state.ticket_id, LOG_LEVEL_WARNING, LOG_EVENT_DOR_VALIDATION,
            blocked_reason,
            detail={
                "clarification_round": ticket_state.clarification_round,
                "missing": list(ticket_state.missing_requirements),
            },
        )
        graph_state["route_name"] = "blocked_path"
        graph_state["is_interrupted"] = False
        graph_state["interruption_checkpoint_id"] = None
        return graph_state

    def _determine_post_validation_route(self, graph_state: OrchestrationGraphState) -> str:
        ticket_state = graph_state["ticket_state"]
        if ticket_state.is_ready:
            return "ready_path"
        # Bound the clarification loop: once the Product Owner has been questioned the
        # maximum number of times and the ticket still is not ready, park it for senior
        # review instead of posting yet another checkpoint and looping forever.
        if ticket_state.clarification_round >= MAX_CLARIFICATION_ROUNDS:
            return "blocked_path"
        if self.workflow_blueprint.is_not_ready_path_enabled:
            return "not_ready_path"
        return "error_path"

    async def _run_validation_phase(self, ticket_state: TicketState) -> None:
        # When a PO has already explicitly approved the ticket, trust the human override
        # and skip keyword re-validation. Re-running checks against "Approve, looks good"
        # would produce missing DoR criteria again, creating an infinite HITL loop.
        if ticket_state.po_responses and _is_explicit_po_approval(ticket_state.po_responses):
            ticket_state.is_ready = True
            ticket_state.missing_requirements = []
            ticket_state.workflow_status = WorkflowStatus.READY
            self._append_audit_entry(
                ticket_state,
                "VALIDATION_APPROVED_BY_PO",
                "Product Owner explicitly approved; bypassing re-validation to prevent HITL loop.",
            )
            self._emit_trace_event(
                ticket_state.ticket_id,
                "VALIDATION_BYPASSED",
                "VALIDATION",
                {"reason": "explicit_po_approval"},
            )
            return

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
        missing = list(validation_result.missing_criteria)
        self._record_log(
            ticket_state.ticket_id,
            LOG_LEVEL_SUCCESS if validation_result.is_ready else LOG_LEVEL_WARNING,
            LOG_EVENT_DOR_VALIDATION,
            "DoR passed — ticket meets all criteria" if validation_result.is_ready
            else f"DoR failed — {len(missing)} missing: {', '.join(missing)}",
            detail={"is_ready": validation_result.is_ready, "missing": missing,
                    "justification": validation_result.justification},
        )

    async def _run_gap_analysis_phase(self, ticket_state: TicketState) -> None:
        gap_response = await self.gap_service.process_request(
            {
                "ticket_title": ticket_state.raw_title,
                "ticket_description": self._build_validation_description(ticket_state),
                "missing_criteria": ticket_state.missing_requirements,
                # Conversation context so a follow-up round asks about what is STILL missing
                # rather than re-posting the same questions the PO already answered.
                "prior_questions": list(ticket_state.po_questions),
                "prior_answers": ticket_state.po_responses or "",
            }
        )
        if not gap_response.get("success"):
            self._set_error_state(ticket_state, "GAP_ANALYSIS", gap_response.get("error_message", "Gap analysis failed"))
            raise RuntimeError(ticket_state.error_message or "Gap analysis failed")

        gap_analysis = GapAnalysisResult.model_validate(gap_response["gap_analysis"])
        ticket_state.gap_analysis = gap_analysis
        ticket_state.po_questions = [question.question_text for question in gap_analysis.questions]
        ticket_state.workflow_status = WorkflowStatus.NOT_READY
        self._record_log(
            ticket_state.ticket_id, LOG_LEVEL_INFO, LOG_EVENT_GAP_ANALYSIS,
            f"Gap analysis complete — {len(ticket_state.po_questions)} questions generated for PO",
            detail={"question_count": len(ticket_state.po_questions),
                    "questions": ticket_state.po_questions},
        )

    async def _run_hitl_pause_phase(self, run_id: str, ticket_state: TicketState) -> str:
        """Pause a not-ready workflow and persist the interruption checkpoint."""
        ticket_state.workflow_status = WorkflowStatus.WAITING_PO_INPUT
        checkpoint_id = self._create_interrupt_checkpoint(ticket_state)
        self._append_audit_entry(ticket_state, "INTERRUPT_FOR_PO_INPUT", f"Checkpoint: {checkpoint_id}")
        self._emit_trace_event(
            run_id,
            "GAP_QUESTIONS_GENERATED",
            "GAP_ANALYSIS",
            {"question_count": len(ticket_state.po_questions), "checkpoint_id": checkpoint_id},
        )
        self._record_log(
            ticket_state.ticket_id, LOG_LEVEL_INFO, LOG_EVENT_HITL_CHECKPOINT,
            f"HITL checkpoint created — {len(ticket_state.po_questions)} questions sent to PO via Discord",
            checkpoint_id=checkpoint_id,
            detail={"checkpoint_id": checkpoint_id,
                    "question_count": len(ticket_state.po_questions),
                    "questions": ticket_state.po_questions},
        )
        await self._persist_state(run_id, ticket_state)
        return checkpoint_id

    async def _run_jira_phase(self, ticket_state: TicketState) -> None:
        ticket_state.workflow_status = WorkflowStatus.CREATING_JIRA
        normalized_data_payload = self._normalized_data_to_dict(ticket_state) or {}
        additional_metadata = normalized_data_payload.get("additional_metadata", {})
        jira_project_key = additional_metadata.get("jira_project_key") or os.getenv("JIRA_PROJECT_KEY")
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
        ticket_state.workflow_status = WorkflowStatus.CREATING_JIRA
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

    def _should_run_servicenow_writeback(self, ticket_state: TicketState) -> bool:
        """Determine whether this completed workflow should update its ServiceNow source ticket."""
        if self.servicenow_outbound is None or not ticket_state.jira_issue_id:
            return False
        if ticket_state.servicenow_writeback_timestamp:
            return False
        return self._extract_servicenow_source_ticket_id(ticket_state) is not None

    def _extract_servicenow_source_ticket_id(self, ticket_state: TicketState) -> Optional[str]:
        """Extract the ServiceNow sys_id only for tickets that truly originated in ServiceNow."""
        normalized_ticket_data = ticket_state.normalized_data
        if normalized_ticket_data is None:
            return None
        additional_metadata = normalized_ticket_data.additional_metadata
        if additional_metadata.get("source") != "ServiceNow":
            return None
        source_ticket_identifier = additional_metadata.get("source_ticket_id")
        if not isinstance(source_ticket_identifier, str) or not source_ticket_identifier.strip():
            return None
        return source_ticket_identifier.strip()

    async def _run_servicenow_writeback_phase(self, ticket_state: TicketState) -> None:
        """Update the ServiceNow source ticket without rolling back a successful Jira creation."""
        source_ticket_identifier = self._extract_servicenow_source_ticket_id(ticket_state)
        if self.servicenow_outbound is None:
            logger.warning(
                "ServiceNow writeback skipped — outbound client not configured for ticket %s.",
                ticket_state.ticket_id,
            )
            self._append_audit_entry(
                ticket_state,
                "SERVICENOW_WRITEBACK_SKIPPED",
                "Outbound client not configured.",
            )
            return
        if source_ticket_identifier is None or ticket_state.jira_issue_id is None:
            return

        try:
            self.servicenow_outbound.mark_ticket_ready_for_development(
                ticket_record_identifier=source_ticket_identifier,
                jira_issue_id=ticket_state.jira_issue_id,
                jira_issue_url=ticket_state.jira_issue_url,
            )
            ticket_state.servicenow_writeback_timestamp = self._create_timestamp()
            ticket_state.servicenow_writeback_error = None
            self._append_audit_entry(
                ticket_state,
                "SERVICENOW_WRITEBACK_COMPLETE",
                "ServiceNow ticket updated with DOR-ready comment and working status.",
            )
        except ServiceNowApiError as service_now_error:
            ticket_state.servicenow_writeback_error = str(service_now_error)
            self._append_audit_entry(
                ticket_state,
                "SERVICENOW_WRITEBACK_FAILED",
                str(service_now_error),
            )

    async def writeback_auto_rejection(self, ticket_state: TicketState, rejection_reason: str) -> bool:
        """Write a terminal auto-rejection back to the source ServiceNow ticket.

        Called when a ticket is given up on (e.g. the Product Owner response SLA elapsed): adds a
        rejection comment and moves the incident to the rejected state so it leaves the active
        poll. No-ops when the ticket did not originate in ServiceNow or no outbound integration
        is configured, and is idempotent via the writeback timestamp. Returns True on a successful
        write.
        """
        source_ticket_identifier = self._extract_servicenow_source_ticket_id(ticket_state)
        if source_ticket_identifier is None or self.servicenow_outbound is None:
            return False
        if ticket_state.servicenow_writeback_timestamp:
            return False

        try:
            self.servicenow_outbound.mark_ticket_auto_rejected(
                ticket_record_identifier=source_ticket_identifier,
                rejection_reason=rejection_reason,
            )
            ticket_state.servicenow_writeback_timestamp = self._create_timestamp()
            ticket_state.servicenow_writeback_error = None
            self._append_audit_entry(
                ticket_state,
                "SERVICENOW_AUTO_REJECT_WRITEBACK",
                f"ServiceNow ticket moved to rejected state: {rejection_reason}",
            )
            # Stamp the admin-console stop event as resolved/rejected so the UI shows the
            # terminal state rather than leaving the event perpetually in "pending" state.
            checkpoint_id = ticket_state.checkpoint_id if hasattr(ticket_state, "checkpoint_id") else None
            if self.admin_console_store is not None and checkpoint_id:
                try:
                    self.admin_console_store.resolve_stop_event(checkpoint_id)
                except Exception as store_error:
                    logger.warning(
                        "Failed to resolve stop event %s in admin console store: %s",
                        checkpoint_id,
                        store_error,
                    )
            return True
        except ServiceNowApiError as service_now_error:
            ticket_state.servicenow_writeback_error = str(service_now_error)
            self._append_audit_entry(
                ticket_state,
                "SERVICENOW_AUTO_REJECT_WRITEBACK_FAILED",
                str(service_now_error),
            )
            return False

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

    def _build_thread_config(self, run_id: str) -> dict[str, Any]:
        """Scope a graph invocation to one run's checkpointer thread (thread_id == run_id).

        Passed to every ``ainvoke`` so the LangGraph checkpointer persists and correlates state
        under the run identifier. Harmless when no checkpointer is compiled — LangGraph simply
        ignores the thread_id — so the same call path serves both the wired and unwired graphs.
        """
        return {"configurable": {"thread_id": run_id}}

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
