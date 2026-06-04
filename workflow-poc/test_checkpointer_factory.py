"""
Tests for the LangGraph checkpointer factory — TDD RED phase (Phase 1: deps & seam).

These tests define the persistence seam introduced by the LangGraph-native state
management refactor: a single factory that produces a swappable, durable
``BaseCheckpointSaver`` wired with a serializer that can round-trip the product's
Pydantic workflow-state models. No product behaviour changes in Phase 1 — the
factory exists and is proven in isolation; wiring it into the graphs is Phase 2.

All tests MUST FAIL on first run because checkpointer_factory.py does not exist
yet (RED state). Once the module is created and these pass, the phase is GREEN.
"""

from __future__ import annotations

import warnings
from typing import TypedDict

import pytest

from checkpointer_factory import (
    CHECKPOINTER_BACKEND_POSTGRES,
    CHECKPOINTER_BACKEND_SQLITE,
    WORKFLOW_STATE_PYDANTIC_TYPES,
    build_checkpointer,
    build_workflow_serde,
)
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from schemas import (
    NormalizedTicketData,
    TicketState,
    WorkflowStatus,
)


# ── Test fixtures: a fully-populated workflow state ───────────────────────────


def _build_populated_ticket_state() -> TicketState:
    """A TicketState exercising nested models, enums, lists and dicts at once.

    This is the worst case for serialization — if this round-trips, the simpler
    intermediate states the graph produces will too.
    """
    return TicketState(
        ticket_id="INC0010088",
        raw_title="Add SSO to the customer portal",
        raw_description="Business value: reduce password-reset support load.",
        created_timestamp="2026-01-01T00:00:00+00:00",
        updated_timestamp="2026-01-01T00:05:00+00:00",
        normalized_data=NormalizedTicketData.model_validate(
            {
                "title": "Add SSO to the customer portal",
                "description": "Business value: reduce support load.",
                "priority": "2",
                "category": "feature",
                "additional_metadata": {
                    "source": "ServiceNow",
                    "source_ticket_id": "sys_abc123",
                },
            }
        ),
        missing_requirements=["acceptance criteria", "success metric"],
        po_questions=["What identity provider?", "What is the success metric?"],
        po_responses="Okta; reduce resets by 40%.",
        clarification_round=2,
        created_refs={"jira": {"key": "PROJ-1", "url": "https://jira/PROJ-1"}},
        workflow_status=WorkflowStatus.WAITING_PO_INPUT,
        audit_log=[{"timestamp": "t", "event": "INTAKE_COMPLETE", "details": "ok"}],
    )


# ── build_workflow_serde() ────────────────────────────────────────────────────


def test_build_workflow_serde_returns_jsonplus_serializer():
    """The factory's serde is LangGraph's JsonPlusSerializer (drop-in for any saver)."""
    serde = build_workflow_serde()
    assert isinstance(serde, JsonPlusSerializer)


def test_ticket_state_round_trips_through_serde_as_real_model():
    """A populated TicketState survives serialize -> deserialize unchanged.

    The deserialized value must be a real TicketState (not a dict), with nested
    models rehydrated and deep-equal to the original dump — proving we can drop
    the hand-rolled model_dump()/model_validate() persistence.
    """
    serde = build_workflow_serde()
    original = _build_populated_ticket_state()

    # Wrap exactly as the graph state does: a mapping that contains the model.
    blob = serde.dumps_typed({"ticket_state": original})
    restored = serde.loads_typed(blob)["ticket_state"]

    assert isinstance(restored, TicketState)
    assert isinstance(restored.normalized_data, NormalizedTicketData)
    assert restored.model_dump() == original.model_dump()


def test_serde_does_not_warn_on_unregistered_types():
    """No 'unregistered type … blocked in a future version' warning is emitted.

    langgraph-checkpoint 4.x warns (and will eventually BLOCK) deserialization of
    Pydantic types that are not on the serde allowlist. The factory must register
    our schema types so a future checkpoint bump cannot silently break resume.
    """
    serde = build_workflow_serde()
    original = _build_populated_ticket_state()
    blob = serde.dumps_typed({"ticket_state": original})

    with warnings.catch_warnings(record=True) as captured_warnings:
        warnings.simplefilter("always")
        serde.loads_typed(blob)

    unregistered_warnings = [
        str(warning.message)
        for warning in captured_warnings
        if "unregistered" in str(warning.message).lower()
    ]
    assert unregistered_warnings == []


