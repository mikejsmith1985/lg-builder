"""
Tests for the Supervisor (Phase 3 of the agents -> supervisor -> playbooks direction).

The headline guarantee is **zero behavior change**: the Supervisor's branch decision is pinned, in
``test_supervisor_branch_matches_orchestrator_router``, against the *real*
``LangGraphWorkflowOrchestrator._determine_post_validation_route`` for every routing condition. The
remaining tests pin the full worker sequence (the routing engine) and prove the LangGraph
supervisor-pattern graph runs the SDLC flow end to end (ready path, not-ready -> HITL pause, and a
Product-Owner-approval resume).
"""

from __future__ import annotations

import dataclasses

import pytest

from admin_console_models import WorkflowBlueprintConfig
from agent_registry import (
    AGENT_ID_GAP,
    AGENT_ID_INTAKE,
    AGENT_ID_JIRA,
    AGENT_ID_VALIDATOR,
    build_builtin_agents,
)
from langgraph_orchestrator import LangGraphWorkflowOrchestrator, _is_explicit_po_approval
from schemas import NormalizedTicketData, TicketState
from supervisor import (
    ROUTE_BLOCKED,
    ROUTE_ERROR,
    ROUTE_NOT_READY,
    ROUTE_READY,
    SDLC_RAILS,
    Supervisor,
    SupervisorRails,
    SupervisorState,
    build_supervisor_graph,
    seed_state_from_watcher_event,
)


# ── Helpers ─────────────────────────────────────────────────────────────────────


class _DummyCheckpointer:
    """A no-op checkpointer so the real orchestrator can be constructed for parity checks."""

    def save_state(self, run_id, state_payload):  # noqa: D401 - protocol stub
        return None

    def load_state(self, run_id):
        return None


def _orchestrator(*, is_not_ready_path_enabled: bool = True) -> LangGraphWorkflowOrchestrator:
    """A real orchestrator (dummy services) — used only to call its routing logic for parity."""
    blueprint = WorkflowBlueprintConfig.default()
    if not is_not_ready_path_enabled:
        blueprint = dataclasses.replace(blueprint, is_not_ready_path_enabled=False)
    return LangGraphWorkflowOrchestrator(
        intake_service=object(),
        validator_service=object(),
        gap_service=object(),
        jira_service=object(),
        state_checkpointer=_DummyCheckpointer(),
        workflow_blueprint=blueprint,
    )


def _supervisor(*, is_not_ready_path_enabled: bool = True) -> Supervisor:
    return Supervisor(build_builtin_agents(), SupervisorRails(is_not_ready_path_enabled=is_not_ready_path_enabled))


def _ticket(**overrides) -> TicketState:
    ticket_state = TicketState(
        ticket_id="INC1",
        raw_title="t",
        raw_description="d",
        created_timestamp="2026-06-04T00:00:00+00:00",
        updated_timestamp="2026-06-04T00:00:00+00:00",
    )
    for field_name, value in overrides.items():
        setattr(ticket_state, field_name, value)
    return ticket_state


def _normalized() -> NormalizedTicketData:
    return NormalizedTicketData(title="t", description="d")


# ── Zero behavior change: parity with the orchestrator's router ──────────────────


