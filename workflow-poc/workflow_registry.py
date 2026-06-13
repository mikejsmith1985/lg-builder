"""
The workflow library — the data model for LG-Builder's workflows, plus the built-in catalog that
registers the SDLC flow as "Workflow #1".

Phase 4 of the agents -> supervisor -> workflows direction. A **workflow** is a registered
deterministic flow (eventually a generated LangGraph subgraph `.py` file) plus the metadata the
Supervisor routes on: a ``trigger`` ("run me when X") and a ``description``. Strict, gated flows are
expressed as workflows so the Supervisor *follows* their rails rather than improvising them.

This phase establishes the model + library + a read-only viewer; it does not yet *generate*
executable workflow code (that is the central hard problem of a later phase). The one built-in,
**Workflow #1**, is the live SDLC flow — its executable form is the Supervisor + the SDLC rails, and
its renderable ``graph_spec`` is derived from those same rails so the viewer and the runtime can
never show two different stories.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Optional

from agent_registry import build_builtin_agents

# Import the SDLC rails lazily (inside build_builtin_workflows) rather than at module top: the
# supervisor pulls in the orchestrator, which transitively imports the store, and the store imports
# this module — a top-level import would close that cycle. By the time build_builtin_workflows runs
# (store instantiation), every module is fully loaded, so the lazy import is safe. The annotation
# below is only evaluated by type checkers (PEP 563 / `from __future__ import annotations`).
if TYPE_CHECKING:  # pragma: no cover - typing only
    from supervisor import SupervisorRails

# ── Workflow source ─────────────────────────────────────────────────────────────
# Whether the workflow's executable form is hand-written code we ship (the built-in SDLC flow) or a
# file generated from plain English (a later phase). The viewer is read-only for both.
WORKFLOW_SOURCE_BUILTIN = "builtin"
WORKFLOW_SOURCE_GENERATED = "generated"
SUPPORTED_WORKFLOW_SOURCES = frozenset({WORKFLOW_SOURCE_BUILTIN, WORKFLOW_SOURCE_GENERATED})

# Node kinds the viewer renders differently: an agent step, a decision gate, or a terminal.
NODE_KIND_AGENT = "agent"
NODE_KIND_GATE = "gate"
NODE_KIND_TERMINAL = "terminal"
NODE_KIND_CONNECTOR = "connector"   # external-system action step (Jira create, SNow writeback, etc.)
NODE_KIND_HITL_GATE = "hitl_gate"  # human-in-the-loop pause that requires explicit approval
NODE_KIND_FUNCTION = "function"    # deterministic step, no model reasoning (run tests, deploy, etc.)
NODE_KIND_WATCHER = "watcher"      # passive external-event listener (webhook receiver, poller, etc.)

# Lanes group nodes for layout: the fixed spine, then the two post-validation branches.
LANE_SPINE = "spine"
LANE_READY = "ready"
LANE_NOT_READY = "not_ready"


# ── Render model (read-only graph) ──────────────────────────────────────────────


@dataclass(frozen=True)
class WorkflowNode:
    """One node in a workflow's renderable graph."""

    node_id: str
    label: str
    kind: str
    lane: str = LANE_SPINE
    agent_id: Optional[str] = None  # links to an AgentRecord when kind == agent

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "WorkflowNode":
        return cls(
            node_id=str(payload["node_id"]),
            label=str(payload.get("label", "")),
            kind=str(payload.get("kind", NODE_KIND_AGENT)),
            lane=str(payload.get("lane", LANE_SPINE)),
            agent_id=(str(payload["agent_id"]) if payload.get("agent_id") else None),
        )


@dataclass(frozen=True)
class WorkflowEdge:
    """A directed edge between two workflow nodes, optionally labeled (e.g. 'Ready' / 'Not ready')."""

    source: str
    target: str
    label: str = ""

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "WorkflowEdge":
        return cls(
            source=str(payload["source"]),
            target=str(payload["target"]),
            label=str(payload.get("label", "")),
        )


@dataclass(frozen=True)
class WorkflowGraph:
    """The read-only node/edge graph a viewer renders for a workflow."""

    nodes: list[WorkflowNode] = field(default_factory=list)
    edges: list[WorkflowEdge] = field(default_factory=list)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "WorkflowGraph":
        return cls(
            nodes=[WorkflowNode.from_dict(node) for node in (payload.get("nodes") or [])],
            edges=[WorkflowEdge.from_dict(edge) for edge in (payload.get("edges") or [])],
        )


