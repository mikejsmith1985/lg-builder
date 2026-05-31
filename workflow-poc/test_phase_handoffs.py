"""
Tests for the three phase-handoff fixes that enable full idea-to-production E2E flow.

Handoff 1 — Intake → Build:
  _maybe_trigger_build_run creates a BuildState when the intake produces a Jira issue.

Handoff 2 — Build → Production:
  _maybe_trigger_production_run creates a ProductionState when a build reaches DEPLOYING.

Handoff 3 — Production defect → Intake:
  _build_intake_trigger returns an async callable that creates a new BuildState
  for each detected production defect so the build runner investigates the fix.
  The trigger is also wired into build_production_orchestrator_from_store so
  the orchestrator calls it automatically.
"""

from __future__ import annotations

import asyncio
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from admin_console_store import AdminConsoleStore
from schemas import BuildState, ProductionState, WorkflowStatus


# ── Helpers ───────────────────────────────────────────────────────────────────


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _store(tmpdir: str) -> AdminConsoleStore:
    return AdminConsoleStore(database_path=str(Path(tmpdir) / "handoff_test.db"))


# ── Handoff 1: Intake → Build ─────────────────────────────────────────────────


class TestHandoff1IntakeToBuild:
    """_maybe_trigger_build_run wires Intake completions into the build queue."""

    def test_creates_build_run_when_jira_issue_id_is_set(self):
        """GIVEN a completed intake outcome with a jira_issue_id
        WHEN _maybe_trigger_build_run is called
        THEN a BuildState with assigned_developer=None is created in the store
        so build_workflow_runner picks it up.
        """
        from continuous_live_runner import ContinuousRunnerTicketOutcome, _maybe_trigger_build_run

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            outcome = ContinuousRunnerTicketOutcome(
                ticket_identifier="SNow-001",
                route_name="ready_path",
                jira_issue_id="PROJ-42",
                jira_issue_url="https://jira.example.com/PROJ-42",
            )

            _maybe_trigger_build_run(store, outcome)

            build_runs = store.list_build_runs()
            assert len(build_runs) == 1, f"Expected 1 build run but got {len(build_runs)}"
            run = build_runs[0]
            assert run.jira_issue_id == "PROJ-42"
            assert run.intake_ticket_id == "SNow-001"
            assert run.assigned_developer is None, "assigned_developer must be None for runner pickup"
            assert str(run.workflow_status) == "ASSIGNED"

    def test_skips_when_jira_issue_id_is_none(self):
        """GIVEN an outcome with no jira_issue_id (e.g. auto-rejected ticket)
        WHEN _maybe_trigger_build_run is called
        THEN no build run is created.
        """
        from continuous_live_runner import ContinuousRunnerTicketOutcome, _maybe_trigger_build_run

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            outcome = ContinuousRunnerTicketOutcome(
                ticket_identifier="SNow-002",
                route_name="rejected_path",
                jira_issue_id=None,
                jira_issue_url=None,
            )

            _maybe_trigger_build_run(store, outcome)

            build_runs = store.list_build_runs()
            assert len(build_runs) == 0, "Expected no build run for rejected/no-Jira outcome"

    def test_is_idempotent_when_build_run_already_exists(self):
        """GIVEN a build run for jira_issue_id already exists in the store
        WHEN _maybe_trigger_build_run is called with the same jira_issue_id
        THEN no duplicate build run is created.
        """
        from continuous_live_runner import ContinuousRunnerTicketOutcome, _maybe_trigger_build_run

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            # Pre-create a build run for the same Jira issue.
            existing = BuildState(
                build_run_id="build_run_existing_001",
                intake_ticket_id="SNow-003",
                jira_issue_id="PROJ-99",
                workflow_status=WorkflowStatus.ASSIGNED,
                created_timestamp=_now_iso(),
                updated_timestamp=_now_iso(),
            )
            store.upsert_build_run(existing)

            outcome = ContinuousRunnerTicketOutcome(
                ticket_identifier="SNow-003",
                route_name="ready_path",
                jira_issue_id="PROJ-99",
                jira_issue_url=None,
            )

            _maybe_trigger_build_run(store, outcome)

            build_runs = store.list_build_runs()
            assert len(build_runs) == 1, (
                f"Expected exactly 1 build run (no duplicate created) but got {len(build_runs)}"
            )


# ── Handoff 2: Build → Production ────────────────────────────────────────────


