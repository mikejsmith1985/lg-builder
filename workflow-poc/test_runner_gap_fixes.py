"""
Targeted validation tests for all 7 Phase 6 gap fixes.

Each test class corresponds to one identified gap and asserts directly on the
behaviour added to fix it.  These tests use real SQLite stores and real LangGraph
where the gap fix touches runtime behaviour, and mocks only at service / external
integration boundaries.

Gap 1  — jira_content: real Jira ticket fields reach AIPlanningAgentService
Gap 2  — HITL notifications: HITLCoordinator is wired with a notification adapter
Gap 3  — Observability tracer: orchestrator receives a real tracer from environment
Gap 4  — SLA enforcement: enforce/escalate functions called in main loop
Gap 5  — Jira credentials from store: env vars populated from admin-console DB
Gap 6  — Checkpoint maintenance: run_checkpoint_maintenance called in main loop
Gap 7  — Config reload: orchestrator rebuilt when BuildWorkflowConfig changes
"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch, call

import pytest

from admin_console_models import BuildWorkflowConfig, ProductionWorkflowConfig
from admin_console_store import AdminConsoleStore
from build_workflow_orchestrator import BuildWorkflowOrchestrator
from build_workflow_runner import (
    _apply_jira_credentials_from_store,
    _build_jira_adapter,
    _fetch_jira_content,
    _load_sla_settings,
    build_orchestrator_from_store,
    run_single_build_poll,
)
from production_workflow_orchestrator import ProductionWorkflowOrchestrator
from production_workflow_runner import (
    build_production_orchestrator_from_store,
)
from langgraph_orchestrator import FileStateCheckpointer
from schemas import BuildState, WorkflowStatus


# ── Shared fixtures ───────────────────────────────────────────────────────────


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _api_build_state(run_id: str = "build_run_gap_001") -> BuildState:
    return BuildState(
        build_run_id=run_id,
        intake_ticket_id="SNow-GAP-001",
        jira_issue_id="PROJ-GAP",
        jira_issue_url=None,
        workflow_status=WorkflowStatus.ASSIGNED,
        assigned_developer=None,
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
    )


_ASSIGNMENT_RESPONSE = {
    "success": True, "assigned_developer": "alice@example.com", "assignment_mode": "fixed",
}
_PLANNING_RESPONSE = {
    "success": True,
    "implementation_plan": {
        "summary": "Plan", "approach": "TDD",
        "task_breakdown": ["Step 1"], "technical_notes": ["Note 1"],
        "suggested_test_cases": ["Test 1"],
    },
}


@pytest.fixture()
def env():
    """Real store + checkpointer + real orchestrator (mock services)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "gap_test.db")
        checkpoint_dir = str(Path(tmpdir) / "checkpoints")

        store = AdminConsoleStore(database_path=db_path)
        checkpointer = FileStateCheckpointer(checkpoint_directory=checkpoint_dir)

        mock_assignment = AsyncMock()
        mock_assignment.process_request = AsyncMock(return_value=_ASSIGNMENT_RESPONSE)
        mock_planning = AsyncMock()
        mock_planning.process_request = AsyncMock(return_value=_PLANNING_RESPONSE)

        orchestrator = BuildWorkflowOrchestrator(
            assignment_service=mock_assignment,
            planning_service=mock_planning,
            state_checkpointer=checkpointer,
            admin_console_store=store,
        )

        yield {
            "store": store,
            "checkpoint_dir": checkpoint_dir,
            "orchestrator": orchestrator,
            "mock_assignment": mock_assignment,
            "mock_planning": mock_planning,
        }


# ── Gap 1: jira_content ───────────────────────────────────────────────────────