@pytest.mark.parametrize(
    "is_ready,clarification_round,not_ready_enabled,expected_route",
    [
        (True, 0, True, ROUTE_READY),
        (True, 3, True, ROUTE_READY),  # ready wins even once the budget is spent
        (False, 0, True, ROUTE_NOT_READY),
        (False, 2, True, ROUTE_NOT_READY),
        (False, 3, True, ROUTE_BLOCKED),  # budget exhausted -> blocked
        (False, 5, True, ROUTE_BLOCKED),
        (False, 0, False, ROUTE_ERROR),  # not-ready path disabled -> error
    ],
)
def test_supervisor_branch_matches_orchestrator_router(
    is_ready, clarification_round, not_ready_enabled, expected_route
):
    """The Supervisor's post-validation route equals the real orchestrator's route, condition for
    condition. This is the zero-behavior-change guarantee for the gated SDLC flow."""
    ticket_state = _ticket(
        is_ready=is_ready,
        clarification_round=clarification_round,
        normalized_data=_normalized(),
    )

    # Ground truth straight from the orchestrator we are reproducing.
    orchestrator_route = _orchestrator(
        is_not_ready_path_enabled=not_ready_enabled
    )._determine_post_validation_route({"ticket_state": ticket_state})
    assert orchestrator_route == expected_route  # sanity: the case table matches the orchestrator

    decision = _supervisor(is_not_ready_path_enabled=not_ready_enabled).decide_next(
        SupervisorState(ticket_state, should_skip_intake=True, validated_this_run=True)
    )
    assert decision.route == orchestrator_route


# ── Routing engine: the full worker sequence ─────────────────────────────────────


def test_decide_next_walks_the_ready_path_in_order():
    """GIVEN a ready ticket THEN the Supervisor routes intake -> validation -> jira -> terminal."""
    supervisor = _supervisor()
    ticket_state = _ticket()

    # 1) Fresh ticket -> intake.
    decision = supervisor.decide_next(SupervisorState(ticket_state))
    assert decision.next_agent_id == AGENT_ID_INTAKE and not decision.is_terminal

    # 2) Intake done (normalized) -> validation.
    ticket_state.normalized_data = _normalized()
    decision = supervisor.decide_next(SupervisorState(ticket_state))
    assert decision.next_agent_id == AGENT_ID_VALIDATOR

    # 3) Validated and ready -> jira.
    ticket_state.is_ready = True
    decision = supervisor.decide_next(SupervisorState(ticket_state, validated_this_run=True))
    assert decision.next_agent_id == AGENT_ID_JIRA and decision.route == ROUTE_READY

    # 4) Jira created -> terminal (ready, flow complete).
    ticket_state.jira_issue_id = "SDLC-1"
    decision = supervisor.decide_next(SupervisorState(ticket_state, validated_this_run=True))
    assert decision.is_terminal and decision.next_agent is None and decision.route == ROUTE_READY


def test_decide_next_not_ready_routes_gap_then_pauses():
    """GIVEN a not-ready ticket THEN it routes to gap, then pauses for the Product Owner."""
    supervisor = _supervisor()
    ticket_state = _ticket(normalized_data=_normalized(), is_ready=False)

    decision = supervisor.decide_next(SupervisorState(ticket_state, validated_this_run=True))
    assert decision.next_agent_id == AGENT_ID_GAP and decision.route == ROUTE_NOT_READY

    paused = supervisor.decide_next(
        SupervisorState(ticket_state, validated_this_run=True, gap_done_this_run=True)
    )
    assert paused.is_terminal and paused.is_pause and paused.route == ROUTE_NOT_READY


def test_decide_next_blocks_when_clarification_budget_is_spent():
    """GIVEN a not-ready ticket at the clarification limit THEN it terminates as blocked."""
    supervisor = _supervisor()
    ticket_state = _ticket(normalized_data=_normalized(), is_ready=False, clarification_round=3)
    decision = supervisor.decide_next(SupervisorState(ticket_state, validated_this_run=True))
    assert decision.is_terminal and decision.route == ROUTE_BLOCKED


def test_resume_skips_intake_but_revalidates():
    """GIVEN a resume (skip intake) THEN the Supervisor re-runs validation before branching."""
    supervisor = _supervisor()
    ticket_state = _ticket(normalized_data=_normalized(), is_ready=False)
    decision = supervisor.decide_next(SupervisorState(ticket_state, should_skip_intake=True))
    assert decision.next_agent_id == AGENT_ID_VALIDATOR


