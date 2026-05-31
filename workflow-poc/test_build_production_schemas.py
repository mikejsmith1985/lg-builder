"""
Unit tests for Phase 1 — Schema & Shared Foundation (issue #28).

Covers: new WorkflowStatus values, ImplementationPlan, BuildState, ProductionState,
AdminConsoleStore CRUD for build/production runs, and config round-trips.
All tests use in-memory or tmp SQLite so they leave no side effects.
"""

import json
import os
import tempfile
from datetime import datetime, timezone

import pytest

from admin_console_models import BuildWorkflowConfig, ProductionWorkflowConfig
from admin_console_store import AdminConsoleStore
from schemas import (
    BuildState,
    ImplementationPlan,
    ProductionState,
    WorkflowStatus,
)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_build_state(
    build_run_id: str = "build-001",
    intake_ticket_id: str = "SNow-001",
    jira_issue_id: str = "PROJ-1",
    workflow_status: WorkflowStatus = WorkflowStatus.ASSIGNED,
) -> BuildState:
    now = _now_iso()
    return BuildState(
        build_run_id=build_run_id,
        intake_ticket_id=intake_ticket_id,
        jira_issue_id=jira_issue_id,
        workflow_status=workflow_status,
        created_timestamp=now,
        updated_timestamp=now,
    )


def _make_production_state(
    production_run_id: str = "prod-001",
    build_run_id: str = "build-001",
    jira_issue_id: str = "PROJ-1",
    workflow_status: WorkflowStatus = WorkflowStatus.VERIFYING_PRODUCTION,
) -> ProductionState:
    now = _now_iso()
    return ProductionState(
        production_run_id=production_run_id,
        build_run_id=build_run_id,
        jira_issue_id=jira_issue_id,
        workflow_status=workflow_status,
        created_timestamp=now,
        updated_timestamp=now,
    )


@pytest.fixture()
def tmp_store(tmp_path):
    """AdminConsoleStore backed by a fresh temporary SQLite database."""
    db_path = str(tmp_path / "test.sqlite3")
    return AdminConsoleStore(database_path=db_path)


# ── WorkflowStatus ─────────────────────────────────────────────────────────────

def test_all_nine_new_workflow_status_values_are_valid_strings():
    new_statuses = [
        WorkflowStatus.ASSIGNED,
        WorkflowStatus.AI_PLANNING,
        WorkflowStatus.WAITING_DEV,
        WorkflowStatus.WAITING_PR_REVIEW,
        WorkflowStatus.DEPLOYING,
        WorkflowStatus.VERIFYING_PRODUCTION,
        WorkflowStatus.MONITORING,
        WorkflowStatus.ENHANCEMENT_FLAGGED,
        WorkflowStatus.PRODUCTION_COMPLETE,
    ]
    for status in new_statuses:
        assert isinstance(status.value, str), f"{status} value should be a string"
        assert status.value == status.value.upper(), f"{status} value should be upper-case"


# ── ImplementationPlan ────────────────────────────────────────────────────────

def test_implementation_plan_enforces_required_fields():
    with pytest.raises(Exception):
        # Missing all required fields — should raise a Pydantic ValidationError
        ImplementationPlan()


def test_implementation_plan_accepts_valid_data():
    plan = ImplementationPlan(
        summary="Add user export feature",
        approach="Extend existing export service",
        task_breakdown=["1. Create endpoint", "2. Add CSV serializer"],
        technical_notes=["Use existing auth middleware"],
        suggested_test_cases=["Test empty export", "Test large export"],
        estimated_complexity="medium",
    )
    assert plan.summary == "Add user export feature"
    assert plan.estimated_complexity == "medium"
    assert plan.generated_timestamp is None  # optional field


# ── BuildState serialisation ──────────────────────────────────────────────────

def test_build_state_serialises_and_deserialises_without_loss():
    plan = ImplementationPlan(
        summary="Implement OAuth login",
        approach="Use existing OAuth library",
        task_breakdown=["Configure provider", "Add callback route"],
        technical_notes=["Requires PKCE"],
        suggested_test_cases=["Happy path login", "Invalid token"],
        estimated_complexity="high",
    )
    original = BuildState(
        build_run_id="build-roundtrip-001",
        intake_ticket_id="SNow-999",
        jira_issue_id="PROJ-42",
        jira_issue_url="https://jira.example.com/browse/PROJ-42",
        assigned_developer="alice@example.com",
        implementation_plan=plan,
        workflow_status=WorkflowStatus.WAITING_DEV,
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
        audit_log=[{"event": "assigned", "actor": "system"}],
    )
    serialised = original.model_dump_json()
    restored = BuildState.model_validate_json(serialised)

    assert restored.build_run_id == original.build_run_id
    assert restored.jira_issue_id == original.jira_issue_id
    assert restored.assigned_developer == original.assigned_developer
    assert restored.workflow_status == WorkflowStatus.WAITING_DEV.value
    assert restored.implementation_plan.summary == plan.summary
    assert restored.audit_log == original.audit_log


