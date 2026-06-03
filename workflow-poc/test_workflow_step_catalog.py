"""Tests for the step catalog — the single source of truth for workflow steps.

These guard the invariant that every backend layer derives from STEP_CATALOG, so the
five-places-in-lockstep rigidity can't silently creep back in.
"""

from workflow_step_catalog import (
    ALLOWED_WORKFLOW_STEP_IDS,
    LOCKED_STEP_IDS_IN_ORDER,
    STEP_CATALOG,
    WORKFLOW_STEP_INTAKE,
    WORKFLOW_STEP_VALIDATION,
    is_locked_step,
    step_node_mapping,
)


def test_allowed_ids_are_derived_from_catalog():
    assert ALLOWED_WORKFLOW_STEP_IDS == frozenset(STEP_CATALOG)


def test_models_reexport_matches_catalog():
    # The many modules importing from admin_console_models must see the same set.
    import admin_console_models as models

    assert models.ALLOWED_WORKFLOW_STEP_IDS == frozenset(STEP_CATALOG)
    assert models.WORKFLOW_STEP_INTAKE == WORKFLOW_STEP_INTAKE


def test_locked_steps_are_intake_then_validation():
    assert LOCKED_STEP_IDS_IN_ORDER == [WORKFLOW_STEP_INTAKE, WORKFLOW_STEP_VALIDATION]
    assert is_locked_step(WORKFLOW_STEP_INTAKE)
    assert is_locked_step(WORKFLOW_STEP_VALIDATION)
    assert not is_locked_step("jira_create")


def test_every_step_declares_a_node_name_and_method():
    for step_id, descriptor in STEP_CATALOG.items():
        assert descriptor.step_id == step_id
        assert descriptor.node_name, f"{step_id} missing node_name"
        assert descriptor.node_method, f"{step_id} missing node_method"
        assert descriptor.connector_kind in {"servicenow", "jira", "internal"}


def test_node_names_are_unique():
    node_names = [d.node_name for d in STEP_CATALOG.values()]
    assert len(node_names) == len(set(node_names))


def test_orchestrator_implements_every_catalog_node_method():
    # Guards the registry contract: the generic graph builder does
    # getattr(self, descriptor.node_method) for each step, so every method must exist.
    from langgraph_orchestrator import LangGraphWorkflowOrchestrator

    for descriptor in STEP_CATALOG.values():
        assert hasattr(LangGraphWorkflowOrchestrator, descriptor.node_method), (
            f"orchestrator missing {descriptor.node_method} for step {descriptor.step_id}"
        )


def test_step_node_mapping_covers_all_steps():
    mapping = step_node_mapping()
    assert set(mapping) == set(STEP_CATALOG)
    assert mapping[WORKFLOW_STEP_INTAKE] == "intake_node"