class TestHandoff2BuildToProduction:
    """_maybe_trigger_production_run wires DEPLOYING builds into the production queue."""

    def test_creates_production_run_when_build_reaches_deploying(self):
        """GIVEN a build state with DEPLOYING status
        WHEN _maybe_trigger_production_run is called
        THEN a ProductionState with VERIFYING_PRODUCTION and empty audit_log is
        created in the store so production_workflow_runner picks it up.
        """
        from build_workflow_runner import _maybe_trigger_production_run

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            build_state = BuildState(
                build_run_id="build_run_deploying_001",
                intake_ticket_id="SNow-004",
                jira_issue_id="PROJ-10",
                jira_issue_url="https://jira.example.com/PROJ-10",
                workflow_status=WorkflowStatus.DEPLOYING,
                created_timestamp=_now_iso(),
                updated_timestamp=_now_iso(),
            )

            _maybe_trigger_production_run(store, build_state)

            production_runs = store.list_production_runs()
            assert len(production_runs) == 1, f"Expected 1 production run but got {len(production_runs)}"
            run = production_runs[0]
            assert run.build_run_id == "build_run_deploying_001"
            assert run.jira_issue_id == "PROJ-10"
            assert str(run.workflow_status) == "VERIFYING_PRODUCTION"
            assert run.audit_log == [], "audit_log must be empty for production runner pickup"

    def test_is_idempotent_when_production_run_already_exists(self):
        """GIVEN a production run for this build_run_id already exists
        WHEN _maybe_trigger_production_run is called again
        THEN no duplicate production run is created.
        """
        from build_workflow_runner import _maybe_trigger_production_run

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            build_state = BuildState(
                build_run_id="build_run_deploying_002",
                intake_ticket_id="SNow-005",
                jira_issue_id="PROJ-11",
                workflow_status=WorkflowStatus.DEPLOYING,
                created_timestamp=_now_iso(),
                updated_timestamp=_now_iso(),
            )
            # Pre-create a production run for this build.
            existing_prod = ProductionState(
                production_run_id="production_run_existing_001",
                build_run_id="build_run_deploying_002",
                jira_issue_id="PROJ-11",
                workflow_status=WorkflowStatus.VERIFYING_PRODUCTION,
                created_timestamp=_now_iso(),
                updated_timestamp=_now_iso(),
            )
            store.upsert_production_run(existing_prod)

            _maybe_trigger_production_run(store, build_state)

            production_runs = store.list_production_runs()
            assert len(production_runs) == 1, (
                f"Expected exactly 1 production run (no duplicate) but got {len(production_runs)}"
            )

    @pytest.mark.asyncio
    async def test_build_poll_triggers_production_run_on_deploying_completion(self):
        """Integration test: when run_single_build_poll drives a build to DEPLOYING
        via a real LangGraph resume, a production run is auto-created in the store.
        """
        from build_workflow_runner import run_single_build_poll
        from build_workflow_orchestrator import BuildWorkflowOrchestrator
        from langgraph_orchestrator import FileStateCheckpointer

        _ASSIGNMENT = {"success": True, "assigned_developer": "alice@example.com", "assignment_mode": "fixed"}
        _PLANNING = {
            "success": True,
            "implementation_plan": {
                "summary": "Plan", "approach": "TDD", "task_breakdown": ["Step 1"],
                "technical_notes": ["N1"], "suggested_test_cases": ["T1"],
            },
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            ckpt_dir = str(Path(tmpdir) / "ckpts")

            mock_assignment = AsyncMock()
            mock_assignment.process_request = AsyncMock(return_value=_ASSIGNMENT)
            mock_planning = AsyncMock()
            mock_planning.process_request = AsyncMock(return_value=_PLANNING)

            orchestrator = BuildWorkflowOrchestrator(
                assignment_service=mock_assignment,
                planning_service=mock_planning,
                state_checkpointer=FileStateCheckpointer(checkpoint_directory=ckpt_dir),
                admin_console_store=store,
            )

            # Create API-style build run.
            now = _now_iso()
            build_state = BuildState(
                build_run_id="build_run_handoff2_001",
                intake_ticket_id="SNow-100",
                jira_issue_id="PROJ-100",
                workflow_status=WorkflowStatus.ASSIGNED,
                assigned_developer=None,
                created_timestamp=now,
                updated_timestamp=now,
            )
            store.upsert_build_run(build_state)

            # Poll 1: assignment + planning → WAITING_DEV HITL
            await run_single_build_poll(store, orchestrator)
            assert store.list_production_runs() == [], "No production run yet at HITL pause"

            # Poll 2: submit PR URL → WAITING_PR_REVIEW HITL
            store.set_build_resume_pending("build_run_handoff2_001", "dev_submitted_pr", "https://github.com/pr/1")
            await run_single_build_poll(store, orchestrator)
            assert store.list_production_runs() == [], "No production run yet after PR submitted"

            # Poll 3: approve PR → DEPLOYING → production run auto-created
            store.set_build_resume_pending("build_run_handoff2_001", "pr_review_decision", "approve")
            await run_single_build_poll(store, orchestrator)

            production_runs = store.list_production_runs()
            assert len(production_runs) == 1, (
                f"Expected 1 production run auto-created after DEPLOYING but got {len(production_runs)}"
            )
            assert production_runs[0].build_run_id == "build_run_handoff2_001"
            assert production_runs[0].audit_log == [], "Production run must have empty audit_log for runner pickup"


# ── Handoff 3: Production defect → Intake ────────────────────────────────────


class TestHandoff3ProductionDefectToIntake:
    """_build_intake_trigger creates a new build run for each production defect."""

    @pytest.mark.asyncio
    async def test_trigger_creates_build_run_for_defect(self):
        """GIVEN a defect signal dict
        WHEN the intake trigger callable is invoked
        THEN a new BuildState with assigned_developer=None is created in the store.
        """
        from production_workflow_runner import _build_intake_trigger

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            trigger = _build_intake_trigger(store)

            defect_signal = {
                "type": "error",
                "severity": "high",
                "description": "NullPointerException in checkout flow",
                "environment": "production",
                "source_provider": "simulated",
            }

            returned_run_id = await trigger(defect_signal)

            assert returned_run_id is not None, "Expected a run_id to be returned"
            assert returned_run_id.startswith("build_run_defect_"), (
                f"Expected run_id to start with 'build_run_defect_' but got {returned_run_id!r}"
            )

            build_runs = store.list_build_runs()
            assert len(build_runs) == 1, f"Expected 1 build run created for defect but got {len(build_runs)}"
            run = build_runs[0]
            assert run.build_run_id == returned_run_id
            assert run.assigned_developer is None, "Defect build run must be unassigned for runner pickup"
            assert str(run.workflow_status) == "ASSIGNED"

    @pytest.mark.asyncio
    async def test_trigger_creates_separate_run_per_defect(self):
        """GIVEN two defect signals
        WHEN the trigger is called for each
        THEN two separate build runs are created — one per defect.
        """
        from production_workflow_runner import _build_intake_trigger

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            trigger = _build_intake_trigger(store)

            defect_a = {"type": "error", "description": "Checkout 500", "environment": "production"}
            defect_b = {"type": "latency", "description": "Slow DB query", "environment": "production"}

            id_a = await trigger(defect_a)
            id_b = await trigger(defect_b)

            assert id_a != id_b, "Each defect must produce a unique run_id"
            assert len(store.list_build_runs()) == 2, "Expected 2 separate build runs"

    def test_trigger_is_wired_in_orchestrator_factory(self):
        """GIVEN build_production_orchestrator_from_store is called
        WHEN the returned orchestrator is inspected
        THEN _intake_workflow_trigger is not None — the trigger is wired.
        """
        from production_workflow_runner import build_production_orchestrator_from_store

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            orch = build_production_orchestrator_from_store(store, str(Path(tmpdir) / "ckpts"))

        assert orch._intake_workflow_trigger is not None, (
            "Expected _intake_workflow_trigger to be wired in ProductionWorkflowOrchestrator "
            "but it is None — defect→Intake feedback loop is broken"
        )

    @pytest.mark.asyncio
    async def test_trigger_handles_error_gracefully(self):
        """GIVEN a store that raises on upsert_build_run
        WHEN the trigger is called
        THEN None is returned and no exception propagates — the workflow completes regardless.
        """
        from production_workflow_runner import _build_intake_trigger
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            trigger = _build_intake_trigger(store)

            with patch.object(store, "upsert_build_run", side_effect=RuntimeError("DB locked")):
                result = await trigger({"type": "error", "description": "some defect"})

            assert result is None, "Expected None returned when store raises — trigger must not propagate"
