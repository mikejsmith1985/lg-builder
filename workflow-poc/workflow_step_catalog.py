"""
Single source of truth for the intake workflow's step catalog.

Historically the list of workflow steps was hardcoded in five places that had to be
edited in lockstep to add one step: the ALLOWED_WORKFLOW_STEP_IDS frozenset, the
orchestrator's step->node mapping, the per-step node wiring, the blueprint validation
rules, and the frontend card dispatch. This module collapses the *backend* copies into
one declarative catalog. Every other backend layer now reads from STEP_CATALOG instead
of keeping its own copy:

  - admin_console_models.ALLOWED_WORKFLOW_STEP_IDS  -> frozenset(STEP_CATALOG)
  - langgraph_orchestrator._create_compiled_workflow_graph -> loops STEP_CATALOG to add nodes
  - admin_console_api._validate_workflow_blueprint_payload -> reads locked/ordering metadata

A step = a connector + an action + config. Because every step has that same shape, one
generic node builder can wire any of them; adding a step becomes a single catalog entry
plus its node method on the orchestrator.

(The frontend keeps its own small registry of hand-crafted card components, since those
must be statically imported. The presentation metadata here intentionally mirrors it so a
future endpoint could serve the catalog and remove that last duplication.)
"""

from __future__ import annotations

from dataclasses import dataclass, field


# ── Step ID constants (canonical home; re-exported by admin_console_models) ────
WORKFLOW_STEP_INTAKE = "intake"
WORKFLOW_STEP_VALIDATION = "validation"
WORKFLOW_STEP_GAP_ANALYSIS = "gap_analysis"
WORKFLOW_STEP_HITL_PAUSE = "hitl_pause"
WORKFLOW_STEP_JIRA_CREATE = "jira_create"
WORKFLOW_STEP_SERVICENOW_WRITEBACK = "servicenow_writeback"
# Deferred step: does not run inside the intake pipeline graph. When present in a
# workflow it activates the Jira-reached-Done trigger that closes the originating
# ServiceNow ticket once its Jira issue lands in a "done" status.
WORKFLOW_STEP_SERVICENOW_CLOSE = "servicenow_close"
# Deferred step: activates the Definition of Done gate inside the close-the-loop
# trigger. When present, the trigger confirms every DoD check passes (PR merged,
# acceptance criteria met) before it closes the originating ServiceNow ticket.
WORKFLOW_STEP_DEFINITION_OF_DONE = "definition_of_done"


# ── Connector kinds — which external system (or none) a step acts against ──────
CONNECTOR_SERVICENOW = "servicenow"
CONNECTOR_JIRA = "jira"
CONNECTOR_INTERNAL = "internal"  # AI / HITL steps that don't call an external system


@dataclass(frozen=True)
class WorkflowStepDescriptor:
    """Declarative description of one workflow step — the connector + action it represents.

    Holds everything the backend layers need to treat steps uniformly: presentation
    metadata, the connector it binds to, its LangGraph node identity, and the structural
    rules (locked position, ordering) that used to live as inline checks in the API layer.
    """

    step_id: str
    display_label: str
    connector_kind: str
    action_kind: str
    # LangGraph identity: the node name in the compiled graph and the orchestrator
    # method (looked up via getattr on the orchestrator instance) that implements it.
    # Deferred steps (runs_in_pipeline_graph=False) have neither — they run via a trigger.
    node_name: str
    node_method: str
    # Pipeline steps run inside the intake LangGraph run; deferred steps (e.g. close on
    # production) do not — their presence activates a trigger that fires later instead.
    runs_in_pipeline_graph: bool = True
    # Locked steps (intake, validation) cannot be removed or reordered; they occupy a
    # fixed position at the head of the pipeline. Optional steps have locked_position=None.
    is_locked: bool = False
    locked_position: int | None = None
    # Ordering constraints enforced *within a path*. requires_before names step IDs that,
    # when also present in the same path, must appear earlier than this step. The current
    # rules: servicenow_writeback requires jira_create before it; hitl_pause requires
    # gap_analysis before it and must be the last step in the not-ready path.
    requires_before: tuple[str, ...] = field(default_factory=tuple)
    must_be_last_in_path: bool = False


