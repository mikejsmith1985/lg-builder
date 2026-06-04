"""
AI-Augmented Production Verification & Monitoring Workflow Orchestrator.

Manages the post-deployment lifecycle from human production verification through
automated defect scanning, enhancement signal capture, and optional intake
auto-spawning for detected defects.  Uses LangGraph-native state management (the
same pattern as the intake and build orchestrators): the graph is compiled WITH a
checkpointer, every run is scoped by ``thread_id == production_run_id``, the single
HITL pause suspends the graph via the dynamic ``interrupt()`` primitive, and a
paused run resumes with ``Command(resume=…)`` from the exact interrupt.

Workflow graph:
  production_verification ──interrupt()──▶ (suspended: VERIFYING_PRODUCTION)
                ↓ resume = "verified" | "issue_found"
          monitoring_scan
                ↓
        analytics_signal
                ↓
       workflow_complete → END
            error → END
"""

from __future__ import annotations

from dataclasses import dataclass
import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, Callable, Optional, TypedDict
from uuid import uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt

from checkpointer_factory import build_workflow_serde
from admin_console_models import (
    LOG_EVENT_DEFECT_DETECTED,
    LOG_EVENT_ENHANCEMENT_FLAGGED,
    LOG_EVENT_PRODUCTION_VERIFIED,
    LOG_LEVEL_ERROR,
    LOG_LEVEL_INFO,
    LOG_LEVEL_SUCCESS,
    LOG_LEVEL_WARNING,
    WorkflowExecutionLogEntry,
    WorkflowStopEvent,
)
from schemas import ProductionState, WorkflowStatus

logger = logging.getLogger(__name__)


# ── Graph state ───────────────────────────────────────────────────────────────


class ProductionGraphState(TypedDict, total=False):
    """State payload exchanged between nodes in the compiled production workflow graph.

    Workflow-state persistence and the HITL pause are owned by LangGraph: state is checkpointed per
    super-step under ``thread_id == production_run_id`` and the pause uses the dynamic ``interrupt()``
    primitive. There are therefore no hand-rolled pause/resume flags here — the framework tracks
    whether a thread is suspended (``aget_state(...).next``) and resumes it with ``Command(resume)``.
    """

    run_id: str
    production_state: ProductionState
    route_name: str  # "complete_path" | "error_path"


# ── Result dataclass ──────────────────────────────────────────────────────────


@dataclass
class ProductionWorkflowExecutionResult:
    """Result metadata returned for each production workflow run or resume call."""

    run_id: str
    route_name: str
    is_interrupted: bool
    checkpoint_id: Optional[str]
    production_state: ProductionState


# ── Routing functions (module-level, not methods) ─────────────────────────────


def _route_after_production_verification(state: ProductionGraphState) -> str:
    """Route to error on a failed verification, or advance to monitoring once verified.

    Evaluated only after the verification ``interrupt()`` has been resumed (the framework suspends
    the graph in place at the pause, so this edge is not reached while waiting for the human).
    """
    production_state = state.get("production_state")
    is_error_state = (
        production_state is not None
        and getattr(production_state, "workflow_status", None) == WorkflowStatus.ERROR
    )
    if is_error_state:
        return "error"
    return "monitoring_scan"


# ── Orchestrator ──────────────────────────────────────────────────────────────