def test_supervisor_rejects_rails_referencing_unregistered_agents():
    """GIVEN rails that point at agents missing from the registry THEN construction fails loudly."""
    with pytest.raises(ValueError):
        Supervisor([], SDLC_RAILS)  # empty registry -> every rails agent is missing


def test_watcher_event_seeds_fresh_vs_resume_state():
    """GIVEN a watcher event THEN it seeds a fresh run by default and a skip-intake run on resume."""
    ticket_state = _ticket()
    assert seed_state_from_watcher_event(ticket_state).should_skip_intake is False
    assert seed_state_from_watcher_event(ticket_state, is_resume=True).should_skip_intake is True


# ── LangGraph supervisor-pattern graph: end-to-end with injected workers ──────────


def _fake_workers(*, validator_marks_ready: bool):
    """Fake worker callables that mutate ticket_state exactly like the real agents would.

    The validator also honors an explicit Product Owner approval (reusing the orchestrator's own
    check), so the resume path can be exercised without an LLM.
    """

    async def run_intake(state):
        state.ticket_state.normalized_data = _normalized()

    async def run_validator(state):
        ticket_state = state.ticket_state
        if ticket_state.po_responses and _is_explicit_po_approval(ticket_state.po_responses):
            ticket_state.is_ready = True
        else:
            ticket_state.is_ready = validator_marks_ready

    async def run_gap(state):
        state.ticket_state.po_questions = ["What is the target launch date?"]

    async def run_jira(state):
        state.ticket_state.jira_issue_id = "SDLC-42"

    return {
        AGENT_ID_INTAKE: run_intake,
        AGENT_ID_VALIDATOR: run_validator,
        AGENT_ID_GAP: run_gap,
        AGENT_ID_JIRA: run_jira,
    }


@pytest.mark.asyncio
async def test_supervisor_graph_runs_ready_path_end_to_end():
    """GIVEN a ticket the validator marks ready THEN the graph visits intake, validation, jira and
    completes on the ready path."""
    graph = build_supervisor_graph(_supervisor(), _fake_workers(validator_marks_ready=True))
    final_state = await graph.ainvoke({"ticket_state": _ticket(), "visited": []})

    assert final_state["visited"] == [AGENT_ID_INTAKE, AGENT_ID_VALIDATOR, AGENT_ID_JIRA]
    assert final_state["route"] == ROUTE_READY
    assert final_state["is_paused"] is False
    assert final_state["ticket_state"].jira_issue_id == "SDLC-42"


@pytest.mark.asyncio
async def test_supervisor_graph_runs_not_ready_path_to_hitl_pause():
    """GIVEN a ticket the validator marks not ready THEN the graph visits intake, validation, gap
    and pauses for the Product Owner."""
    graph = build_supervisor_graph(_supervisor(), _fake_workers(validator_marks_ready=False))
    final_state = await graph.ainvoke({"ticket_state": _ticket(), "visited": []})

    assert final_state["visited"] == [AGENT_ID_INTAKE, AGENT_ID_VALIDATOR, AGENT_ID_GAP]
    assert final_state["route"] == ROUTE_NOT_READY
    assert final_state["is_paused"] is True
    assert final_state["ticket_state"].jira_issue_id is None


@pytest.mark.asyncio
async def test_supervisor_graph_resume_with_po_approval_completes_to_jira():
    """GIVEN a resume carrying an explicit PO approval THEN the graph skips intake, re-validates to
    ready, and creates the Jira issue."""
    graph = build_supervisor_graph(_supervisor(), _fake_workers(validator_marks_ready=False))
    ticket_state = _ticket(normalized_data=_normalized(), po_responses="approve, looks good", is_ready=False)

    final_state = await graph.ainvoke(
        {"ticket_state": ticket_state, "should_skip_intake": True, "visited": []}
    )

    assert final_state["visited"] == [AGENT_ID_VALIDATOR, AGENT_ID_JIRA]
    assert final_state["route"] == ROUTE_READY
    assert final_state["ticket_state"].jira_issue_id == "SDLC-42"
