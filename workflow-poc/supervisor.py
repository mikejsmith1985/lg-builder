"""
The Supervisor — the agent we build and control that routes work between the registry's agents.

Phase 3 of the agents -> supervisor -> workflows direction. LangGraph gives us the primitives
(a state graph, routing, persistence); the routing *policy* is ours. For the gated SDLC flow
("Workflow #1") the rails are deterministic structure, not an LLM prompt the model might ignore:
the Supervisor reads the workflow state and follows the declared order, and it cannot skip the
Definition-of-Ready gate before Jira or the gap/HITL gate on the not-ready path.

Two pieces live here:

- ``Supervisor`` — a pure, deterministic decision function: given the current state + the agent
  registry, return the next worker to run (or terminal / pause). Its post-validation branch is a
  1:1 reproduction of the orchestrator's ``_determine_post_validation_route``, which the test suite
  pins with a parity check — that is the "zero behavior change" guarantee.
- ``build_supervisor_graph`` — the canonical LangGraph supervisor pattern (supervisor node ->
  worker node -> back to supervisor, until terminal) wired from the Supervisor, with the actual
  worker execution injected so the same agent services can run.

Watchers (the always-on ServiceNow / GitHub / Discord agents) sit *outside* this loop: they inject
an event that seeds the initial state, and the Supervisor takes over from there.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional, TypedDict

from langgraph.graph import END, StateGraph

# Reuse the orchestrator's clarification budget and explicit-approval check so the Supervisor can
# never drift from the running flow's constants (single source of truth, same discipline the agent
# registry uses for its prompts).
from langgraph_orchestrator import MAX_CLARIFICATION_ROUNDS, _is_explicit_po_approval
from agent_registry import (
    AGENT_ID_GAP,
    AGENT_ID_INTAKE,
    AGENT_ID_JIRA,
    AGENT_ID_VALIDATOR,
    AgentRecord,
)

# ── Route labels ────────────────────────────────────────────────────────────────
# The post-validation routes match the orchestrator's literals exactly. The parity test asserts
# the Supervisor returns the same label as orchestrator._determine_post_validation_route, so these
# must stay byte-identical to that method's return values.
ROUTE_READY = "ready_path"
ROUTE_NOT_READY = "not_ready_path"
ROUTE_BLOCKED = "blocked_path"
ROUTE_ERROR = "error_path"

# Spine stages before the branch — these are the Supervisor's own stage labels (the orchestrator
# reaches these nodes structurally rather than via a route string).
STAGE_INTAKE = "intake"
STAGE_VALIDATION = "validation"


# ── Declarative rails ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class SupervisorRails:
    """The SDLC flow expressed as data — the gated order the Supervisor must follow.

    These are *rails*, not suggestions: the order (intake -> validation -> branch) and the gate
    (validation must pass before Jira) are encoded here as structure, not left to model judgement.
    The richer first-class Workflow model arrives in a later phase; for now this is Workflow #1.
    """

    intake_agent_id: str = AGENT_ID_INTAKE
    validator_agent_id: str = AGENT_ID_VALIDATOR
    gap_agent_id: str = AGENT_ID_GAP
    jira_agent_id: str = AGENT_ID_JIRA
    is_not_ready_path_enabled: bool = True
    max_clarification_rounds: int = MAX_CLARIFICATION_ROUNDS

    def referenced_agent_ids(self) -> list[str]:
        """The agent ids this rails routes to — used to validate they exist in the registry."""
        return [self.intake_agent_id, self.validator_agent_id, self.gap_agent_id, self.jira_agent_id]


# The default rails for the live SDLC flow.
SDLC_RAILS = SupervisorRails()


# ── Supervisor state + decision ─────────────────────────────────────────────────


@dataclass
class SupervisorState:
    """What the Supervisor inspects to decide the next worker.

    ``ticket_state`` carries the durable workflow facts (normalized data, validation result, Jira
    id, clarification round). The three booleans are transient run-control flags that mirror the
    orchestrator's structural guarantees: intake is skipped on a HITL resume, and validation / gap
    each run once per run before the Supervisor branches. A fresh run (new ticket OR a resume after
    a Product Owner answer) starts with all three False, so validation always re-runs on resume —
    exactly as the orchestrator re-enters its validation node on resume.
    """

    ticket_state: Any  # a schemas.TicketState (kept loose to avoid a hard import cycle)
    should_skip_intake: bool = False
    validated_this_run: bool = False
    gap_done_this_run: bool = False


@dataclass(frozen=True)
class SupervisorDecision:
    """The Supervisor's verdict for one step: the next agent to run, or terminal / pause."""

    next_agent: Optional[AgentRecord]
    route: str
    is_terminal: bool
    is_pause: bool = False
    reason: str = ""

    @property
    def next_agent_id(self) -> Optional[str]:
        return self.next_agent.agent_id if self.next_agent is not None else None


