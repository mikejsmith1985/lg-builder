"""
Tests for the three phase-handoff fixes that enable full idea-to-production E2E flow.

Handoff 1 — Intake → Build:
  _maybe_trigger_build_run creates a BuildState when the intake produces a Jira issue.

Handoff 2 — Build → (deterministic terminal):
  _finalize_deployed_sdlc_ticket transitions Jira to a done status when a build reaches DEPLOYING
  and does NOT create a production run — deploy is the SDLC ticket's deterministic terminal.

Handoff 3 — Production defect → Intake (legacy in-process spawn, now dormant):
  _build_intake_trigger (in the now-unfed production_workflow_runner) still creates a BuildState
  for a defect signal; in the live path defects instead re-enter via the monitoring watcher raising
  a new ServiceNow incident. These tests keep covering the function in isolation.
"""

from __future__ import annotations

import asyncio
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from admin_console_store import AdminConsoleStore
from schemas import BuildState, WorkflowStatus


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
    """Deterministic SDLC terminal: deploy = done. The build does NOT chain into a separate
    production-monitoring workflow; it transitions Jira to a done status and stops. Ongoing
    production health is watched separately (ProductionMonitoringTrigger raises a new incident)."""

    def test_deploying_does_not_create_a_production_run(self):
        """GIVEN a build state at DEPLOYING
        WHEN _finalize_deployed_sdlc_ticket is called
        THEN NO production run is created — deploy is the deterministic terminal.
        """
        import build_workflow_runner as bwr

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

            store.upsert_build_run(build_state)
            bwr._finalize_deployed_sdlc_ticket(store, build_state)

            assert store.list_production_runs() == [], "Deploy must be the terminal — no production run"
            # The terminal stamps DEPLOYED so the pipeline shows "complete", not a perpetual "deploying".
            assert store.list_build_runs()[0].workflow_status == WorkflowStatus.DEPLOYED

    def test_deploying_transitions_jira_to_done(self, monkeypatch):
        """GIVEN a deployed build WHEN finalized THEN the Jira issue is transitioned toward Done
        so the close-the-loop trigger can close the originating ServiceNow ticket.
        """
        import build_workflow_runner as bwr

        transitions: list[tuple[str, str]] = []

        class _FakeAdapter:
            def transition_issue(self, issue_id, transition_name):
                transitions.append((issue_id, transition_name))

        monkeypatch.setattr(bwr, "_build_jira_adapter", lambda: _FakeAdapter())
        with tempfile.TemporaryDirectory() as tmpdir:
            store = _store(tmpdir)
            bwr._finalize_deployed_sdlc_ticket(
                store,
                BuildState(
                    build_run_id="build_run_deploying_done",
                    intake_ticket_id="SNow-006",
                    jira_issue_id="PROJ-12",
                    workflow_status=WorkflowStatus.DEPLOYING,
                    created_timestamp=_now_iso(),
                    updated_timestamp=_now_iso(),
                ),
            )
        assert transitions and transitions[0] == ("PROJ-12", "Done")

    @pytest.mark.asyncio
    async def test_build_poll_does_not_create_production_run_on_deploying(self):
        """Integration test: when run_single_build_poll drives a build to DEPLOYING via a real
        LangGraph resume, NO production run is created (deterministic terminal at deploy).
        """
        from build_workflow_runner import run_single_build_poll
        from build_workflow_orchestrator import BuildWorkflowOrchestrator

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

            mock_assignment = AsyncMock()
            mock_assignment.process_request = AsyncMock(return_value=_ASSIGNMENT)
            mock_planning = AsyncMock()
            mock_planning.process_request = AsyncMock(return_value=_PLANNING)

            orchestrator = BuildWorkflowOrchestrator(
                assignment_service=mock_assignment,
                planning_service=mock_planning,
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

            # Poll 3: approve PR → DEPLOYING → SDLC terminal (NO production run created)
            store.set_build_resume_pending("build_run_handoff2_001", "pr_review_decision", "approve")
            await run_single_build_poll(store, orchestrator)

            assert store.list_production_runs() == [], (
                "Deploy is the deterministic SDLC terminal — no production run should be auto-created"
            )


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