class TestGap1JiraContent:
    """Gap 1 — _fetch_jira_content returns real fields; poll passes them to run_workflow."""

    def test_fetch_jira_content_extracts_summary_description_criteria(self):
        """GIVEN a Jira adapter that returns a standard issue response
        WHEN _fetch_jira_content is called
        THEN the dict contains summary, description, and acceptance_criteria.
        """
        mock_adapter = MagicMock()
        mock_adapter.get_issue = MagicMock(return_value={
            "key": "PROJ-1",
            "fields": {
                "summary": "Add login feature",
                "description": "As a user I want to log in",
                "customfield_10137": "1. Must work\n2. Must be secure",
            },
        })

        result = _fetch_jira_content("PROJ-1", mock_adapter)

        assert result["summary"] == "Add login feature"
        assert result["description"] == "As a user I want to log in"
        assert "Must work" in result["acceptance_criteria"]

    def test_fetch_jira_content_returns_empty_dict_on_jira_error(self):
        """GIVEN a Jira adapter that raises
        WHEN _fetch_jira_content is called
        THEN {} is returned — runner never blocks on Jira unavailability.
        """
        mock_adapter = MagicMock()
        mock_adapter.get_issue = MagicMock(side_effect=RuntimeError("Jira down"))

        result = _fetch_jira_content("PROJ-1", mock_adapter)

        assert result == {}

    @pytest.mark.asyncio
    async def test_poll_passes_jira_content_to_run_workflow(self, env):
        """GIVEN a mock jira_adapter returning real fields
        WHEN run_single_build_poll is called with that adapter
        THEN orchestrator.run_workflow is called with the fetched jira_content,
        not an empty dict — the runner's responsibility ends at passing it through.
        """
        store: AdminConsoleStore = env["store"]
        orchestrator: BuildWorkflowOrchestrator = env["orchestrator"]

        store.upsert_build_run(_api_build_state("build_run_gap_jira"))

        mock_jira_adapter = MagicMock()
        mock_jira_adapter.get_issue = MagicMock(return_value={
            "fields": {
                "summary": "Real ticket summary from Jira",
                "description": "Real description",
                "customfield_10137": "AC1\nAC2",
            }
        })

        # Spy on run_workflow to capture the jira_content argument.
        with patch.object(orchestrator, "run_workflow", wraps=orchestrator.run_workflow) as spy:
            await run_single_build_poll(store, orchestrator, jira_adapter=mock_jira_adapter)

        spy.assert_called_once()
        actual_jira_content = spy.call_args.kwargs.get("jira_content", {})
        assert actual_jira_content.get("summary") == "Real ticket summary from Jira", (
            f"Expected runner to pass real jira_content to run_workflow but got: {actual_jira_content!r}"
        )
        assert actual_jira_content.get("description") == "Real description"

    @pytest.mark.asyncio
    async def test_poll_proceeds_with_empty_content_when_no_adapter(self, env):
        """GIVEN no jira_adapter (jira_content={})
        WHEN run_single_build_poll is called
        THEN the workflow still starts (deterministic fallback plan used).
        """
        store: AdminConsoleStore = env["store"]
        orchestrator: BuildWorkflowOrchestrator = env["orchestrator"]

        store.upsert_build_run(_api_build_state("build_run_gap_noadapter"))
        summary = await run_single_build_poll(store, orchestrator, jira_adapter=None)

        assert summary["started"] == 1
        assert summary["errors"] == 0


# ── Gap 2: HITL notifications ─────────────────────────────────────────────────


class TestGap2HitlNotifications:
    """Gap 2 — build_orchestrator_from_store wires HITLCoordinator with a notification adapter."""

    def test_orchestrator_factory_creates_hitl_coordinator(self):
        """GIVEN a real store (no notification channels configured)
        WHEN build_orchestrator_from_store is called
        THEN the returned orchestrator has a non-None _hitl_coordinator.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap2.db"))
            orch = build_orchestrator_from_store(store, str(Path(tmpdir) / "ckpts"))

        assert orch._hitl_coordinator is not None, (
            "Expected _hitl_coordinator to be set; was None (gap 2 not fixed)"
        )

    def test_orchestrator_factory_hitl_coordinator_has_checkpoint_directory(self):
        """The HITLCoordinator checkpoint directory must match the runner checkpoint dir."""
        with tempfile.TemporaryDirectory() as tmpdir:
            checkpoint_dir = str(Path(tmpdir) / "ckpts")
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap2b.db"))
            orch = build_orchestrator_from_store(store, checkpoint_dir)

        assert orch._hitl_coordinator.checkpoint_directory == checkpoint_dir, (
            f"Expected checkpoint dir {checkpoint_dir!r} "
            f"but got {orch._hitl_coordinator.checkpoint_directory!r}"
        )

    def test_production_orchestrator_factory_creates_hitl_coordinator(self):
        """Same check for production runner orchestrator factory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap2c.db"))
            orch = build_production_orchestrator_from_store(store, str(Path(tmpdir) / "ckpts"))

        assert orch._hitl_coordinator is not None, (
            "Expected production orchestrator _hitl_coordinator to be set"
        )