def test_allowlist_covers_all_state_reachable_schema_types():
    """Every Pydantic model/enum reachable inside persisted graph state is registered.

    This guards the security/forward-compat boundary: the intake (TicketState +
    nested), build (BuildState) and production (ProductionState) graphs each persist
    these, and an unlisted type would warn today and fail to deserialize later.
    """
    required_state_types = {
        ("schemas", "WorkflowStatus"),
        ("schemas", "TicketState"),
        ("schemas", "NormalizedTicketData"),
        ("schemas", "ValidationResult"),
        ("schemas", "DefinitionOfReadyCriteria"),
        ("schemas", "GapAnalysisResult"),
        ("schemas", "GapQuestion"),
        ("schemas", "JiraContent"),
        ("schemas", "BuildState"),
        ("schemas", "ImplementationPlan"),
        ("schemas", "ProductionState"),
    }
    assert required_state_types.issubset(set(WORKFLOW_STATE_PYDANTIC_TYPES))


# ── build_checkpointer() — the swappable saver seam ───────────────────────────


@pytest.mark.asyncio
async def test_build_checkpointer_yields_a_base_checkpoint_saver(tmp_path):
    """The sqlite backend yields a real BaseCheckpointSaver wired with our serde."""
    database_path = str(tmp_path / "checkpoints.sqlite3")
    async with build_checkpointer(
        backend=CHECKPOINTER_BACKEND_SQLITE, database_path=database_path
    ) as saver:
        assert isinstance(saver, BaseCheckpointSaver)
        # The saver must carry OUR serde (allowlist), not the library default.
        assert isinstance(saver.serde, JsonPlusSerializer)


@pytest.mark.asyncio
async def test_checkpointer_persists_and_restores_ticket_state_via_thread_id(tmp_path):
    """End-to-end: a compiled graph persists TicketState under a thread_id and
    restores it as a real model.

    This is the de-risking smoke test for Phase 2 — it proves compile(checkpointer)
    + thread_id scoping + our serde together durably round-trip the product state,
    without yet touching the production graph.
    """
    from langgraph.graph import END, START, StateGraph

    class _MiniState(TypedDict):
        ticket_state: TicketState
        step_count: int

    def _advance(state: _MiniState) -> _MiniState:
        return {"step_count": state["step_count"] + 1}

    graph = StateGraph(_MiniState)
    graph.add_node("advance", _advance)
    graph.add_edge(START, "advance")
    graph.add_edge("advance", END)

    database_path = str(tmp_path / "checkpoints.sqlite3")
    original = _build_populated_ticket_state()
    thread_config = {"configurable": {"thread_id": "run_phase1_smoke"}}

    async with build_checkpointer(
        backend=CHECKPOINTER_BACKEND_SQLITE, database_path=database_path
    ) as saver:
        compiled_graph = graph.compile(checkpointer=saver)
        await compiled_graph.ainvoke(
            {"ticket_state": original, "step_count": 0}, thread_config
        )
        snapshot = await compiled_graph.aget_state(thread_config)

    restored = snapshot.values["ticket_state"]
    assert isinstance(restored, TicketState)
    assert restored.ticket_id == original.ticket_id
    assert restored.workflow_status == WorkflowStatus.WAITING_PO_INPUT
    assert snapshot.values["step_count"] == 1


@pytest.mark.asyncio
async def test_unknown_backend_raises_value_error(tmp_path):
    """An unrecognised backend selector fails loudly rather than silently no-op."""
    with pytest.raises(ValueError):
        async with build_checkpointer(backend="cassandra"):
            pass


@pytest.mark.asyncio
async def test_postgres_backend_without_driver_raises_helpful_error():
    """Selecting postgres without the optional driver installed gives a clear,
    actionable error — preserving the one-line production swap without forcing the
    heavy dependency into Phase 1."""
    try:
        import langgraph.checkpoint.postgres  # noqa: F401

        pytest.skip("postgres driver installed; cannot assert the missing-driver path")
    except ImportError:
        pass

    with pytest.raises((ImportError, RuntimeError)) as error_info:
        async with build_checkpointer(
            backend=CHECKPOINTER_BACKEND_POSTGRES,
            postgres_connection_string="postgresql://localhost/db",
        ):
            pass
    assert "postgres" in str(error_info.value).lower()