# ── ProductionState serialisation ─────────────────────────────────────────────

def test_production_state_serialises_and_deserialises_without_loss():
    original = ProductionState(
        production_run_id="prod-roundtrip-001",
        build_run_id="build-001",
        jira_issue_id="PROJ-42",
        deployed_version="v1.2.3",
        deployed_environment="staging",
        verification_decision="verified",
        verifier_name="bob@example.com",
        defects_detected=[{"type": "null_pointer", "location": "checkout.py:42"}],
        spawned_intake_run_ids=["SNow-100"],
        enhancement_signals=[{"signal": "slow_query", "context": "reports"}],
        workflow_status=WorkflowStatus.MONITORING,
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
    )
    serialised = original.model_dump_json()
    restored = ProductionState.model_validate_json(serialised)

    assert restored.production_run_id == original.production_run_id
    assert restored.build_run_id == original.build_run_id
    assert restored.deployed_version == original.deployed_version
    assert restored.workflow_status == WorkflowStatus.MONITORING.value
    assert restored.defects_detected == original.defects_detected
    assert restored.spawned_intake_run_ids == original.spawned_intake_run_ids


# ── AdminConsoleStore — build run CRUD ────────────────────────────────────────

def test_upsert_build_run_then_get_build_run_round_trips_correctly(tmp_store):
    state = _make_build_state(build_run_id="build-crud-001")
    tmp_store.upsert_build_run(state)

    retrieved = tmp_store.get_build_run("build-crud-001")

    assert retrieved is not None
    assert retrieved.build_run_id == state.build_run_id
    assert retrieved.intake_ticket_id == state.intake_ticket_id
    assert retrieved.jira_issue_id == state.jira_issue_id


def test_list_build_runs_with_status_filter_returns_only_matching_items(tmp_store):
    assigned_state = _make_build_state("build-a", workflow_status=WorkflowStatus.ASSIGNED)
    planning_state = _make_build_state("build-b", workflow_status=WorkflowStatus.AI_PLANNING)
    waiting_state = _make_build_state("build-c", workflow_status=WorkflowStatus.WAITING_DEV)

    for state in [assigned_state, planning_state, waiting_state]:
        tmp_store.upsert_build_run(state)

    assigned_results = tmp_store.list_build_runs(status_filter="ASSIGNED")
    assert len(assigned_results) == 1
    assert assigned_results[0].build_run_id == "build-a"

    all_results = tmp_store.list_build_runs()
    assert len(all_results) == 3


# ── AdminConsoleStore — production run CRUD ───────────────────────────────────

def test_upsert_production_run_then_get_production_run_round_trips_correctly(tmp_store):
    state = _make_production_state(production_run_id="prod-crud-001")
    tmp_store.upsert_production_run(state)

    retrieved = tmp_store.get_production_run("prod-crud-001")

    assert retrieved is not None
    assert retrieved.production_run_id == state.production_run_id
    assert retrieved.build_run_id == state.build_run_id
    assert retrieved.jira_issue_id == state.jira_issue_id


# ── BuildWorkflowConfig round-trip ────────────────────────────────────────────

def test_build_workflow_config_to_dict_from_dict_round_trip():
    config = BuildWorkflowConfig(
        assignment_mode="fixed",
        default_developer="carol@example.com",
        developer_roster=("carol@example.com", "dave@example.com"),
        github_repo_url="https://github.com/example/repo",
        ai_planning_enabled=True,
        plan_notification_channel="#dev-notify",
    )
    serialised = config.to_dict()
    restored = BuildWorkflowConfig.from_dict(serialised)

    assert restored.assignment_mode == "fixed"
    assert restored.default_developer == "carol@example.com"
    assert "carol@example.com" in restored.developer_roster
    assert restored.github_repo_url == "https://github.com/example/repo"
    assert restored.ai_planning_enabled is True
    # Verify the dict is JSON-serialisable (developer_roster must be a list, not tuple)
    json.dumps(serialised)


# ── ProductionWorkflowConfig round-trip ──────────────────────────────────────

def test_production_workflow_config_to_dict_from_dict_round_trip():
    config = ProductionWorkflowConfig(
        default_verifier="eve@example.com",
        verify_notification_channel="#prod-verify",
        monitoring_enabled=True,
        monitoring_poll_interval_seconds=120.0,
        analytics_enabled=False,
        defect_intake_auto_spawn=True,
    )
    serialised = config.to_dict()
    restored = ProductionWorkflowConfig.from_dict(serialised)

    assert restored.default_verifier == "eve@example.com"
    assert restored.monitoring_poll_interval_seconds == 120.0
    assert restored.analytics_enabled is False
    assert restored.defect_intake_auto_spawn is True
    # Verify the dict is JSON-serialisable
    json.dumps(serialised)