# ── THE CATALOG — add a step here and the backend picks it up everywhere ───────
STEP_CATALOG: dict[str, WorkflowStepDescriptor] = {
    WORKFLOW_STEP_INTAKE: WorkflowStepDescriptor(
        step_id=WORKFLOW_STEP_INTAKE,
        display_label="Intake",
        connector_kind=CONNECTOR_SERVICENOW,
        action_kind="poll_and_normalize",
        node_name="intake_node",
        node_method="_run_graph_intake_node",
        is_locked=True,
        locked_position=0,
    ),
    WORKFLOW_STEP_VALIDATION: WorkflowStepDescriptor(
        step_id=WORKFLOW_STEP_VALIDATION,
        display_label="Validation",
        connector_kind=CONNECTOR_INTERNAL,
        action_kind="ai_definition_of_ready",
        node_name="validation_node",
        node_method="_run_graph_validation_node",
        is_locked=True,
        locked_position=1,
    ),
    WORKFLOW_STEP_GAP_ANALYSIS: WorkflowStepDescriptor(
        step_id=WORKFLOW_STEP_GAP_ANALYSIS,
        display_label="Gap Analysis",
        connector_kind=CONNECTOR_INTERNAL,
        action_kind="ai_gap_questions",
        node_name="gap_analysis_node",
        node_method="_run_graph_gap_analysis_node",
    ),
    WORKFLOW_STEP_HITL_PAUSE: WorkflowStepDescriptor(
        step_id=WORKFLOW_STEP_HITL_PAUSE,
        display_label="HITL Pause",
        connector_kind=CONNECTOR_INTERNAL,
        action_kind="human_in_the_loop_wait",
        node_name="hitl_pause_node",
        node_method="_run_graph_hitl_pause_node",
        requires_before=(WORKFLOW_STEP_GAP_ANALYSIS,),
        must_be_last_in_path=True,
    ),
    WORKFLOW_STEP_JIRA_CREATE: WorkflowStepDescriptor(
        step_id=WORKFLOW_STEP_JIRA_CREATE,
        display_label="Jira Create",
        connector_kind=CONNECTOR_JIRA,
        action_kind="create_issue",
        node_name="jira_create_node",
        node_method="_run_graph_jira_create_node",
    ),
    WORKFLOW_STEP_SERVICENOW_WRITEBACK: WorkflowStepDescriptor(
        step_id=WORKFLOW_STEP_SERVICENOW_WRITEBACK,
        display_label="ServiceNow Writeback",
        connector_kind=CONNECTOR_SERVICENOW,
        action_kind="update_record",
        node_name="servicenow_writeback_node",
        node_method="_run_graph_servicenow_writeback_node",
        requires_before=(WORKFLOW_STEP_JIRA_CREATE,),
    ),
    WORKFLOW_STEP_SERVICENOW_CLOSE: WorkflowStepDescriptor(
        step_id=WORKFLOW_STEP_SERVICENOW_CLOSE,
        display_label="Close ServiceNow Ticket",
        connector_kind=CONNECTOR_SERVICENOW,
        action_kind="close_on_production",
        # Deferred: no graph node. Added to a workflow, it activates the Jira-Done
        # trigger that closes the originating ServiceNow ticket once its Jira issue
        # reaches a configured "done" status.
        node_name="",
        node_method="",
        runs_in_pipeline_graph=False,
    ),
    WORKFLOW_STEP_DEFINITION_OF_DONE: WorkflowStepDescriptor(
        step_id=WORKFLOW_STEP_DEFINITION_OF_DONE,
        display_label="Definition of Done",
        connector_kind=CONNECTOR_INTERNAL,
        action_kind="dod_gate",
        # Deferred: no graph node. When present, the close-the-loop trigger verifies
        # the DoD (PR merged + LLM acceptance-criteria check) before closing the
        # originating ServiceNow ticket.
        node_name="",
        node_method="",
        runs_in_pipeline_graph=False,
        requires_before=(WORKFLOW_STEP_SERVICENOW_CLOSE,),
    ),
}


# ── Derived views — every layer reads these instead of keeping its own copy ────
ALLOWED_WORKFLOW_STEP_IDS = frozenset(STEP_CATALOG)

# Locked steps in their required pipeline order, e.g. ["intake", "validation"].
LOCKED_STEP_IDS_IN_ORDER: list[str] = [
    descriptor.step_id
    for descriptor in sorted(
        (d for d in STEP_CATALOG.values() if d.is_locked),
        key=lambda d: d.locked_position if d.locked_position is not None else 0,
    )
]


def is_locked_step(step_id: str) -> bool:
    """Return True when the step is a locked, non-removable pipeline step (intake/validation)."""
    descriptor = STEP_CATALOG.get(step_id)
    return bool(descriptor and descriptor.is_locked)


def step_node_mapping() -> dict[str, str]:
    """Return {step_id: langgraph node name} for steps that run inside the pipeline graph.

    Deferred steps (e.g. close-on-production) run via a trigger, not a graph node, so they
    are excluded — the orchestrator must not try to wire a node for them.
    """
    return {
        step_id: descriptor.node_name
        for step_id, descriptor in STEP_CATALOG.items()
        if descriptor.runs_in_pipeline_graph
    }


def is_deferred_step(step_id: str) -> bool:
    """Return True for steps that run via a trigger rather than inside the pipeline graph."""
    descriptor = STEP_CATALOG.get(step_id)
    return bool(descriptor and not descriptor.runs_in_pipeline_graph)