# ── Workflow ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Workflow:
    """One registered workflow — its routing metadata plus a renderable graph.

    ``trigger`` is the plain-English "run me when X" the Supervisor matches incoming work against.
    ``graph_ref`` points at the executable form: for a built-in this is a code reference (the
    Supervisor + the named rails); for a generated workflow it will be the path to the generated
    LangGraph `.py` file. ``graph_spec`` is the read-only view derived from that executable form.
    """

    playbook_id: str
    name: str
    description: str
    trigger: str
    source: str = WORKFLOW_SOURCE_BUILTIN
    graph_ref: str = ""
    graph_spec: WorkflowGraph = field(default_factory=WorkflowGraph)
    is_builtin: bool = True
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self) -> None:
        # Fail loudly on a malformed record rather than letting the Supervisor try to route to a
        # workflow with no id or no trigger to match on.
        if not self.playbook_id.strip():
            raise ValueError("Workflow.playbook_id must be a non-empty identifier.")
        if not self.trigger.strip():
            raise ValueError("Workflow.trigger ('run me when…') is required — the supervisor routes on it.")
        if self.source not in SUPPORTED_WORKFLOW_SOURCES:
            raise ValueError(
                f"Workflow.source must be one of {sorted(SUPPORTED_WORKFLOW_SOURCES)}, got {self.source!r}."
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the whole workflow (including the nested graph spec) to a JSON-ready dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "Workflow":
        return cls(
            playbook_id=str(payload["playbook_id"]),
            name=str(payload.get("name", "")),
            description=str(payload.get("description", "")),
            trigger=str(payload.get("trigger", "")),
            source=str(payload.get("source", WORKFLOW_SOURCE_BUILTIN)),
            graph_ref=str(payload.get("graph_ref", "")),
            graph_spec=WorkflowGraph.from_dict(payload.get("graph_spec") or {}),
            is_builtin=bool(payload.get("is_builtin", True)),
            created_at=str(payload.get("created_at") or datetime.now(timezone.utc).isoformat()),
        )


# ── Built-in catalog: Workflow #1 (the SDLC flow) ───────────────────────────────

PLAYBOOK_ID_SDLC = "playbook_1_sdlc"

# Terminal node ids (kept as constants so edges and nodes can't disagree on a name).
_NODE_INTAKE = "intake"
_NODE_VALIDATION = "validation"
_NODE_DOR_GATE = "dor_gate"
_NODE_JIRA = "jira"
_NODE_READY_DONE = "ready_done"
_NODE_GAP = "gap"
_NODE_HITL_PAUSE = "hitl_pause"
_NODE_BLOCKED = "blocked"


def _sdlc_graph_spec(rails: "SupervisorRails", agent_names: dict[str, str]) -> WorkflowGraph:
    """Derive Workflow #1's renderable graph from the SDLC rails + the agent registry's names.

    Built from the rails (not hand-listed) so the viewer mirrors exactly what the Supervisor runs:
    the spine (intake -> validation), the Definition-of-Ready gate, and the two branches (ready ->
    Jira; not-ready -> gap -> HITL pause, with the budget-exhausted terminal).
    """

    def agent_node(node_id: str, agent_id: str, lane: str) -> WorkflowNode:
        return WorkflowNode(
            node_id=node_id,
            label=agent_names.get(agent_id, agent_id),
            kind=NODE_KIND_AGENT,
            lane=lane,
            agent_id=agent_id,
        )

    nodes = [
        agent_node(_NODE_INTAKE, rails.intake_agent_id, LANE_SPINE),
        agent_node(_NODE_VALIDATION, rails.validator_agent_id, LANE_SPINE),
        WorkflowNode(_NODE_DOR_GATE, "Definition of Ready?", NODE_KIND_GATE, LANE_SPINE),
        agent_node(_NODE_JIRA, rails.jira_agent_id, LANE_READY),
        WorkflowNode(_NODE_READY_DONE, "Delivered — flow complete", NODE_KIND_TERMINAL, LANE_READY),
        agent_node(_NODE_GAP, rails.gap_agent_id, LANE_NOT_READY),
        WorkflowNode(_NODE_HITL_PAUSE, "Pause for Product Owner (HITL)", NODE_KIND_TERMINAL, LANE_NOT_READY),
        WorkflowNode(_NODE_BLOCKED, "Blocked — senior review", NODE_KIND_TERMINAL, LANE_NOT_READY),
    ]
    edges = [
        WorkflowEdge(_NODE_INTAKE, _NODE_VALIDATION),
        WorkflowEdge(_NODE_VALIDATION, _NODE_DOR_GATE),
        WorkflowEdge(_NODE_DOR_GATE, _NODE_JIRA, "Ready"),
        WorkflowEdge(_NODE_JIRA, _NODE_READY_DONE),
        WorkflowEdge(_NODE_DOR_GATE, _NODE_GAP, "Not ready"),
        WorkflowEdge(_NODE_GAP, _NODE_HITL_PAUSE, "Questions posted"),
        WorkflowEdge(_NODE_DOR_GATE, _NODE_BLOCKED, f"After {rails.max_clarification_rounds} rounds"),
    ]
    return WorkflowGraph(nodes=nodes, edges=edges)


def build_builtin_workflows() -> list[Workflow]:
    """Return the built-in workflows. Today that is just Workflow #1 — the live SDLC flow."""
    # Lazy import to avoid the store <-> supervisor <-> orchestrator import cycle (see the note at
    # the top of this module). Safe here because this runs at store-instantiation time.
    from supervisor import SDLC_RAILS

    agent_names = {record.agent_id: record.name for record in build_builtin_agents()}
    return [
        Workflow(
            playbook_id=PLAYBOOK_ID_SDLC,
            name="Workflow #1 — SDLC Intake to Delivery",
            description=(
                "The standard software-delivery flow: normalize a ServiceNow ticket, validate it "
                "against the Definition of Ready, clarify with the Product Owner when it isn't ready, "
                "and create the Jira story once it is. This is the live flow the Supervisor runs."
            ),
            trigger=(
                "Run me when a new ServiceNow ticket needs the standard intake-to-delivery flow "
                "(Definition of Ready, Product Owner clarification, then Jira creation)."
            ),
            source=WORKFLOW_SOURCE_BUILTIN,
            # Executable form is the Supervisor following the named SDLC rails — not a generated file.
            graph_ref="supervisor:SDLC_RAILS",
            graph_spec=_sdlc_graph_spec(SDLC_RAILS, agent_names),
        )
    ]