# ── Gap 3: Observability tracer ───────────────────────────────────────────────


class TestGap3ObservabilityTracer:
    """Gap 3 — orchestrator factory accepts and stores an observability tracer."""

    def test_orchestrator_receives_observability_tracer(self):
        """GIVEN a tracer object passed to build_orchestrator_from_store
        WHEN the orchestrator is created
        THEN _observability_tracer is set to the supplied tracer.
        """
        mock_tracer = MagicMock()
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap3.db"))
            orch = build_orchestrator_from_store(
                store, str(Path(tmpdir) / "ckpts"), observability_tracer=mock_tracer
            )

        assert orch._observability_tracer is mock_tracer, (
            "Expected _observability_tracer to be the supplied mock tracer"
        )

    def test_production_orchestrator_receives_observability_tracer(self):
        """Same for production orchestrator factory."""
        mock_tracer = MagicMock()
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap3b.db"))
            orch = build_production_orchestrator_from_store(
                store, str(Path(tmpdir) / "ckpts"), observability_tracer=mock_tracer
            )

        assert orch._observability_tracer is mock_tracer


# ── Gap 4: SLA enforcement ────────────────────────────────────────────────────


class TestGap4SlaEnforcement:
    """Gap 4 — _load_sla_settings reads from store; main loop calls enforce/escalate."""

    def test_load_sla_settings_returns_zeros_when_no_config(self):
        """GIVEN a store with no active config
        WHEN _load_sla_settings is called
        THEN (0, 0, False) is returned — no SLA enforcement by default.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap4.db"))
            sla_response, sla_total, auto_reject = _load_sla_settings(store)

        assert sla_response == 0
        assert sla_total == 0
        assert auto_reject is False

    @pytest.mark.asyncio
    async def test_main_loop_calls_checkpoint_enforcement_when_sla_configured(self):
        """GIVEN a runner main loop with SLA configured
        WHEN one loop iteration runs
        THEN enforce_pending_checkpoint_sla and escalate_pending_checkpoints are called.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap4b.db"))

            with (
                patch("build_workflow_runner.enforce_pending_checkpoint_sla") as mock_enforce,
                patch("build_workflow_runner.escalate_pending_checkpoints") as mock_escalate,
                patch("build_workflow_runner._load_sla_settings", return_value=(30, 60, True)),
                patch("build_workflow_runner.build_orchestrator_from_store") as mock_factory,
                patch("build_workflow_runner.WorkflowObservabilityTracer") as mock_tracer_cls,
                patch("build_workflow_runner.run_checkpoint_maintenance"),
                patch("build_workflow_runner._apply_jira_credentials_from_store"),
                patch("build_workflow_runner._build_jira_adapter", return_value=None),
                patch("build_workflow_runner.asyncio.sleep", side_effect=KeyboardInterrupt),
            ):
                mock_factory.return_value = MagicMock()
                mock_tracer_cls.from_environment.return_value = MagicMock()
                mock_escalate.return_value = []

                try:
                    from build_workflow_runner import run_build_workflow_runner
                    await run_build_workflow_runner(store=store, checkpoint_dir=str(Path(tmpdir) / "ckpts"))
                except KeyboardInterrupt:
                    pass

            mock_escalate.assert_called_once()
            mock_enforce.assert_called_once()


# ── Gap 5: Jira credentials from store ───────────────────────────────────────