class ProductionWorkflowOrchestrator:
    """Orchestrate the Production Verification & Monitoring Workflow using a compiled LangGraph.

    Coordinates human production verification (single HITL pause), automated defect
    scanning via an injected monitoring service, enhancement signal derivation, and
    optional auto-spawning of intake runs for detected defects.  All state is persisted
    externally so the admin console can query it independently of in-process memory.
    """

    def __init__(
        self,
        production_verify_service: Any,
        monitoring_scan_service: Any,
        # Deprecated and unused: workflow-state persistence is owned entirely by the LangGraph
        # checkpointer now. Accepted (and ignored) only so existing call sites keep constructing
        # until it is removed in the final Phase 6 cleanup together with the
        # FileStateCheckpointer/SQLiteStateCheckpointer classes.
        state_checkpointer: Optional[Any] = None,
        hitl_coordinator: Optional[Any] = None,
        admin_console_store: Optional[Any] = None,
        observability_tracer: Optional[Any] = None,
        production_config: Optional[Any] = None,
        intake_workflow_trigger: Optional[Callable] = None,
        jira_client: Optional[Any] = None,
        sleep_function: Optional[Callable] = None,
        workflow_checkpointer: Optional[BaseCheckpointSaver] = None,
    ) -> None:
        """Initialise the orchestrator and compile the LangGraph workflow.

        Args:
            production_verify_service: Service with an async `process_request` method
                that validates and records a human production-verification decision.
            monitoring_scan_service: Service with an async `process_request` method
                that delegates a defect scan to the configured MonitoringProvider.
            state_checkpointer: Deprecated and ignored — LangGraph owns workflow-state
                persistence via the checkpointer now (kept only for call-site compatibility).
            hitl_coordinator: Optional HITL coordinator for creating checkpoints.
            admin_console_store: Optional store for recording stop events and
                upserting production runs for the live admin console timeline.
            observability_tracer: Optional tracer for emitting workflow events.
            production_config: Optional ProductionWorkflowConfig instance;
                controls auto-spawn and monitoring behaviour.
            intake_workflow_trigger: Optional async callable that spawns a new
                intake run for a given defect signal dict.  Called once per
                detected defect when defect_intake_auto_spawn is True.  Must
                accept a single dict argument and return a run_id string or None.
        """
        self._production_verify_service = production_verify_service
        self._monitoring_scan_service = monitoring_scan_service
        self._hitl_coordinator = hitl_coordinator
        self._admin_console_store = admin_console_store
        self._observability_tracer = observability_tracer
        self._production_config = production_config
        self._intake_workflow_trigger = intake_workflow_trigger
        # Optional Jira client: when provided, the orchestrator closes the Jira
        # issue when the production run completes without defects.
        self._jira_client = jira_client
        # Injectable so tests can drive the monitoring-scan retry loop without real waits.
        self._sleep_function = sleep_function or asyncio.sleep
        # LangGraph owns workflow-state persistence. A checkpointer is always present: production
        # passes a durable one (SQLite/Postgres via build_checkpointer); when none is supplied we
        # default to an in-memory saver so the graph is always compiled with one and every run is
        # thread_id-scoped, suspended at interrupt(), and resumed natively.
        self._workflow_checkpointer = workflow_checkpointer or InMemorySaver(serde=build_workflow_serde())
        self._compiled_graph = self._build_graph()

    # ── Graph compilation ─────────────────────────────────────────────────────

    def _build_graph(self):
        """Compile and return the LangGraph StateGraph for the production workflow."""
        graph = StateGraph(ProductionGraphState)

        graph.add_node("production_verification", self._run_graph_production_verification_node)
        graph.add_node("monitoring_scan", self._run_graph_monitoring_scan_node)
        graph.add_node("analytics_signal", self._run_graph_analytics_signal_node)
        graph.add_node("workflow_complete", self._run_graph_workflow_complete_node)
        graph.add_node("error", self._run_graph_error_node)

        graph.set_entry_point("production_verification")

        # No END branch on the pause path: native interrupt() suspends the graph in place, so this
        # conditional edge is only evaluated after the verifier resumes the run.
        graph.add_conditional_edges(
            "production_verification",
            _route_after_production_verification,
            {"monitoring_scan": "monitoring_scan", "error": "error"},
        )
        graph.add_edge("monitoring_scan", "analytics_signal")
        graph.add_edge("analytics_signal", "workflow_complete")
        graph.add_edge("workflow_complete", END)
        graph.add_edge("error", END)

        # Always compile with the checkpointer (one is guaranteed by __init__): state is persisted
        # automatically per super-step under the run's thread_id, enabling native pause/resume.
        return graph.compile(checkpointer=self._workflow_checkpointer)

    # ── Public API ────────────────────────────────────────────────────────────

    async def run_workflow(
        self,
        build_run_id: str,
        jira_issue_id: str,
        jira_issue_url: Optional[str] = None,
        deployed_version: Optional[str] = None,
        deployed_environment: str = "production",
        existing_run_id: Optional[str] = None,
    ) -> ProductionWorkflowExecutionResult:
        """Start a new production workflow run for a completed build deployment.

        Creates an initial `ProductionState`, invokes the compiled graph, persists
        the resulting state, and returns a `ProductionWorkflowExecutionResult`
        describing whether the workflow paused at the HITL checkpoint or (on error)
        completed immediately.

        Args:
            build_run_id: The originating BuildWorkflow run identifier (from BuildState).
            jira_issue_id: The Jira issue key (e.g. "PROJ-1").
            jira_issue_url: Full URL to the Jira issue.
            deployed_version: Deployed artefact version string (optional, for audit log).
            deployed_environment: Target deployment environment (default: "production").
            existing_run_id: Optional pre-assigned run ID (e.g. from the API layer).
                When supplied, the orchestrator re-uses it so the API record and the
                orchestrator state share a single key in the store.

        Returns:
            A `ProductionWorkflowExecutionResult` with the run outcome.
        """
        run_id = existing_run_id or self._create_run_id()
        now_timestamp = self._create_timestamp()
        production_state = ProductionState(
            production_run_id=run_id,
            build_run_id=build_run_id,
            jira_issue_id=jira_issue_id,
            jira_issue_url=jira_issue_url,
            deployed_version=deployed_version,
            deployed_environment=deployed_environment,
            deployment_timestamp=now_timestamp,
            workflow_status=WorkflowStatus.VERIFYING_PRODUCTION,
            created_timestamp=now_timestamp,
            updated_timestamp=now_timestamp,
        )
        initial_state: ProductionGraphState = {
            "run_id": run_id,
            "production_state": production_state,
            "route_name": "error_path",
        }

        self._emit_trace_event(
            run_id,
            "PRODUCTION_WORKFLOW_STARTED",
            "ORCHESTRATION",
            {"jira_issue_id": jira_issue_id, "build_run_id": build_run_id},
        )

        try:
            final_state = await self._compiled_graph.ainvoke(
                initial_state, config=self._build_thread_config(run_id)
            )
            return self._finalize_invocation(run_id, final_state)
        except Exception as orchestration_error:
            logger.exception(
                "Unhandled error in production workflow run_id=%s: %s",
                run_id,
                orchestration_error,
            )
            production_state.workflow_status = WorkflowStatus.ERROR
            production_state.error_phase = "ORCHESTRATION"
            production_state.error_message = str(orchestration_error)
            production_state.updated_timestamp = self._create_timestamp()
            return ProductionWorkflowExecutionResult(
                run_id=run_id,
                route_name="error_path",
                is_interrupted=False,
                checkpoint_id=None,
                production_state=production_state,
            )

    async def has_persisted_state(self, run_id: str) -> bool:
        """Return True if resumable LangGraph state exists for the run's thread.

        Reads the LangGraph checkpointer (thread_id == production_run_id). Lets the runner detect an
        orphaned run — one whose resume is queued but whose state was lost (e.g. after an
        ephemeral-storage restart) — and fail it gracefully instead of calling resume_workflow and
        raising on every poll cycle.
        """
        snapshot = await self._compiled_graph.aget_state(self._build_thread_config(run_id))
        return snapshot is not None and bool(snapshot.values)

    async def resume_workflow(
        self,
        run_id: str,
        responder_input: str,
        resume_context: str,
    ) -> ProductionWorkflowExecutionResult:
        """Resume a suspended production workflow from its interrupt with the verifier's response.

        The graph thread (thread_id == production_run_id) is paused at the verification node; passing
        ``Command(resume=responder_input)`` returns that input from the suspended ``interrupt()`` and
        continues execution from that exact point — validating/recording the decision in-graph and
        advancing through monitoring rather than replaying from the top.

        Args:
            run_id: The workflow run identifier returned by `run_workflow`.
            responder_input: The raw human input — "verified" or "issue_found".
            resume_context: Semantic tag for the response type ("production_verified"). Informational
                only now: the suspended interrupt determines where the value lands.

        Returns:
            A `ProductionWorkflowExecutionResult` with the updated run outcome.
        """
        thread_config = self._build_thread_config(run_id)
        self._emit_trace_event(
            run_id,
            "PRODUCTION_WORKFLOW_RESUMED",
            "HITL",
            {"resume_context": resume_context, "response_length": len(responder_input)},
        )

        try:
            final_state = await self._compiled_graph.ainvoke(
                Command(resume=responder_input), config=thread_config
            )
            return self._finalize_invocation(run_id, final_state)
        except Exception as orchestration_error:
            logger.exception(
                "Unhandled error in production workflow resume run_id=%s: %s",
                run_id,
                orchestration_error,
            )
            # Recover the latest known state from the checkpointer so the error result is meaningful.
            error_snapshot = await self._compiled_graph.aget_state(thread_config)
            production_state = (
                error_snapshot.values.get("production_state")
                if error_snapshot is not None and error_snapshot.values
                else None
            )
            if production_state is None:
                raise
            production_state.workflow_status = WorkflowStatus.ERROR
            production_state.error_phase = "ORCHESTRATION"
            production_state.error_message = str(orchestration_error)
            production_state.updated_timestamp = self._create_timestamp()
            return ProductionWorkflowExecutionResult(
                run_id=run_id,
                route_name="error_path",
                is_interrupted=False,
                checkpoint_id=None,
                production_state=production_state,
            )

    # ── Invocation finalization ─────────────────────────────────────────────────

    def _finalize_invocation(
        self, run_id: str, final_state: ProductionGraphState
    ) -> ProductionWorkflowExecutionResult:
        """Turn a finished/suspended graph invocation into a ProductionWorkflowExecutionResult.

        Two terminal shapes, for both run and resume:
        - **Interrupt** — the graph suspended at the verification ``interrupt()`` (a ``__interrupt__``
          marker is present). The Review-Queue checkpoint, audit/trace, and admin-store upsert are
          created here, exactly once per suspension (placing them in the pause node would re-fire
          them, because the node re-runs its pre-interrupt body on resume). LangGraph has already
          persisted the suspended workflow state under the run's thread_id.
        - **Completion / failure** — the workflow_complete and error nodes own their own persistence;
          the final state is already saved by the checkpointer, so this only shapes the result.
        """
        production_state = final_state["production_state"]
        if final_state.get("__interrupt__"):
            checkpoint_id = self._on_suspension(run_id, production_state)
            return ProductionWorkflowExecutionResult(
                run_id=run_id,
                route_name=final_state.get("route_name", "error_path"),
                is_interrupted=True,
                checkpoint_id=checkpoint_id,
                production_state=production_state,
            )
        return ProductionWorkflowExecutionResult(
            run_id=run_id,
            route_name=final_state.get("route_name", "error_path"),
            is_interrupted=False,
            checkpoint_id=None,
            production_state=production_state,
        )

    def _on_suspension(self, run_id: str, production_state: ProductionState) -> str:
        """Create the Review-Queue checkpoint + operator surfaces for a paused production run.

        Called once per suspension by ``_finalize_invocation``. The suspended workflow state itself
        is already persisted by the LangGraph checkpointer under the run's thread_id; this only
        creates the operator-facing checkpoint, audit/trace entries, and admin-store upsert.
        """
        checkpoint_id = self._create_checkpoint(
            production_state=production_state,
            task_name="production_waiting_verify",
            run_id=run_id,
        )
        self._append_audit_entry(
            production_state,
            "WAITING_PRODUCTION_VERIFY",
            f"Workflow paused awaiting human production verification. Checkpoint: {checkpoint_id}",
        )
        self._emit_trace_event(
            run_id,
            "WORKFLOW_PAUSED_WAITING_PRODUCTION_VERIFY",
            "PRODUCTION_VERIFICATION",
            {"checkpoint_id": checkpoint_id, "jira_issue_id": production_state.jira_issue_id},
        )
        if self._admin_console_store is not None:
            try:
                self._admin_console_store.upsert_production_run(production_state)
            except Exception as store_error:
                logger.warning("upsert_production_run failed at verify pause: %s", store_error)
        return checkpoint_id

    # ── Graph nodes ───────────────────────────────────────────────────────────

    async def _run_graph_production_verification_node(
        self, state: ProductionGraphState
    ) -> dict:
        """Pause for a human production verifier via native ``interrupt()``, then record the decision.

        Sets ``VERIFYING_PRODUCTION`` and suspends the graph at ``interrupt()`` (the caller creates
        the Review-Queue checkpoint once per suspension). On resume the verifier's decision is
        returned from ``interrupt()``; the verify service validates and records it, then the graph
        advances to monitoring — or routes to error if verification fails.
        """
        production_state = state["production_state"]

        # Pause for the human verifier (set the status the caller reads to build the checkpoint).
        production_state.workflow_status = WorkflowStatus.VERIFYING_PRODUCTION
        production_state.updated_timestamp = self._create_timestamp()
        verifier_response = interrupt(
            {
                "task": "production_waiting_verify",
                "jira_issue_id": production_state.jira_issue_id,
                "build_run_id": production_state.build_run_id,
                "options": ["verified", "issue_found"],
            }
        )

        # Reached only on resume — validate and record the verifier's decision.
        raw_decision = (verifier_response or "").strip().lower()
        try:
            verify_response = await self._production_verify_service.process_request({
                "production_run_id": state["run_id"],
                "jira_issue_id": production_state.jira_issue_id,
                "decision": raw_decision,
                "verifier_name": production_state.verifier_name or "",
                "notes": production_state.verification_notes or "",
            })
        except Exception as verify_error:
            logger.error(
                "Production verify service raised an exception for run_id=%s: %s",
                state.get("run_id"),
                verify_error,
            )
            verify_response = {"success": False, "error_message": str(verify_error)}

        is_verification_successful = verify_response.get("success", False)

        if not is_verification_successful:
            # Invalid or unexpected decision — route to error rather than stalling.
            error_message = verify_response.get("error_message", "Verification service returned failure.")
            production_state.workflow_status = WorkflowStatus.ERROR
            production_state.error_phase = "production_verification"
            production_state.error_message = error_message
            production_state.updated_timestamp = self._create_timestamp()
            self._append_audit_entry(production_state, "VERIFICATION_FAILED", error_message)
            return {"production_state": production_state, "route_name": "error_path"}

        decision = verify_response.get("decision", raw_decision)
        production_state.verification_decision = decision
        production_state.verification_timestamp = self._create_timestamp()
        production_state.updated_timestamp = self._create_timestamp()
        self._append_audit_entry(
            production_state,
            "PRODUCTION_VERIFIED",
            f"Verification decision: {decision}",
        )
        self._emit_trace_event(
            state["run_id"],
            "PRODUCTION_VERIFIED",
            "PRODUCTION_VERIFICATION",
            {"decision": decision},
        )
        self._record_log(
            production_state.jira_issue_id,
            LOG_LEVEL_SUCCESS if decision == "verified" else LOG_LEVEL_WARNING,
            LOG_EVENT_PRODUCTION_VERIFIED,
            f"Production verification decision: {decision}",
        )
        return {"production_state": production_state}

    def _monitoring_retry_settings(self) -> tuple[int, float]:
        """Return (max_attempts, retry_delay_seconds) for the monitoring scan.

        Defaults to a single attempt (no retry) when no production config is present so
        unit tests that inject mock services keep their existing call counts; the real
        runner passes a ProductionWorkflowConfig whose defaults enable retry (B2).
        """
        if self._production_config is None:
            return 1, 0.0
        max_attempts = int(getattr(self._production_config, "monitoring_scan_max_attempts", 1) or 1)
        retry_delay = float(getattr(self._production_config, "monitoring_scan_retry_delay_seconds", 0.0) or 0.0)
        return max(1, max_attempts), max(0.0, retry_delay)

    async def _scan_with_retry_for_late_telemetry(
        self, state: ProductionGraphState, production_state: Any
    ) -> dict:
        """Run the monitoring scan, re-scanning while clean to catch late-ingesting telemetry.

        App Insights ingests exceptions with a 1–3 min lag, so the first scan after deploy
        can falsely report "clean". We re-scan up to max_attempts times (waiting retry_delay
        between tries) but stop early the moment a scan finds defects or fails to query
        telemetry — retrying an auth/timeout error or a confirmed defect adds nothing (B2).
        """
        max_attempts, retry_delay = self._monitoring_retry_settings()
        scan_response: dict = {"success": False, "defects_found": False, "defect_signals": []}

        for attempt in range(1, max_attempts + 1):
            try:
                scan_response = await self._monitoring_scan_service.process_request({
                    "production_run_id": state["run_id"],
                    "jira_issue_id": production_state.jira_issue_id,
                    "environment": production_state.deployed_environment,
                })
            except Exception as scan_error:
                logger.warning(
                    "Monitoring scan service raised an exception for run_id=%s — continuing without defect data: %s",
                    state.get("run_id"),
                    scan_error,
                )
                scan_response = {"success": False, "defects_found": False, "defect_signals": []}

            found_defects = bool(scan_response.get("defects_found")) and bool(scan_response.get("defect_signals"))
            could_not_query = bool(scan_response.get("scan_error")) or not scan_response.get("success", True)
            # Definitive result — defects confirmed, or telemetry could not be queried at all.
            if found_defects or could_not_query:
                return scan_response
            # Clean result: late telemetry may not have ingested yet. Wait and re-scan.
            if attempt < max_attempts:
                logger.info(
                    "Monitoring scan clean on attempt %d/%d for run_id=%s — waiting %.0fs for telemetry to ingest before re-scan.",
                    attempt, max_attempts, state.get("run_id"), retry_delay,
                )
                if retry_delay > 0:
                    await self._sleep_function(retry_delay)

        return scan_response

    async def _run_graph_monitoring_scan_node(self, state: ProductionGraphState) -> dict:
        """Run the automated monitoring scan and record any detected defect signals.

        Delegates to the injected MonitoringScanAgentService (which in turn delegates
        to the configured MonitoringProvider).  A monitoring failure is non-fatal:
        the workflow continues without defect data rather than blocking the pipeline.
        """
        production_state = state["production_state"]

        # Block if upstream verification already errored.
        if production_state.workflow_status == WorkflowStatus.ERROR:
            return {}

        production_state.workflow_status = WorkflowStatus.MONITORING
        production_state.updated_timestamp = self._create_timestamp()

        scan_response = await self._scan_with_retry_for_late_telemetry(state, production_state)

        has_defects = scan_response.get("defects_found", False)
        defect_signals = scan_response.get("defect_signals", [])
        scan_error = scan_response.get("scan_error") or (
            None if scan_response.get("success", True) else "monitoring scan did not complete"
        )

        if scan_error and not (has_defects and defect_signals):
            # The scan could not actually query telemetry (e.g. App Insights returned 403 or timed
            # out). Do NOT report this as a clean/healthy deployment — record it as inconclusive so
            # the operator sees the monitoring gap instead of a false "no defects" all-clear.
            self._append_audit_entry(
                production_state,
                "MONITORING_INCONCLUSIVE",
                f"Monitoring scan could not complete — telemetry was not queried: {scan_error}",
            )
            self._emit_trace_event(
                state["run_id"],
                "MONITORING_INCONCLUSIVE",
                "MONITORING",
                {"scan_error": str(scan_error)},
            )
            self._record_log(
                production_state.jira_issue_id,
                LOG_LEVEL_WARNING,
                LOG_EVENT_DEFECT_DETECTED,
                f"Monitoring scan INCONCLUSIVE — telemetry not queried ({scan_error}); "
                "production health is unverified.",
            )
            production_state.updated_timestamp = self._create_timestamp()
            return {"production_state": production_state}

        if has_defects and defect_signals:
            # Collapse duplicate signals to one per distinct defect (same type + description) so a
            # single recurring fault — e.g. 50 identical "/hello failed with 500" rows — yields ONE
            # bug-fix intake, not 50. The monitoring KQL already aggregates, but this guards against
            # any provider that returns raw per-occurrence rows.
            defect_signals = self._dedupe_defect_signals(defect_signals)
            production_state.defects_detected = list(defect_signals)
            self._append_audit_entry(
                production_state,
                "DEFECTS_DETECTED",
                f"Monitoring scan detected {len(defect_signals)} distinct defect signal(s).",
            )
            self._emit_trace_event(
                state["run_id"],
                "DEFECTS_DETECTED",
                "MONITORING",
                {"defect_count": len(defect_signals)},
            )
            self._record_log(
                production_state.jira_issue_id,
                LOG_LEVEL_WARNING,
                LOG_EVENT_DEFECT_DETECTED,
                f"Monitoring scan detected {len(defect_signals)} defect signal(s).",
            )
        else:
            self._append_audit_entry(
                production_state,
                "MONITORING_CLEAN",
                "Monitoring scan completed — no defects detected.",
            )
            self._emit_trace_event(
                state["run_id"],
                "MONITORING_CLEAN",
                "MONITORING",
                {"defect_count": 0},
            )
            self._record_log(
                production_state.jira_issue_id,
                LOG_LEVEL_SUCCESS,
                LOG_EVENT_DEFECT_DETECTED,
                "Monitoring scan completed — no defects detected.",
            )

        production_state.updated_timestamp = self._create_timestamp()
        return {"production_state": production_state}

    async def _run_graph_analytics_signal_node(self, state: ProductionGraphState) -> dict:
        """Derive enhancement signals from detected defects and flag them for the product backlog.

        Each defect signal is promoted to an enhancement signal so it can be tracked as
        a potential backlog item separate from the immediate defect remediation ticket
        that auto-spawn creates in `workflow_complete`.
        """
        production_state = state["production_state"]

        # Block if upstream already errored.
        if production_state.workflow_status == WorkflowStatus.ERROR:
            return {}

        has_defects = bool(production_state.defects_detected)

        if has_defects:
            enhancement_signals = [
                {
                    "type": "defect_follow_up",
                    "description": defect_signal.get("description", "Defect detected in production."),
                    "severity": defect_signal.get("severity", "medium"),
                    "source_defect": defect_signal,
                    "flagged_timestamp": self._create_timestamp(),
                }
                for defect_signal in production_state.defects_detected
            ]
            production_state.enhancement_signals = enhancement_signals
            production_state.workflow_status = WorkflowStatus.ENHANCEMENT_FLAGGED
            production_state.updated_timestamp = self._create_timestamp()
            self._append_audit_entry(
                production_state,
                "ENHANCEMENT_SIGNALS_FLAGGED",
                f"Flagged {len(enhancement_signals)} enhancement signal(s) from defect scan.",
            )
            self._emit_trace_event(
                state["run_id"],
                "ENHANCEMENT_SIGNALS_FLAGGED",
                "ANALYTICS",
                {"signal_count": len(enhancement_signals)},
            )
            self._record_log(
                production_state.jira_issue_id,
                LOG_LEVEL_INFO,
                LOG_EVENT_ENHANCEMENT_FLAGGED,
                f"{len(enhancement_signals)} enhancement signal(s) flagged for product backlog.",
            )

        return {"production_state": production_state}

    async def _run_graph_workflow_complete_node(self, state: ProductionGraphState) -> dict:
        """Mark the production run as complete and optionally auto-spawn intake runs for defects.

        Auto-spawning is triggered when all three conditions are met:
        1. `intake_workflow_trigger` is injected.
        2. `production_config.defect_intake_auto_spawn` is True (or config is absent).
        3. `defects_detected` is non-empty.

        Each defect signal results in one `intake_workflow_trigger` call; the returned
        run ID is recorded in `spawned_intake_run_ids` for traceability.
        """
        production_state = state["production_state"]

        # Block if upstream already errored.
        if production_state.workflow_status == WorkflowStatus.ERROR:
            return {"production_state": production_state, "route_name": "error_path"}

        # Determine whether to auto-spawn intake runs for detected defects.
        should_auto_spawn = (
            self._intake_workflow_trigger is not None
            and bool(production_state.defects_detected)
            and self._is_defect_auto_spawn_enabled()
        )

        if should_auto_spawn:
            for defect_signal in production_state.defects_detected:
                try:
                    spawned_run_id = await self._intake_workflow_trigger(defect_signal)
                    if spawned_run_id:
                        production_state.spawned_intake_run_ids.append(spawned_run_id)
                        self._append_audit_entry(
                            production_state,
                            "INTAKE_SPAWNED",
                            f"Spawned intake run '{spawned_run_id}' for defect: "
                            f"{defect_signal.get('description', 'unknown defect')}",
                        )
                except Exception as spawn_error:
                    logger.warning(
                        "Intake auto-spawn failed for run_id=%s defect=%s: %s",
                        state.get("run_id"),
                        defect_signal.get("type", "unknown"),
                        spawn_error,
                    )

        production_state.workflow_status = WorkflowStatus.PRODUCTION_COMPLETE
        production_state.updated_timestamp = self._create_timestamp()
        self._append_audit_entry(
            production_state,
            "PRODUCTION_COMPLETE",
            "Production workflow completed successfully.",
        )

        # Close the Jira issue when monitoring is clean — no defects means the
        # feature is live and done.  Skip closure when defects were detected so
        # the issue stays open for the bug-fix cycle to close it later.
        has_clean_monitoring = not bool(production_state.defects_detected)
        if self._jira_client is not None and has_clean_monitoring and production_state.jira_issue_id:
            self._close_jira_issue_safely(
                production_state.jira_issue_id, state.get("run_id", "")
            )
        self._emit_trace_event(
            state["run_id"],
            "PRODUCTION_WORKFLOW_COMPLETE",
            "COMPLETION",
            {
                "jira_issue_id": production_state.jira_issue_id,
                "spawned_intake_count": len(production_state.spawned_intake_run_ids),
            },
        )
        if self._admin_console_store is not None:
            try:
                self._admin_console_store.upsert_production_run(production_state)
            except Exception as store_error:
                logger.warning("upsert_production_run failed at workflow_complete: %s", store_error)

        return {"production_state": production_state, "route_name": "complete_path"}

    async def _run_graph_error_node(self, state: ProductionGraphState) -> dict:
        """Handle terminal error states and persist the final ERROR status."""
        production_state = state["production_state"]
        route_name = state.get("route_name", "error_path")

        if production_state.workflow_status != WorkflowStatus.ERROR:
            production_state.workflow_status = WorkflowStatus.ERROR

        production_state.updated_timestamp = self._create_timestamp()
        self._append_audit_entry(
            production_state,
            "ERROR",
            f"Production workflow terminated on {route_name}.",
        )

        # Record a stop event so the admin console surfaces this for operator follow-up.
        stop_event = WorkflowStopEvent(
            workflow_name=f"production_workflow — {production_state.jira_issue_id}",
            stop_reason="production_workflow_error",
            stop_summary=(
                f"Production workflow for {production_state.jira_issue_id} terminated on {route_name}. "
                f"Build run: {production_state.build_run_id}. "
                f"Error: {production_state.error_message or 'unspecified'}"
            ),
            checkpoint_id=None,
            requires_response=False,
            payload={
                "build_run_id": production_state.build_run_id,
                "jira_issue_id": production_state.jira_issue_id,
                "jira_issue_url": production_state.jira_issue_url,
                "error_phase": production_state.error_phase,
                "error_message": production_state.error_message,
            },
        )
        if self._admin_console_store is not None:
            try:
                self._admin_console_store.record_stop_event(stop_event)
            except Exception as store_error:
                logger.warning(
                    "record_stop_event failed for production error run_id=%s: %s",
                    state.get("run_id"),
                    store_error,
                )

        if self._admin_console_store is not None:
            try:
                self._admin_console_store.upsert_production_run(production_state)
            except Exception as store_error:
                logger.warning("upsert_production_run failed at error node: %s", store_error)

        return {"production_state": production_state, "route_name": route_name}

    # ── Private helpers ───────────────────────────────────────────────────────

    def _close_jira_issue_safely(self, jira_issue_id: str, run_id: str) -> None:
        """Transition the Jira issue to Done, logging failures without raising.

        Uses "Done" as the transition name; falls back to "Close Issue" for
        classic Jira project schemes that use a different label.
        """
        for transition_name in ("Done", "Close Issue", "Closed"):
            try:
                self._jira_client.transition_issue(jira_issue_id, transition_name)
                logger.info(
                    "Jira issue %s transitioned to '%s' after production completion (run_id=%s).",
                    jira_issue_id,
                    transition_name,
                    run_id,
                )
                self._record_log(
                    jira_issue_id,
                    LOG_LEVEL_SUCCESS,
                    "JIRA_ISSUE_CLOSED",
                    f"Jira issue {jira_issue_id} closed after successful production deployment.",
                )
                return
            except Exception as close_error:
                logger.debug(
                    "Transition '%s' not available for %s: %s",
                    transition_name,
                    jira_issue_id,
                    close_error,
                )
        logger.warning(
            "Could not close Jira issue %s — no matching Done/Close transition found (run_id=%s).",
            jira_issue_id,
            run_id,
        )

    def _is_defect_auto_spawn_enabled(self) -> bool:
        """Return True when production config permits automatic intake spawning for defects."""
        if self._production_config is None:
            return True
        return bool(getattr(self._production_config, "defect_intake_auto_spawn", True))

    def _create_checkpoint(
        self,
        production_state: ProductionState,
        task_name: str,
        run_id: str,
    ) -> str:
        """Create a HITL checkpoint and return its ID.

        Falls back to a generated ID when no `hitl_coordinator` is configured.
        """
        if self._hitl_coordinator is None:
            return f"checkpoint_{uuid4().hex[:12]}"
        try:
            checkpoint = self._hitl_coordinator.create_checkpoint(
                task_name=task_name,
                agent_role="ProductionWorkflowOrchestrator",
                task_output=production_state.model_dump_json(),
                requires_approval=True,
            )
            return checkpoint if isinstance(checkpoint, str) else checkpoint.checkpoint_id
        except Exception as checkpoint_error:
            logger.warning(
                "HITL coordinator create_checkpoint failed for task=%s run_id=%s: %s",
                task_name,
                run_id,
                checkpoint_error,
            )
            return f"checkpoint_{uuid4().hex[:12]}"

    def _build_thread_config(self, run_id: str) -> dict[str, Any]:
        """Scope a graph invocation to one run's checkpointer thread (thread_id == production_run_id).

        Passed to every ``ainvoke`` so the LangGraph checkpointer persists and correlates the
        production state under the run identifier, enabling native suspend/resume.
        """
        return {"configurable": {"thread_id": run_id}}

    def _append_audit_entry(
        self,
        production_state: ProductionState,
        event_name: str,
        details: str,
    ) -> None:
        """Append a timestamped entry to `production_state.audit_log`."""
        production_state.audit_log.append(
            {
                "timestamp": self._create_timestamp(),
                "event": event_name,
                "details": details,
            }
        )

    @staticmethod
    def _dedupe_defect_signals(defect_signals: list) -> list:
        """Collapse defect signals to one per distinct (type, description) signature.

        Monitoring backends can report the same fault many times (one row per failed request),
        and the workflow spawns one bug-fix intake per signal — so without de-duplication a single
        recurring defect would create dozens of identical bug-fix runs. Keeps the first signal for
        each distinct signature and preserves order.
        """
        deduped_signals: list = []
        seen_signatures: set = set()
        for defect_signal in defect_signals:
            signature = (str(defect_signal.get("type", "")), str(defect_signal.get("description", "")))
            if signature in seen_signatures:
                continue
            seen_signatures.add(signature)
            deduped_signals.append(defect_signal)
        return deduped_signals

    def _emit_trace_event(
        self,
        trace_id: str,
        event_name: str,
        workflow_phase: str,
        event_details: Optional[dict[str, Any]] = None,
    ) -> None:
        """Emit an observability trace event — always non-fatal."""
        if self._observability_tracer is None:
            return
        try:
            self._observability_tracer.emit_event(
                trace_id=trace_id,
                event_name=event_name,
                workflow_phase=workflow_phase,
                event_details=event_details or {},
            )
        except Exception as trace_error:
            logger.debug("Observability trace emission failed: %s", trace_error)

    def _record_log(
        self,
        ticket_id: str,
        level: str,
        event_type: str,
        message: str,
        checkpoint_id: Optional[str] = None,
        detail: Optional[dict] = None,
    ) -> None:
        """Write one execution log entry via the admin console store — always non-fatal."""
        if self._admin_console_store is None:
            return
        try:
            self._admin_console_store.record_execution_log_entry(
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

    @staticmethod
    def _create_run_id() -> str:
        """Generate a unique, time-ordered production run identifier."""
        return (
            f"production_run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}"
            f"_{uuid4().hex[:8]}"
        )

    @staticmethod
    def _create_timestamp() -> str:
        """Return the current UTC time as an ISO 8601 string."""
        return datetime.now(timezone.utc).isoformat()