class Supervisor:
    """Routes work between the registry's worker agents, following the SDLC rails deterministically."""

    def __init__(self, agent_registry: list[AgentRecord], rails: SupervisorRails = SDLC_RAILS):
        # Index the registry by id and fail loud if the rails reference an agent that was never
        # registered — a routing target that doesn't exist is a configuration bug, not a runtime
        # surprise to discover mid-flow.
        self._registry_by_id: dict[str, AgentRecord] = {record.agent_id: record for record in agent_registry}
        self.rails = rails
        missing = [agent_id for agent_id in rails.referenced_agent_ids() if agent_id not in self._registry_by_id]
        if missing:
            raise ValueError(
                f"SDLC rails reference agents missing from the registry: {missing}. "
                "Seed the built-in agents before constructing the Supervisor."
            )

    def _agent(self, agent_id: str) -> AgentRecord:
        return self._registry_by_id[agent_id]

    def decide_next(self, supervisor_state: SupervisorState) -> SupervisorDecision:
        """Return the next worker to run for the current state, or a terminal / pause decision.

        Deterministic and side-effect-free. The post-validation branch reproduces, condition for
        condition, the orchestrator's ``_determine_post_validation_route``.
        """
        ticket_state = supervisor_state.ticket_state
        rails = self.rails

        # ── Spine: intake (skipped on a resume, or once normalization already exists) ──
        if not supervisor_state.should_skip_intake and ticket_state.normalized_data is None:
            return SupervisorDecision(
                next_agent=self._agent(rails.intake_agent_id),
                route=STAGE_INTAKE,
                is_terminal=False,
                reason="No normalized data yet — normalize the incoming ticket.",
            )

        # ── Spine: validation always runs once per run before any branch ──
        if not supervisor_state.validated_this_run:
            return SupervisorDecision(
                next_agent=self._agent(rails.validator_agent_id),
                route=STAGE_VALIDATION,
                is_terminal=False,
                reason="Validate the ticket against the Definition of Ready before routing.",
            )

        # ── Branch — a 1:1 reproduction of orchestrator._determine_post_validation_route ──
        if ticket_state.is_ready:
            # Ready path: create the Jira issue if it isn't created yet, otherwise the flow is done
            # (the ServiceNow writeback rides with the Jira worker's connector actions).
            if ticket_state.jira_issue_id is None:
                return SupervisorDecision(
                    next_agent=self._agent(rails.jira_agent_id),
                    route=ROUTE_READY,
                    is_terminal=False,
                    reason="Ready — author and create the Jira story.",
                )
            return SupervisorDecision(
                next_agent=None,
                route=ROUTE_READY,
                is_terminal=True,
                reason="Ready and Jira created — SDLC flow complete.",
            )

        # Bound the clarification loop: once the Product Owner has been questioned the maximum number
        # of times and the ticket still isn't ready, park it for senior review.
        if ticket_state.clarification_round >= rails.max_clarification_rounds:
            return SupervisorDecision(
                next_agent=None,
                route=ROUTE_BLOCKED,
                is_terminal=True,
                reason="Clarification budget exhausted — parked for senior review.",
            )

        if not rails.is_not_ready_path_enabled:
            return SupervisorDecision(
                next_agent=None,
                route=ROUTE_ERROR,
                is_terminal=True,
                reason="Not ready and the not-ready path is disabled — nothing applies.",
            )

        # ── Not-ready path: gap analysis, then pause for human input (HITL) ──
        if not supervisor_state.gap_done_this_run:
            return SupervisorDecision(
                next_agent=self._agent(rails.gap_agent_id),
                route=ROUTE_NOT_READY,
                is_terminal=False,
                reason="Not ready — generate clarification questions for the Product Owner.",
            )
        return SupervisorDecision(
            next_agent=None,
            route=ROUTE_NOT_READY,
            is_terminal=True,
            is_pause=True,
            reason="Questions posted — pause for the Product Owner's answers (HITL).",
        )


