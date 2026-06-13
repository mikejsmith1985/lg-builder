"""
Tests for the workflow library (Phase 4 of the agents -> supervisor -> workflows direction).

These pin the Workflow model (round-trip + validation), the built-in catalog that registers the SDLC
flow as Workflow #1 (with a renderable graph derived from the SDLC rails + the agent registry), and
the store's persisted workflows table.
"""

from __future__ import annotations

import tempfile

import pytest

from admin_console_store import AdminConsoleStore
from agent_registry import AGENT_ID_GAP, AGENT_ID_INTAKE, AGENT_ID_JIRA, AGENT_ID_VALIDATOR
from workflow_registry import (
    NODE_KIND_AGENT,
    PLAYBOOK_ID_SDLC,
    WORKFLOW_SOURCE_BUILTIN,
    Workflow,
    WorkflowEdge,
    WorkflowGraph,
    WorkflowNode,
    build_builtin_workflows,
)
from supervisor import SDLC_RAILS


def _temp_store() -> AdminConsoleStore:
    """A store on a throwaway database; built-in workflows are seeded on init."""
    return AdminConsoleStore(database_path=f"{tempfile.mkdtemp()}/workflows.sqlite3")


# ── Model ────────────────────────────────────────────────────────────────────


def test_playbook_round_trips_with_nested_graph():
    """GIVEN a workflow with a graph THEN it survives a to_dict/from_dict round-trip unchanged."""
    workflow = Workflow(
        playbook_id="pb_demo",
        name="Demo",
        description="A demo flow.",
        trigger="Run me when demoing.",
        graph_ref="supervisor:SDLC_RAILS",
        graph_spec=WorkflowGraph(
            nodes=[WorkflowNode("a", "Intake", NODE_KIND_AGENT, agent_id="worker_intake")],
            edges=[WorkflowEdge("a", "b", "Ready")],
        ),
    )
    rehydrated = Workflow.from_dict(workflow.to_dict())
    assert rehydrated == workflow
    assert isinstance(rehydrated.graph_spec, WorkflowGraph)
    assert rehydrated.graph_spec.nodes[0].agent_id == "worker_intake"


def test_playbook_requires_id_trigger_and_known_source():
    """GIVEN malformed workflows THEN construction fails loudly."""
    with pytest.raises(ValueError):
        Workflow(playbook_id="  ", name="x", description="d", trigger="run me when")
    with pytest.raises(ValueError):
        Workflow(playbook_id="pb", name="x", description="d", trigger="   ")
    with pytest.raises(ValueError):
        Workflow(playbook_id="pb", name="x", description="d", trigger="run", source="nonsense")


# ── Built-in catalog: Workflow #1 ─────────────────────────────────────────────


def test_catalog_registers_playbook_one():
    """GIVEN the catalog THEN Workflow #1 is present, built-in, with a routing trigger."""
    workflows = build_builtin_workflows()
    assert len(workflows) == 1
    sdlc = workflows[0]
    assert sdlc.playbook_id == PLAYBOOK_ID_SDLC
    assert sdlc.source == WORKFLOW_SOURCE_BUILTIN and sdlc.is_builtin is True
    assert sdlc.trigger.strip() and sdlc.description.strip()
    # Built-in executable form is the supervisor + the SDLC rails, not a generated file.
    assert sdlc.graph_ref == "supervisor:SDLC_RAILS"


def test_playbook_one_graph_is_derived_from_the_sdlc_rails():
    """GIVEN Workflow #1's graph THEN its agent nodes are exactly the SDLC rails' workers.

    Deriving the render model from the rails (not a hand-listed copy) is what keeps the viewer and
    the running Supervisor from ever telling two different stories.
    """
    sdlc = build_builtin_workflows()[0]
    agent_node_ids = {node.agent_id for node in sdlc.graph_spec.nodes if node.kind == NODE_KIND_AGENT}
    assert agent_node_ids == {
        SDLC_RAILS.intake_agent_id,
        SDLC_RAILS.validator_agent_id,
        SDLC_RAILS.gap_agent_id,
        SDLC_RAILS.jira_agent_id,
    }
    assert agent_node_ids == {AGENT_ID_INTAKE, AGENT_ID_VALIDATOR, AGENT_ID_GAP, AGENT_ID_JIRA}


def test_playbook_one_graph_has_the_dor_branch():
    """GIVEN Workflow #1's graph THEN the Definition-of-Ready gate branches to ready and not-ready."""
    sdlc = build_builtin_workflows()[0]
    edges_by_source: dict[str, list[WorkflowEdge]] = {}
    for edge in sdlc.graph_spec.edges:
        edges_by_source.setdefault(edge.source, []).append(edge)

    # The gate fans out to at least the ready (jira) and not-ready (gap) branches.
    gate_targets = {edge.target for edge in edges_by_source.get("dor_gate", [])}
    assert "jira" in gate_targets
    assert "gap" in gate_targets
    # Agent node labels come from the registry (human names, not raw ids).
    intake_node = next(n for n in sdlc.graph_spec.nodes if n.agent_id == AGENT_ID_INTAKE)
    assert intake_node.label and intake_node.label != AGENT_ID_INTAKE


def test_every_builtin_playbook_round_trips():
    """GIVEN each built-in workflow THEN it survives a full to_dict/from_dict round-trip."""
    for workflow in build_builtin_workflows():
        assert Workflow.from_dict(workflow.to_dict()) == workflow


# ── Persisted library (store) ─────────────────────────────────────────────────


def test_store_seeds_playbook_one_on_init():
    """GIVEN a fresh store THEN Workflow #1 is seeded and listable."""
    store = _temp_store()
    listed = store.list_workflows()
    assert [p.playbook_id for p in listed] == [PLAYBOOK_ID_SDLC]


def test_store_get_and_delete_playbook():
    """GIVEN a seeded store THEN a workflow can be fetched by id and deleted."""
    store = _temp_store()
    assert store.get_workflow(PLAYBOOK_ID_SDLC) is not None
    assert store.get_workflow("nope") is None
    assert store.delete_workflow(PLAYBOOK_ID_SDLC) is True
    assert store.get_workflow(PLAYBOOK_ID_SDLC) is None
    assert store.delete_workflow(PLAYBOOK_ID_SDLC) is False


def test_store_upsert_custom_playbook_round_trips():
    """GIVEN a custom (generated-style) workflow THEN it persists and round-trips exactly."""
    store = _temp_store()
    custom = Workflow(
        playbook_id="pb_custom",
        name="Custom Flow",
        description="A user-authored flow.",
        trigger="Run me when a custom condition is met.",
        source="generated",
        graph_ref="generated/pb_custom.py",
        is_builtin=False,
    )
    store.upsert_workflow(custom)
    assert store.get_workflow("pb_custom") == custom


def test_store_playbook_seeding_is_idempotent_across_restarts():
    """GIVEN the same database opened twice THEN re-seeding does not duplicate Workflow #1."""
    database_path = f"{tempfile.mkdtemp()}/workflows.sqlite3"
    first = AdminConsoleStore(database_path=database_path)
    second = AdminConsoleStore(database_path=database_path)
    assert len(first.list_workflows()) == len(second.list_workflows()) == 1