class TestGap5JiraCredentialsFromStore:
    """Gap 5 — _apply_jira_credentials_from_store hydrates env vars from the DB."""

    def test_applies_jira_url_from_store_when_env_missing(self):
        """GIVEN a store with a Jira base_url saved
        AND JIRA_BASE_URL not set in environment
        WHEN _apply_jira_credentials_from_store is called
        THEN JIRA_BASE_URL env var is set.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap5.db"))

            # Directly test by mocking get_active_config.
            mock_jira_cfg = MagicMock()
            mock_jira_cfg.base_url = "https://example.atlassian.net"
            mock_jira_cfg.username = "test@example.com"
            mock_jira_cfg.api_token = "secret-token"
            mock_jira_cfg.project_key = "PROJ"

            mock_config = MagicMock()
            mock_config.jira = mock_jira_cfg

            env_backup = {k: os.environ.pop(k, None) for k in
                         ["JIRA_BASE_URL", "JIRA_USERNAME", "JIRA_API_TOKEN", "JIRA_PROJECT_KEY"]}
            try:
                with patch.object(store, "get_active_config", return_value=mock_config):
                    _apply_jira_credentials_from_store(store)

                assert os.environ.get("JIRA_BASE_URL") == "https://example.atlassian.net", (
                    f"Expected JIRA_BASE_URL to be set from store but got: {os.environ.get('JIRA_BASE_URL')!r}"
                )
                assert os.environ.get("JIRA_USERNAME") == "test@example.com"
                assert os.environ.get("JIRA_API_TOKEN") == "secret-token"
            finally:
                # Restore original env state.
                for k, v in env_backup.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_does_not_override_existing_env_var(self):
        """GIVEN JIRA_BASE_URL already set in environment
        WHEN _apply_jira_credentials_from_store is called with a different value
        THEN the existing env var is NOT overwritten.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap5b.db"))

            mock_jira_cfg = MagicMock()
            mock_jira_cfg.base_url = "https://should-not-overwrite.atlassian.net"
            mock_jira_cfg.username = ""
            mock_jira_cfg.api_token = ""
            mock_jira_cfg.project_key = ""
            mock_config = MagicMock()
            mock_config.jira = mock_jira_cfg

            original_url = "https://original.atlassian.net"
            os.environ["JIRA_BASE_URL"] = original_url
            try:
                with patch.object(store, "get_active_config", return_value=mock_config):
                    _apply_jira_credentials_from_store(store)

                assert os.environ["JIRA_BASE_URL"] == original_url, (
                    "Expected existing JIRA_BASE_URL to be preserved but it was overwritten"
                )
            finally:
                os.environ.pop("JIRA_BASE_URL", None)


# ── Gap 6: Checkpoint maintenance ─────────────────────────────────────────────