# ── Watcher entry seam ──────────────────────────────────────────────────────────


def seed_state_from_watcher_event(ticket_state: Any, *, is_resume: bool = False) -> SupervisorState:
    """Build the initial SupervisorState from an event a watcher injected.

    Watchers (ServiceNow poller, GitHub PR watcher, Discord listener) live outside the routing loop;
    they detect something and hand a seeded ticket state to the Supervisor. A resume (a Product Owner
    answered) skips intake but re-runs validation, mirroring the orchestrator's resume entry.
    """
    return SupervisorState(ticket_state=ticket_state, should_skip_intake=is_resume)


# ── LangGraph supervisor-pattern graph ──────────────────────────────────────────

# A worker callable does the actual work for one agent: it receives the SupervisorState (so it can
# read and mutate ticket_state) and runs the underlying agent service / connector. The graph injects
# these, so the same intake/validator/gap/jira services the orchestrator uses can be plugged in.
WorkerCallable = Callable[[SupervisorState], Awaitable[None]]

# Sentinel the supervisor router returns to mean "no agent applies — end the run".
_ROUTE_TO_END = "__end__"


class SupervisorGraphState(TypedDict, total=False):
    """State threaded through the LangGraph supervisor graph."""

    ticket_state: Any
    should_skip_intake: bool
    validated_this_run: bool
    gap_done_this_run: bool
    visited: list[str]
    route: str
    is_paused: bool
    next_agent_id: Optional[str]


def _to_supervisor_state(graph_state: SupervisorGraphState) -> SupervisorState:
    """Project the graph state into the SupervisorState the decision function reads."""
    return SupervisorState(
        ticket_state=graph_state["ticket_state"],
        should_skip_intake=graph_state.get("should_skip_intake", False),
        validated_this_run=graph_state.get("validated_this_run", False),
        gap_done_this_run=graph_state.get("gap_done_this_run", False),
    )


def build_supervisor_graph(supervisor: Supervisor, worker_callables: dict[str, WorkerCallable]):
    """Compile the LangGraph supervisor-pattern graph from a Supervisor + injected worker callables.

    The graph is the canonical pattern: a supervisor node decides the next worker, a conditional edge
    routes to that worker node (or END), and every worker node loops back to the supervisor. The
    Supervisor's deterministic rails guarantee the loop always terminates.
    """

    async def supervisor_node(graph_state: SupervisorGraphState) -> dict[str, Any]:
        decision = supervisor.decide_next(_to_supervisor_state(graph_state))
        return {
            "route": decision.route,
            "is_paused": decision.is_pause,
            "next_agent_id": None if decision.is_terminal else decision.next_agent_id,
        }

    def route_from_supervisor(graph_state: SupervisorGraphState) -> str:
        """Conditional-edge function: send the run to the chosen worker, or to END when terminal."""
        next_agent_id = graph_state.get("next_agent_id")
        return next_agent_id if next_agent_id is not None else _ROUTE_TO_END

    def _make_worker_node(agent_id: str, run_worker: WorkerCallable):
        async def worker_node(graph_state: SupervisorGraphState) -> dict[str, Any]:
            supervisor_state = _to_supervisor_state(graph_state)
            # Run the underlying agent — it mutates ticket_state in place.
            await run_worker(supervisor_state)
            updates: dict[str, Any] = {
                "ticket_state": supervisor_state.ticket_state,
                "visited": list(graph_state.get("visited", [])) + [agent_id],
            }
            # Advance the per-run spine flags so the supervisor moves to the next stage rather than
            # re-running the same worker forever.
            if agent_id == supervisor.rails.validator_agent_id:
                updates["validated_this_run"] = True
            elif agent_id == supervisor.rails.gap_agent_id:
                updates["gap_done_this_run"] = True
            return updates

        return worker_node

    graph = StateGraph(SupervisorGraphState)
    graph.add_node("supervisor", supervisor_node)
    for agent_id, run_worker in worker_callables.items():
        graph.add_node(agent_id, _make_worker_node(agent_id, run_worker))

    graph.set_entry_point("supervisor")
    conditional_targets = {agent_id: agent_id for agent_id in worker_callables}
    conditional_targets[_ROUTE_TO_END] = END
    graph.add_conditional_edges("supervisor", route_from_supervisor, conditional_targets)
    for agent_id in worker_callables:
        graph.add_edge(agent_id, "supervisor")

    return graph.compile()
