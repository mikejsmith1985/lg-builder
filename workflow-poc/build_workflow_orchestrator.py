"""
AI-Augmented Build Workflow Orchestrator.

Manages the lifecycle of a Jira ticket from developer assignment through
AI-assisted planning, developer tracking, PR review, and deployment hand-off.
Uses LangGraph-native state management (the same pattern as
LangGraphWorkflowOrchestrator): the graph is compiled WITH a checkpointer, every
run is scoped by ``thread_id == build_run_id``, the two HITL pauses suspend the
graph via the dynamic ``interrupt()`` primitive, and a paused run resumes with
``Command(resume=…)`` from the exact interrupt — never replayed from the top.

Workflow graph:
  assignment → planning → implementation_tracking ──interrupt()──▶ (suspended: WAITING_DEV)
                                    ▲                                  │ resume = PR URL
                               (reject_code)                          ▼
                                    │                            pr_review ──interrupt()──▶ (suspended: WAITING_PR_REVIEW)
                                    │                                 │ resume = decision
                                    └──────────────────── route_after_pr_review
                                                                      ↓ approve
                                                                merge_deploy → END
                                                                      ↓ reject_requirements
                                                                   error → END
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import logging
from typing import Any, Optional, TypedDict
from uuid import uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt

from checkpointer_factory import build_workflow_serde
from admin_console_models import (
    LOG_EVENT_AI_PLAN_GENERATED,
    LOG_EVENT_BUILD_ASSIGNED,
    LOG_EVENT_DEPLOYED,
    LOG_EVENT_PR_REVIEWED,
    LOG_EVENT_PR_SUBMITTED,
    LOG_LEVEL_ERROR,
    LOG_LEVEL_INFO,
    LOG_LEVEL_SUCCESS,
    LOG_LEVEL_WARNING,
    WorkflowExecutionLogEntry,
    WorkflowStopEvent,
)
from schemas import BuildState, ImplementationPlan, WorkflowStatus

logger = logging.getLogger(__name__)


# ── Graph state ───────────────────────────────────────────────────────────────


class BuildGraphState(TypedDict, total=False):
    """State payload exchanged between nodes in the compiled build workflow graph.

    Workflow-state persistence and the HITL pauses are owned by LangGraph: state is checkpointed
    per super-step under ``thread_id == build_run_id`` and each pause uses the dynamic
    ``interrupt()`` primitive. There are therefore no hand-rolled pause/resume flags here — the
    framework tracks whether a thread is suspended (``aget_state(...).next``) and resumes it with
    ``Command(resume)``.
    """

    run_id: str
    build_state: BuildState
    route_name: str  # "merge_path" | "reject_code_path" | "reject_requirements_path" | "error_path"


# ── Result dataclass ──────────────────────────────────────────────────────────


@dataclass
class BuildWorkflowExecutionResult:
    """Result metadata returned for each build workflow run or resume call."""

    run_id: str
    route_name: str
    is_interrupted: bool
    checkpoint_id: Optional[str]
    build_state: BuildState


# ── Routing functions (module-level, not methods) ─────────────────────────────


def _route_after_implementation_tracking(state: BuildGraphState) -> str:
    """Route to error on upstream failure, or advance to PR review once the developer's PR is in.

    Evaluated only after the developer-tracking ``interrupt()`` has been resumed (the framework
    suspends the graph in place at the pause, so this edge is not reached while waiting).
    """
    build_state = state.get("build_state")
    is_error_state = (
        build_state is not None
        and getattr(build_state, "workflow_status", None) == WorkflowStatus.ERROR
    )
    if is_error_state:
        return "error"
    return "pr_review"


def _route_after_pr_review(state: BuildGraphState) -> str:
    """Route based on the resumed PR review decision.

    Evaluated only after the PR-review ``interrupt()`` has been resumed. ``reject_code`` loops back
    to developer tracking (which interrupts again for a fresh PR); ``reject_requirements`` and any
    unknown decision fall through to the error node for stop-event recording.
    """
    route = state.get("route_name", "")
    if route == "merge_path":
        return "merge_deploy"
    if route == "reject_code_path":
        return "implementation_tracking"
    return "error"


# ── Deploy-state decision (module-level, pure) ─────────────────────────────────

# Auto-spawned bug-fix builds carry these synthetic identifiers (set by
# production_workflow_runner._build_intake_trigger). They are the reliable signal that a
# build is fixing a production defect and must therefore deploy the CORRECTED app.
_BUG_FIX_JIRA_ID_PREFIX = "DEFECT-"
_BUG_FIX_INTAKE_TICKET_PREFIX = "AUTO-DEFECT"


def should_deploy_with_introduced_bug(
    jira_issue_id: str,
    intake_ticket_id: str,
    is_demo_defect_enabled: bool,
) -> bool:
    """Decide whether this build should deploy the genuinely buggy hello-world.

    The POC's production phase needs a real defect to detect: the buggy hello-world
    omits the '!' and its /hello endpoint returns HTTP 500, which real Azure App Insights
    records as a failed_request. To keep the loop self-driving and production-faithful:

    * The INITIAL feature build deploys the buggy app (so monitoring finds the defect) —
      but only when the demo gate is on, so normal production builds never ship a bug.
    * A BUG-FIX build (auto-spawned from a detected defect, recognisable by its synthetic
      DEFECT-/AUTO-DEFECT identifiers) always deploys the corrected app so the
      failed_request clears and the production run can complete cleanly.

    Returns True only for the initial build under an enabled demo gate.
    """
    if not is_demo_defect_enabled:
        return False
    is_bug_fix_build = (jira_issue_id or "").upper().startswith(_BUG_FIX_JIRA_ID_PREFIX) or (
        intake_ticket_id or ""
    ).upper().startswith(_BUG_FIX_INTAKE_TICKET_PREFIX)
    return not is_bug_fix_build


# ── Orchestrator ──────────────────────────────────────────────────────────────


class BuildWorkflowOrchestrator:
    """Orchestrate the AI-Augmented Build Workflow using a compiled LangGraph.

    Coordinates developer assignment, AI implementation planning, HITL pauses
    at two checkpoints (developer tracking and PR review), merge/reject routing,
    and deployment hand-off.  All state is persisted externally so the admin
    console can query it independently of in-process memory.
    """

    def __init__(
        self,
        assignment_service: Any,
        planning_service: Any,
        # Deprecated and unused: workflow-state persistence is owned entirely by the LangGraph
        # checkpointer now. Accepted (and ignored) only so existing call sites keep constructing
        # until it is removed in the final Phase 6 cleanup together with the
        # FileStateCheckpointer/SQLiteStateCheckpointer classes.
        state_checkpointer: Optional[Any] = None,
        hitl_coordinator: Optional[Any] = None,
        admin_console_store: Optional[Any] = None,
        observability_tracer: Optional[Any] = None,
        build_config: Optional[Any] = None,
        aca_deployment_service: Optional[Any] = None,
        is_demo_defect_enabled: bool = False,
        workflow_checkpointer: Optional[BaseCheckpointSaver] = None,
    ) -> None:
        """Initialise the orchestrator and compile the LangGraph workflow.

        Args:
            assignment_service: Service with an async `process_request` method that
                assigns a developer to a Jira issue.
            planning_service: Service with an async `process_request` method that
                generates an AI implementation plan from Jira content.
            state_checkpointer: Deprecated and ignored — LangGraph owns workflow-state
                persistence via the checkpointer now (kept only for call-site compatibility).
            hitl_coordinator: Optional HITL coordinator for creating checkpoints.
            admin_console_store: Optional store for recording stop events and
                upserting build runs for the live admin console timeline.
            observability_tracer: Optional tracer for emitting workflow events.
            build_config: Optional build workflow configuration object (reserved
                for future use; not yet consumed in this implementation).
            workflow_checkpointer: LangGraph checkpointer that owns durable workflow
                state. A durable one (SQLite/Postgres) is passed in production; when
                none is supplied (tests, single-process demos) an in-memory saver is
                used so the graph is always compiled with a checkpointer and every run
                is thread_id-scoped, suspended, and resumed natively.
        """
        self._assignment_service = assignment_service
        self._planning_service = planning_service
        self._hitl_coordinator = hitl_coordinator
        self._admin_console_store = admin_console_store
        self._observability_tracer = observability_tracer
        self._build_config = build_config
        # Optional ACA deployment service: when provided, merge_deploy actually
        # deploys to Azure Container Apps (POC mode).  Absent in normal operation
        # and in tests — mock it when SIM_BUILD_MODE is not available.
        self._aca_deployment_service = aca_deployment_service
        # Demo gate: when True, the INITIAL feature build genuinely deploys the buggy
        # hello-world (missing '!'), so the deployed /hello endpoint returns HTTP 500 and
        # real App Insights records a failed_request the monitoring scan detects. Bug-fix
        # builds always deploy clean. When False (normal operation) every deploy is clean.
        self._is_demo_defect_enabled = is_demo_defect_enabled
        # LangGraph owns workflow-state persistence. A checkpointer is always present: production
        # passes a durable one (SQLite/Postgres via build_checkpointer); when none is supplied we
        # default to an in-memory saver so the graph is always compiled with one and every run is
        # thread_id-scoped, suspended at interrupt(), and resumed natively.
        self._workflow_checkpointer = workflow_checkpointer or InMemorySaver(serde=build_workflow_serde())
        self._compiled_graph = self._build_graph()

    # ── Graph compilation ─────────────────────────────────────────────────────

    def _build_graph(self):
        """Compile and return the LangGraph StateGraph for the build workflow."""
        graph = StateGraph(BuildGraphState)

        graph.add_node("assignment", self._run_graph_assignment_node)
        graph.add_node("planning", self._run_graph_planning_node)
        graph.add_node("implementation_tracking", self._run_graph_implementation_tracking_node)
        graph.add_node("pr_review", self._run_graph_pr_review_node)
        graph.add_node("merge_deploy", self._run_graph_merge_deploy_node)
        graph.add_node("error", self._run_graph_error_node)

        graph.set_entry_point("assignment")

        graph.add_edge("assignment", "planning")
        graph.add_edge("planning", "implementation_tracking")

        # No END branch on the pause paths: native interrupt() suspends the graph in place, so the
        # conditional edges are only evaluated after a resume (developer PR in / reviewer decided).
        graph.add_conditional_edges(
            "implementation_tracking",
            _route_after_implementation_tracking,
            {"pr_review": "pr_review", "error": "error"},
        )
        graph.add_conditional_edges(
            "pr_review",
            _route_after_pr_review,
            {"merge_deploy": "merge_deploy", "implementation_tracking": "implementation_tracking", "error": "error"},
        )
        graph.add_edge("merge_deploy", END)
        graph.add_edge("error", END)

        # Always compile with the checkpointer (one is guaranteed by __init__): state is persisted
        # automatically per super-step under the run's thread_id, enabling native pause/resume.
        return graph.compile(checkpointer=self._workflow_checkpointer)

    # ── Public API ────────────────────────────────────────────────────────────

    async def run_workflow(
        self,
        jira_issue_id: str,
        jira_issue_url: Optional[str],
        jira_content: dict[str, Any],
        intake_ticket_id: str,
        existing_run_id: Optional[str] = None,
    ) -> BuildWorkflowExecutionResult:
        """Start a new build workflow run for a Jira issue.

        Creates an initial `BuildState`, invokes the compiled graph, persists the
        resulting state, and returns a `BuildWorkflowExecutionResult` describing
        whether the workflow completed or interrupted at a HITL checkpoint.

        Args:
            jira_issue_id: The Jira issue key (e.g. "PROJ-1").
            jira_issue_url: Full URL to the Jira issue.
            jira_content: Dict of Jira field values forwarded to the planning agent.
            intake_ticket_id: The originating ServiceNow ticket ID.
            existing_run_id: Optional pre-assigned run ID (e.g. from the API layer).
                When supplied, the orchestrator re-uses it instead of generating a new
                UUID so the API record and the orchestrator state share a single key.

        Returns:
            A `BuildWorkflowExecutionResult` with the run outcome.
        """
        run_id = existing_run_id or self._create_run_id()
        now_timestamp = self._create_timestamp()
        build_state = BuildState(
            build_run_id=run_id,
            intake_ticket_id=intake_ticket_id,
            jira_issue_id=jira_issue_id,
            jira_issue_url=jira_issue_url,
            workflow_status=WorkflowStatus.ASSIGNED,
            created_timestamp=now_timestamp,
            updated_timestamp=now_timestamp,
        )
        # Store jira_content for the planning node via build_state audit_log metadata
        # (the planning node reads it back from the initial graph state key).
        initial_state: BuildGraphState = {
            "run_id": run_id,
            "build_state": build_state,
            "route_name": "error_path",
        }
        # Attach jira_content so the planning node can access it without a separate field.
        initial_state["_jira_content"] = jira_content  # type: ignore[typeddict-unknown-key]

        self._emit_trace_event(run_id, "BUILD_WORKFLOW_STARTED", "ORCHESTRATION", {"jira_issue_id": jira_issue_id})

        try:
            final_state = await self._compiled_graph.ainvoke(
                initial_state, config=self._build_thread_config(run_id)
            )
            return self._finalize_invocation(run_id, final_state)
        except Exception as orchestration_error:
            logger.exception("Unhandled error in build workflow run_id=%s: %s", run_id, orchestration_error)
            build_state.workflow_status = WorkflowStatus.ERROR
            build_state.error_phase = "ORCHESTRATION"
            build_state.error_message = str(orchestration_error)
            build_state.updated_timestamp = self._create_timestamp()
            return BuildWorkflowExecutionResult(
                run_id=run_id,
                route_name="error_path",
                is_interrupted=False,
                checkpoint_id=None,
                build_state=build_state,
            )

    async def resume_workflow(
        self,
        run_id: str,
        responder_input: str,
        resume_context: str,
    ) -> BuildWorkflowExecutionResult:
        """Resume a suspended build workflow from its interrupt with a human response.

        The graph thread (thread_id == build_run_id) is paused at whichever HITL pause node
        suspended it; passing ``Command(resume=responder_input)`` returns that input from the
        suspended ``interrupt()`` and continues execution from that exact point — recording the PR
        URL or the review decision in-graph rather than replaying from the top.

        Args:
            run_id: The workflow run identifier returned by `run_workflow`.
            responder_input: The raw human input (e.g. a PR URL or "approve").
            resume_context: Semantic tag describing the response type — "dev_submitted_pr" or
                "pr_review_decision". Informational only now: the suspended interrupt determines
                where the value lands, so this is kept for runner/caller compatibility.

        Returns:
            A `BuildWorkflowExecutionResult` with the updated run outcome.
        """
        thread_config = self._build_thread_config(run_id)
        self._emit_trace_event(
            run_id,
            "BUILD_WORKFLOW_RESUMED",
            "HITL",
            {"resume_context": resume_context, "response_length": len(responder_input)},
        )

        try:
            final_state = await self._compiled_graph.ainvoke(
                Command(resume=responder_input), config=thread_config
            )
            return self._finalize_invocation(run_id, final_state)
        except Exception as orchestration_error:
            logger.exception("Unhandled error in build workflow resume run_id=%s: %s", run_id, orchestration_error)
            # Recover the latest known state from the checkpointer so the error result is meaningful.
            error_snapshot = await self._compiled_graph.aget_state(thread_config)
            build_state = (
                error_snapshot.values.get("build_state")
                if error_snapshot is not None and error_snapshot.values
                else None
            )
            if build_state is None:
                raise
            build_state.workflow_status = WorkflowStatus.ERROR
            build_state.error_phase = "ORCHESTRATION"
            build_state.error_message = str(orchestration_error)
            build_state.updated_timestamp = self._create_timestamp()
            return BuildWorkflowExecutionResult(
                run_id=run_id,
                route_name="error_path",
                is_interrupted=False,
                checkpoint_id=None,
                build_state=build_state,
            )

    # ── Invocation finalization ─────────────────────────────────────────────────

    def _finalize_invocation(
        self, run_id: str, final_state: BuildGraphState
    ) -> BuildWorkflowExecutionResult:
        """Turn a finished/suspended graph invocation into a BuildWorkflowExecutionResult.

        Two terminal shapes, for both run and resume:
        - **Interrupt** — the graph suspended at an ``interrupt()`` (a ``__interrupt__`` marker is
          present). The Review-Queue checkpoint, audit/trace, and admin-store upsert are created
          here, exactly once per suspension (placing them in the pause node would re-fire them,
          because the node re-runs its pre-interrupt body on resume). LangGraph has already
          persisted the suspended workflow state under the run's thread_id.
        - **Completion / failure** — the merge/deploy and error nodes own their own persistence; the
          final state is already saved by the checkpointer, so this only shapes the result.
        """
        build_state = final_state["build_state"]
        if final_state.get("__interrupt__"):
            checkpoint_id = self._on_suspension(run_id, build_state)
            return BuildWorkflowExecutionResult(
                run_id=run_id,
                route_name=final_state.get("route_name", "error_path"),
                is_interrupted=True,
                checkpoint_id=checkpoint_id,
                build_state=build_state,
            )
        return BuildWorkflowExecutionResult(
            run_id=run_id,
            route_name=final_state.get("route_name", "error_path"),
            is_interrupted=False,
            checkpoint_id=None,
            build_state=build_state,
        )

    def _on_suspension(self, run_id: str, build_state: BuildState) -> str:
        """Create the Review-Queue checkpoint + operator surfaces for a paused build run.

        Called once per suspension by ``_finalize_invocation``. The suspended workflow state itself
        is already persisted by the LangGraph checkpointer under the run's thread_id; this only
        creates the operator-facing checkpoint, audit/trace entries, and admin-store upsert. Which
        pause it is — developer tracking vs PR review — is read from the workflow status the pause
        node set just before it interrupted.
        """
        is_pr_review_pause = build_state.workflow_status == WorkflowStatus.WAITING_PR_REVIEW
        if is_pr_review_pause:
            pr_link = build_state.pr_url or "PR URL not recorded"
            checkpoint_id = self._create_checkpoint(
                build_state=build_state,
                task_name="build_waiting_pr_review",
                run_id=run_id,
                extra_summary=f"PR ready for review: {pr_link}\nReply with: approve | reject_code | reject_requirements",
            )
            self._append_audit_entry(
                build_state,
                "WAITING_PR_REVIEW",
                f"Workflow paused awaiting PR review decision. PR: {pr_link}. Checkpoint: {checkpoint_id}",
            )
            self._emit_trace_event(
                run_id,
                "WORKFLOW_PAUSED_WAITING_PR_REVIEW",
                "PR_REVIEW",
                {"checkpoint_id": checkpoint_id, "pr_url": build_state.pr_url},
            )
        else:
            checkpoint_id = self._create_checkpoint(
                build_state=build_state,
                task_name="build_waiting_dev",
                run_id=run_id,
            )
            self._append_audit_entry(
                build_state,
                "WAITING_DEV",
                f"Workflow paused awaiting developer PR submission. Checkpoint: {checkpoint_id}",
            )
            self._emit_trace_event(
                run_id,
                "WORKFLOW_PAUSED_WAITING_DEV",
                "IMPLEMENTATION",
                {"checkpoint_id": checkpoint_id},
            )

        if self._admin_console_store is not None:
            try:
                self._admin_console_store.upsert_build_run(build_state)
            except Exception as store_error:
                logger.warning("upsert_build_run failed at HITL pause: %s", store_error)
        return checkpoint_id

    # ── Graph nodes ───────────────────────────────────────────────────────────

    async def _run_graph_assignment_node(self, state: BuildGraphState) -> dict:
        """Assign a developer to the Jira issue.

        Runs once at the start of a run. Native resume continues from the suspended pause node, so
        this node is never re-entered on resume; the idempotency guard below only guards an explicit
        re-run of the same thread.
        """
        build_state = state["build_state"]

        # Check if assignment service already ran (developer already assigned).
        if build_state.assigned_developer:
            return {}

        try:
            assignment_response = await self._assignment_service.process_request({
                "jira_issue_id": build_state.jira_issue_id,
                "jira_issue_url": build_state.jira_issue_url,
            })
        except Exception as assignment_error:
            logger.error("Assignment service raised an exception: %s", assignment_error)
            assignment_response = {"success": False, "error_message": str(assignment_error)}

        is_assignment_successful = assignment_response.get("success", False)

        if is_assignment_successful:
            build_state.assigned_developer = assignment_response.get("assigned_developer")
            build_state.assigned_timestamp = self._create_timestamp()
            build_state.updated_timestamp = self._create_timestamp()
            self._append_audit_entry(
                build_state,
                "DEVELOPER_ASSIGNED",
                f"Developer assigned: {build_state.assigned_developer}",
            )
            self._emit_trace_event(
                state["run_id"],
                "DEVELOPER_ASSIGNED",
                "ASSIGNMENT",
                {"developer": build_state.assigned_developer},
            )
            self._record_log(
                build_state.intake_ticket_id,
                LOG_LEVEL_INFO,
                LOG_EVENT_BUILD_ASSIGNED,
                f"Developer assigned: {build_state.assigned_developer}",
            )
            return {"build_state": build_state}

        # Assignment failed — route to error.
        error_message = assignment_response.get("error_message", "Assignment service returned failure.")
        build_state.workflow_status = WorkflowStatus.ERROR
        build_state.error_phase = "assignment"
        build_state.error_message = error_message
        build_state.updated_timestamp = self._create_timestamp()
        self._append_audit_entry(build_state, "ASSIGNMENT_FAILED", error_message)
        self._emit_trace_event(
            state["run_id"],
            "ASSIGNMENT_FAILED",
            "ASSIGNMENT",
            {"error_message": error_message},
        )
        return {
            "build_state": build_state,
            "route_name": "error_path",
        }

    async def _run_graph_planning_node(self, state: BuildGraphState) -> dict:
        """Generate an AI implementation plan from the Jira issue content.

        Planning failures are non-fatal: a deterministic fallback plan is
        substituted so the workflow never stalls at this phase.
        """
        build_state = state["build_state"]

        # Block progress if assignment already failed.
        if build_state.workflow_status == WorkflowStatus.ERROR:
            return {}

        # Skip if planning already completed (e.g. an explicit re-run of the same thread).
        if build_state.implementation_plan is not None:
            return {}

        jira_content = state.get("_jira_content") or {}  # type: ignore[misc]
        planning_request = {
            "jira_issue_id": build_state.jira_issue_id,
            "jira_issue_url": build_state.jira_issue_url,
            "jira_content": jira_content,
        }

        try:
            planning_response = await self._planning_service.process_request(planning_request)
        except Exception as planning_error:
            logger.warning(
                "Planning service raised an exception for run_id=%s; using fallback plan: %s",
                state.get("run_id"),
                planning_error,
            )
            planning_response = {"success": False, "error_message": str(planning_error)}

        is_planning_successful = planning_response.get("success", False)

        if is_planning_successful:
            raw_plan = planning_response.get("implementation_plan", {})
            implementation_plan = ImplementationPlan(
                summary=raw_plan.get("summary", ""),
                approach=raw_plan.get("approach", ""),
                task_breakdown=raw_plan.get("task_breakdown", []),
                technical_notes=raw_plan.get("technical_notes", []),
                suggested_test_cases=raw_plan.get("suggested_test_cases", []),
                estimated_complexity=raw_plan.get("estimated_complexity"),
                generated_timestamp=self._create_timestamp(),
            )
        else:
            # Deterministic fallback plan so the workflow always reaches dev tracking.
            fallback_reason = planning_response.get("error_message", "Planning service unavailable.")
            logger.warning(
                "Using fallback implementation plan for run_id=%s. Reason: %s",
                state.get("run_id"),
                fallback_reason,
            )
            implementation_plan = ImplementationPlan(
                summary="Implementation plan unavailable — proceeding with developer-defined approach.",
                approach="Developer to define the implementation approach based on Jira acceptance criteria.",
                task_breakdown=["Review Jira acceptance criteria", "Define implementation approach", "Implement and test"],
                technical_notes=["AI planning service was unavailable at workflow start time."],
                suggested_test_cases=["Verify acceptance criteria are met", "Run existing test suite"],
                generated_timestamp=self._create_timestamp(),
            )

        build_state.implementation_plan = implementation_plan
        build_state.plan_generated_timestamp = self._create_timestamp()
        build_state.workflow_status = WorkflowStatus.AI_PLANNING
        build_state.updated_timestamp = self._create_timestamp()
        self._append_audit_entry(
            build_state,
            "IMPLEMENTATION_PLAN_GENERATED",
            f"Plan summary: {implementation_plan.summary[:120]}",
        )
        self._emit_trace_event(
            state["run_id"],
            "IMPLEMENTATION_PLAN_GENERATED",
            "PLANNING",
            {"is_fallback": not is_planning_successful},
        )
        self._record_log(
            build_state.jira_issue_id,
            LOG_LEVEL_INFO if is_planning_successful else LOG_LEVEL_WARNING,
            LOG_EVENT_AI_PLAN_GENERATED,
            "AI implementation plan generated"
            if is_planning_successful
            else "Fallback implementation plan used (planning service unavailable)",
        )
        return {"build_state": build_state}

    async def _run_graph_implementation_tracking_node(self, state: BuildGraphState) -> dict:
        """Pause for the developer's PR via native ``interrupt()``, then record it on resume.

        Entered on first run and again on the ``reject_code`` loop-back. It sets ``WAITING_DEV`` and
        genuinely suspends the graph at ``interrupt()``; the checkpointer persists the suspended
        state under thread_id == build_run_id. The Review-Queue checkpoint + notification are created
        once by the caller (``_finalize_invocation``) when it sees the interrupt — placing them here
        would re-fire them, because the node re-runs its pre-interrupt body on resume. On resume the
        developer's PR URL is returned from ``interrupt()`` and execution continues to PR review.
        """
        build_state = state["build_state"]

        # Block if upstream assignment already errored.
        if build_state.workflow_status == WorkflowStatus.ERROR:
            return {"route_name": "error_path"}

        # Pause for the developer (set the status the caller reads to build the right checkpoint).
        build_state.workflow_status = WorkflowStatus.WAITING_DEV
        build_state.updated_timestamp = self._create_timestamp()
        submitted_pr_url = interrupt(
            {
                "task": "build_waiting_dev",
                "jira_issue_id": build_state.jira_issue_id,
                "intake_ticket_id": build_state.intake_ticket_id,
            }
        )

        # Reached only on resume — the developer submitted a PR.
        pr_url = (submitted_pr_url or "").strip()
        build_state.pr_url = pr_url if pr_url else None
        build_state.pr_submitted_timestamp = self._create_timestamp()
        build_state.updated_timestamp = self._create_timestamp()
        self._append_audit_entry(build_state, "PR_SUBMITTED", f"PR URL: {pr_url}")
        self._emit_trace_event(
            state["run_id"],
            "PR_SUBMITTED",
            "IMPLEMENTATION",
            {"pr_url": pr_url},
        )
        self._record_log(
            build_state.intake_ticket_id,
            LOG_LEVEL_INFO,
            LOG_EVENT_PR_SUBMITTED,
            f"Pull request submitted: {pr_url}",
        )
        return {"build_state": build_state}

    async def _run_graph_pr_review_node(self, state: BuildGraphState) -> dict:
        """Pause for a human PR reviewer via native ``interrupt()``, then record their decision.

        Sets ``WAITING_PR_REVIEW`` and suspends the graph at ``interrupt()`` (the caller creates the
        Review-Queue checkpoint once per suspension). On resume the reviewer's decision is returned
        from ``interrupt()`` and mapped to a route: ``approve`` → merge, ``reject_code`` → loop back
        to developer tracking, ``reject_requirements`` (or anything unknown) → error.
        """
        build_state = state["build_state"]

        # Pause for review (set the status the caller reads to build the right checkpoint).
        build_state.workflow_status = WorkflowStatus.WAITING_PR_REVIEW
        build_state.updated_timestamp = self._create_timestamp()
        reviewer_decision = interrupt(
            {
                "task": "build_waiting_pr_review",
                "pr_url": build_state.pr_url,
                "jira_issue_id": build_state.jira_issue_id,
                "options": ["approve", "reject_code", "reject_requirements"],
            }
        )

        # Reached only on resume — record the reviewer's decision.
        raw_decision = (reviewer_decision or "").strip().lower()
        build_state.pr_review_decision = raw_decision
        build_state.pr_review_timestamp = self._create_timestamp()
        build_state.updated_timestamp = self._create_timestamp()
        self._append_audit_entry(build_state, "PR_REVIEW_DECISION", f"Decision: {raw_decision}")
        self._emit_trace_event(
            state["run_id"],
            "PR_REVIEW_DECISION",
            "PR_REVIEW",
            {"decision": raw_decision},
        )
        self._record_log(
            build_state.intake_ticket_id,
            LOG_LEVEL_SUCCESS if raw_decision == "approve" else LOG_LEVEL_WARNING,
            LOG_EVENT_PR_REVIEWED,
            f"PR review decision: {raw_decision}",
        )

        if raw_decision == "approve":
            determined_route = "merge_path"
        elif raw_decision == "reject_code":
            determined_route = "reject_code_path"
        elif raw_decision == "reject_requirements":
            determined_route = "reject_requirements_path"
        else:
            determined_route = "error_path"

        return {"build_state": build_state, "route_name": determined_route}

    async def _run_graph_merge_deploy_node(self, state: BuildGraphState) -> dict:
        """Merge the PR and deploy to ACA when a deployment service is configured.

        When aca_deployment_service is injected, toggles the INTRODUCE_BUG env
        var on the hello-world ACA app so the running service reflects the build.
        The deploy decision (buggy vs clean) is read from build_state.pr_url:
        a pr_url containing 'bug' or a build_run_id starting with 'bug_' is
        treated as a bug-fix deployment (introduce_bug=False); all other builds
        are also clean (introduce_bug=False) unless build metadata says otherwise.

        The source of truth for whether to introduce a bug is the
        _introduce_bug flag set on the ACA deployment service at construction —
        the orchestrator simply calls deploy() and records the outcome.
        """
        build_state = state["build_state"]
        build_state.workflow_status = WorkflowStatus.DEPLOYING
        build_state.merge_timestamp = self._create_timestamp()
        build_state.updated_timestamp = self._create_timestamp()

        deploy_detail = "PR merged — deployment initiated."
        deploy_url: Optional[str] = None

        if self._aca_deployment_service is not None:
            try:
                # Deploy the app in the state this build genuinely produced: the initial
                # feature build ships the missing-'!' defect (demo gate on), while a
                # bug-fix build — auto-spawned from a production defect — ships the fix.
                should_introduce_bug = should_deploy_with_introduced_bug(
                    jira_issue_id=build_state.jira_issue_id,
                    intake_ticket_id=build_state.intake_ticket_id,
                    is_demo_defect_enabled=self._is_demo_defect_enabled,
                )
                deployment_result = self._aca_deployment_service.deploy(introduce_bug=should_introduce_bug)
                if deployment_result.success:
                    deploy_url = deployment_result.app_url
                    deploy_detail = (
                        f"PR merged and deployed to ACA — "
                        f"INTRODUCE_BUG={deployment_result.introduce_bug} — "
                        f"URL: {deployment_result.app_url}/hello"
                    )
                    logger.info(
                        "ACA deployment succeeded for build %s: %s",
                        state.get("run_id"),
                        deploy_detail,
                    )
                else:
                    deploy_detail = (
                        f"PR merged — ACA deployment failed (non-fatal): "
                        f"{deployment_result.error_message}"
                    )
                    logger.warning(
                        "ACA deployment failed for build %s (workflow continues): %s",
                        state.get("run_id"),
                        deployment_result.error_message,
                    )
            except Exception as deploy_error:
                deploy_detail = f"PR merged — ACA deployment error (non-fatal): {deploy_error}"
                logger.warning(
                    "ACA deployment raised for build %s (workflow continues): %s",
                    state.get("run_id"),
                    deploy_error,
                )

        self._append_audit_entry(build_state, "DEPLOYING", deploy_detail)
        self._emit_trace_event(
            state["run_id"],
            "DEPLOYING",
            "DEPLOYMENT",
            {"jira_issue_id": build_state.jira_issue_id, "deploy_url": deploy_url or ""},
        )
        self._record_log(
            build_state.jira_issue_id,
            LOG_LEVEL_SUCCESS,
            LOG_EVENT_DEPLOYED,
            deploy_detail,
        )
        if self._admin_console_store is not None:
            try:
                self._admin_console_store.upsert_build_run(build_state)
            except Exception as store_error:
                logger.warning("upsert_build_run failed at merge_deploy: %s", store_error)

        return {
            "build_state": build_state,
            "route_name": "merge_path",
        }

    async def _run_graph_error_node(self, state: BuildGraphState) -> dict:
        """Handle terminal error states, including requirements rejection stop events."""
        build_state = state["build_state"]
        route_name = state.get("route_name", "error_path")

        if route_name == "reject_requirements_path":
            # Requirements were rejected by reviewer — record a stop event so the
            # admin console surfaces this for PO follow-up.
            stop_event = WorkflowStopEvent(
                workflow_name=f"build_workflow — {build_state.jira_issue_id}",
                stop_reason="requirements_unclear",
                stop_summary=(
                    f"PR reviewer rejected requirements for {build_state.jira_issue_id}. "
                    f"Original intake ticket: {build_state.intake_ticket_id}. "
                    "Requirements must be refined before development can continue."
                ),
                checkpoint_id=None,
                requires_response=True,
                payload={
                    "intake_ticket_id": build_state.intake_ticket_id,
                    "jira_issue_id": build_state.jira_issue_id,
                    "jira_issue_url": build_state.jira_issue_url,
                    "pr_url": build_state.pr_url,
                    "pr_review_decision": build_state.pr_review_decision,
                },
            )
            if self._admin_console_store is not None:
                try:
                    self._admin_console_store.record_stop_event(stop_event)
                except Exception as store_error:
                    logger.warning(
                        "record_stop_event failed for reject_requirements run_id=%s: %s",
                        state.get("run_id"),
                        store_error,
                    )
            self._emit_trace_event(
                state["run_id"],
                "REQUIREMENTS_REJECTED",
                "PR_REVIEW",
                {"intake_ticket_id": build_state.intake_ticket_id},
            )

        build_state.workflow_status = WorkflowStatus.ERROR
        build_state.updated_timestamp = self._create_timestamp()
        self._append_audit_entry(
            build_state,
            "ERROR",
            f"Workflow terminated on {route_name}.",
        )
        if self._admin_console_store is not None:
            try:
                self._admin_console_store.upsert_build_run(build_state)
            except Exception as store_error:
                logger.warning("upsert_build_run failed at error node: %s", store_error)

        return {"build_state": build_state, "route_name": route_name}

    # ── Private helpers ───────────────────────────────────────────────────────

    def _create_checkpoint(
        self, build_state: BuildState, task_name: str, run_id: str,
        extra_summary: str | None = None,
    ) -> str:
        """Create a HITL checkpoint and return its ID.

        Falls back to a generated ID when no `hitl_coordinator` is configured.
        extra_summary is injected into task_output so it appears in notifications.
        """
        if self._hitl_coordinator is None:
            return f"checkpoint_{uuid4().hex[:12]}"
        try:
            task_output = build_state.model_dump_json()
            if extra_summary:
                import json as _json
                try:
                    payload = _json.loads(task_output)
                    payload["_checkpoint_summary"] = extra_summary
                    task_output = _json.dumps(payload)
                except Exception:
                    pass
            checkpoint = self._hitl_coordinator.create_checkpoint(
                task_name=task_name,
                agent_role="BuildWorkflowOrchestrator",
                task_output=task_output,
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
        """Scope a graph invocation to one run's checkpointer thread (thread_id == build_run_id).

        Passed to every ``ainvoke`` so the LangGraph checkpointer persists and correlates the build
        state under the run identifier, enabling native suspend/resume.
        """
        return {"configurable": {"thread_id": run_id}}

    def _append_audit_entry(
        self, build_state: BuildState, event_name: str, details: str
    ) -> None:
        """Append a timestamped entry to `build_state.audit_log`."""
        build_state.audit_log.append(
            {
                "timestamp": self._create_timestamp(),
                "event": event_name,
                "details": details,
            }
        )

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
        """Generate a unique, time-ordered run identifier."""
        return (
            f"build_run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}"
            f"_{uuid4().hex[:8]}"
        )

    @staticmethod
    def _create_timestamp() -> str:
        """Return the current UTC time as an ISO 8601 string."""
        return datetime.now(timezone.utc).isoformat()