class TestGap6CheckpointMaintenance:
    """Gap 6 — run_checkpoint_maintenance is called in the main loop."""

    @pytest.mark.asyncio
    async def test_main_loop_calls_checkpoint_maintenance(self):
        """GIVEN a runner main loop
        WHEN one iteration runs
        THEN run_checkpoint_maintenance is called for the checkpoint directory.
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap6.db"))
            checkpoint_dir = str(Path(tmpdir) / "ckpts")

            with (
                patch("build_workflow_runner.run_checkpoint_maintenance") as mock_maintenance,
                patch("build_workflow_runner._load_sla_settings", return_value=(0, 0, False)),
                patch("build_workflow_runner.build_orchestrator_from_store") as mock_factory,
                patch("build_workflow_runner.WorkflowObservabilityTracer") as mock_tracer_cls,
                patch("build_workflow_runner._apply_jira_credentials_from_store"),
                patch("build_workflow_runner._build_jira_adapter", return_value=None),
                patch("build_workflow_runner.asyncio.sleep", side_effect=KeyboardInterrupt),
            ):
                mock_factory.return_value = MagicMock()
                mock_tracer_cls.from_environment.return_value = MagicMock()

                try:
                    from build_workflow_runner import run_build_workflow_runner
                    await run_build_workflow_runner(store=store, checkpoint_dir=checkpoint_dir)
                except KeyboardInterrupt:
                    pass

            mock_maintenance.assert_called_once()
            call_kwargs = mock_maintenance.call_args
            assert call_kwargs[1]["checkpoint_directory"] == checkpoint_dir or \
                   call_kwargs[0][0] == checkpoint_dir, \
                   "Expected run_checkpoint_maintenance called with the runner checkpoint dir"


# ── Gap 7: Config reload ──────────────────────────────────────────────────────


class TestGap7ConfigReload:
    """Gap 7 — orchestrator is rebuilt when BuildWorkflowConfig changes between polls."""

    @pytest.mark.asyncio
    async def test_orchestrator_rebuilt_when_config_changes(self):
        """GIVEN a runner whose store config changes between poll cycles
        WHEN the main loop runs two iterations
        THEN build_orchestrator_from_store is called twice (initial + reload).
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap7.db"))
            checkpoint_dir = str(Path(tmpdir) / "ckpts")

            config_a = BuildWorkflowConfig(assignment_mode="fixed", default_developer="alice@example.com")
            config_b = BuildWorkflowConfig(assignment_mode="round_robin", developer_roster=("bob@example.com",))

            call_count = 0

            def _side_effect_sleep(_seconds):
                nonlocal call_count
                call_count += 1
                if call_count == 1:
                    # After first poll, change the store config.
                    store.save_build_workflow_config(config_b)
                else:
                    raise KeyboardInterrupt

            store.save_build_workflow_config(config_a)

            with (
                patch("build_workflow_runner.build_orchestrator_from_store") as mock_factory,
                patch("build_workflow_runner.WorkflowObservabilityTracer") as mock_tracer_cls,
                patch("build_workflow_runner._load_sla_settings", return_value=(0, 0, False)),
                patch("build_workflow_runner._apply_jira_credentials_from_store"),
                patch("build_workflow_runner._build_jira_adapter", return_value=None),
                patch("build_workflow_runner.run_checkpoint_maintenance"),
                patch("build_workflow_runner.asyncio.sleep", side_effect=_side_effect_sleep),
            ):
                mock_factory.return_value = MagicMock()
                mock_tracer_cls.from_environment.return_value = MagicMock()

                try:
                    from build_workflow_runner import run_build_workflow_runner
                    await run_build_workflow_runner(store=store, checkpoint_dir=checkpoint_dir)
                except KeyboardInterrupt:
                    pass

            # Called once at startup + once after config change = 2 total.
            assert mock_factory.call_count == 2, (
                f"Expected orchestrator factory called twice (initial + reload after config change) "
                f"but was called {mock_factory.call_count} time(s)"
            )

    @pytest.mark.asyncio
    async def test_orchestrator_not_rebuilt_when_config_unchanged(self):
        """GIVEN a runner whose store config does NOT change between polls
        WHEN the main loop runs two iterations
        THEN build_orchestrator_from_store is called only once (at startup).
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            store = AdminConsoleStore(database_path=str(Path(tmpdir) / "gap7b.db"))

            call_count = 0

            def _side_effect_sleep(_seconds):
                nonlocal call_count
                call_count += 1
                if call_count >= 2:
                    raise KeyboardInterrupt

            with (
                patch("build_workflow_runner.build_orchestrator_from_store") as mock_factory,
                patch("build_workflow_runner.WorkflowObservabilityTracer") as mock_tracer_cls,
                patch("build_workflow_runner._load_sla_settings", return_value=(0, 0, False)),
                patch("build_workflow_runner._apply_jira_credentials_from_store"),
                patch("build_workflow_runner._build_jira_adapter", return_value=None),
                patch("build_workflow_runner.run_checkpoint_maintenance"),
                patch("build_workflow_runner.asyncio.sleep", side_effect=_side_effect_sleep),
            ):
                mock_factory.return_value = MagicMock()
                mock_tracer_cls.from_environment.return_value = MagicMock()

                try:
                    from build_workflow_runner import run_build_workflow_runner
                    await run_build_workflow_runner(
                        store=store, checkpoint_dir=str(Path(tmpdir) / "ckpts")
                    )
                except KeyboardInterrupt:
                    pass

            assert mock_factory.call_count == 1, (
                f"Expected orchestrator factory called once (no config change) "
                f"but was called {mock_factory.call_count} time(s)"
            )
