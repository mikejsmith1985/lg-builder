"""
Unit tests for the Hello World ACA deployment service.

All tests use mocks — no real Azure CLI or network calls are made.
SIM_BUILD_MODE=true is set by the autouse fixture.
"""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

from hello_world_aca_deployment import (
    ACADeploymentResult,
    HelloWorldACADeploymentService,
    _require_sim_build_mode,
)


# ── Fixtures ──────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _enable_sim_build_mode():
    """Enable SIM_BUILD_MODE for every test in this module."""
    saved = os.environ.get("SIM_BUILD_MODE")
    os.environ["SIM_BUILD_MODE"] = "true"
    yield
    if saved is None:
        os.environ.pop("SIM_BUILD_MODE", None)
    else:
        os.environ["SIM_BUILD_MODE"] = saved


# ── Guard tests ───────────────────────────────────────────────────────────────


def test_guard_raises_when_sim_build_mode_not_set() -> None:
    """SIM_BUILD_MODE guard must block deployment when the flag is absent."""
    os.environ.pop("SIM_BUILD_MODE", None)
    with pytest.raises(EnvironmentError, match="SIM_BUILD_MODE"):
        _require_sim_build_mode()


def test_guard_passes_when_sim_build_mode_true() -> None:
    """Guard must succeed when SIM_BUILD_MODE=true."""
    os.environ["SIM_BUILD_MODE"] = "true"
    _require_sim_build_mode()  # must not raise


# ── Deployment service tests ──────────────────────────────────────────────────


def _make_service() -> HelloWorldACADeploymentService:
    return HelloWorldACADeploymentService(
        app_name="test-hello-world",
        resource_group="test-rg",
        app_url="https://test.example.com",
    )


def test_deploy_clean_build_calls_az_with_introduce_bug_false() -> None:
    """Clean deployment sets INTRODUCE_BUG=false on the ACA app."""
    service = _make_service()
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = '{"id": "test"}'
    mock_result.stderr = ""

    with patch("subprocess.run", return_value=mock_result) as mock_run:
        result = service.deploy(introduce_bug=False)

    assert result.success
    assert not result.introduce_bug
    assert result.app_url == "https://test.example.com"
    called_args = mock_run.call_args[0][0]
    assert "INTRODUCE_BUG=false" in called_args


def test_deploy_buggy_build_calls_az_with_introduce_bug_true() -> None:
    """Bug deployment sets INTRODUCE_BUG=true on the ACA app."""
    service = _make_service()
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = "{}"
    mock_result.stderr = ""

    with patch("subprocess.run", return_value=mock_result) as mock_run:
        result = service.deploy(introduce_bug=True)

    assert result.success
    assert result.introduce_bug
    called_args = mock_run.call_args[0][0]
    assert "INTRODUCE_BUG=true" in called_args


def test_deploy_resolves_full_az_executable_path_for_windows_compatibility() -> None:
    """The deploy command must use the resolved az launcher path (not bare 'az'), so it runs on
    Windows where 'az' is a .cmd that CreateProcess cannot launch when invoked by bare name."""
    service = _make_service()
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = "{}"
    mock_result.stderr = ""
    resolved_az_path = r"C:\Program Files\Microsoft SDKs\Azure\CLI2\wbin\az.CMD"

    with patch("hello_world_aca_deployment.shutil.which", return_value=resolved_az_path), \
         patch("subprocess.run", return_value=mock_result) as mock_run:
        service.deploy(introduce_bug=True)

    called_args = mock_run.call_args[0][0]
    assert called_args[0] == resolved_az_path
    assert called_args[1] == "containerapp"


def test_deploy_falls_back_to_bare_az_when_launcher_not_on_path() -> None:
    """When the az launcher cannot be resolved on PATH, the command falls back to bare 'az'."""
    service = _make_service()
    mock_result = MagicMock()
    mock_result.returncode = 0
    mock_result.stdout = "{}"
    mock_result.stderr = ""

    with patch("hello_world_aca_deployment.shutil.which", return_value=None), \
         patch("subprocess.run", return_value=mock_result) as mock_run:
        service.deploy(introduce_bug=False)

    assert mock_run.call_args[0][0][0] == "az"


def test_deploy_returns_failure_on_nonzero_exit() -> None:
    """Non-zero az CLI exit code surfaces as a failed result, not an exception."""
    service = _make_service()
    mock_result = MagicMock()
    mock_result.returncode = 1
    mock_result.stdout = ""
    mock_result.stderr = "ERROR: ResourceNotFound"

    with patch("subprocess.run", return_value=mock_result):
        result = service.deploy(introduce_bug=False)

    assert not result.success
    assert "ResourceNotFound" in result.error_message


def test_deploy_handles_missing_az_cli_gracefully() -> None:
    """FileNotFoundError (az not installed) returns failure without raising."""
    service = _make_service()

    with patch("subprocess.run", side_effect=FileNotFoundError("az not found")):
        result = service.deploy(introduce_bug=False)

    assert not result.success
    assert "Azure CLI" in result.error_message


def test_deploy_handles_timeout_gracefully() -> None:
    """TimeoutExpired returns failure without propagating the exception."""
    import subprocess
    service = _make_service()

    with patch(
        "subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd="az", timeout=120),
    ):
        result = service.deploy(introduce_bug=False)

    assert not result.success
    assert "timed out" in result.error_message


# ── Build orchestrator integration: merge_deploy node ────────────────────────


@pytest.mark.asyncio
async def test_build_orchestrator_calls_aca_deploy_on_merge() -> None:
    """BuildWorkflowOrchestrator.merge_deploy invokes the ACA service and records the URL."""
    import tempfile
    from pathlib import Path
    from unittest.mock import AsyncMock

    from admin_console_models import BuildWorkflowConfig
    from admin_console_store import AdminConsoleStore
    from build_agent_services import BuildAssignmentAgentService, AIPlanningAgentService
    from build_workflow_orchestrator import BuildWorkflowOrchestrator
    from hitl_coordinator import HITLCoordinator
    from langgraph_orchestrator import FileStateCheckpointer
    from agent_service import AgentServiceConfig, AgentType
    from schemas import WorkflowStatus

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "test.db")
        checkpoint_dir = str(Path(tmpdir) / "checkpoints")
        Path(checkpoint_dir).mkdir()
        store = AdminConsoleStore(database_path=db_path)

        build_config = BuildWorkflowConfig(
            assignment_mode="fixed",
            default_developer="dev@example.com",
            developer_roster=["dev@example.com"],
        )

        def _cfg(name, atype):
            return AgentServiceConfig(
                service_name=name, agent_type=atype,
                version="1.0.0", environment="development"
            )

        # Mock the ACA deployment service.
        mock_aca = MagicMock()
        mock_aca.deploy.return_value = ACADeploymentResult(
            success=True,
            app_url="https://test-hello-world.example.com",
            introduce_bug=False,
        )

        orchestrator = BuildWorkflowOrchestrator(
            assignment_service=BuildAssignmentAgentService(
                config=_cfg("test_assign", AgentType.BUILD_ASSIGNMENT),
                build_workflow_config=build_config,
            ),
            planning_service=AIPlanningAgentService(
                config=_cfg("test_plan", AgentType.AI_PLANNING),
                build_workflow_config=build_config,
                llm_text_client=None,
            ),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=checkpoint_dir),
            hitl_coordinator=HITLCoordinator(
                checkpoint_directory=checkpoint_dir,
                admin_console_store=store,
            ),
            admin_console_store=store,
            build_config=build_config,
            aca_deployment_service=mock_aca,
        )

        # Drive through the full flow so merge_deploy actually fires.
        build_run_id = "test_build_aca_001"
        result = await orchestrator.run_workflow(
            jira_issue_id="ACRP-001",
            jira_issue_url=None,
            jira_content={"summary": "Hello World"},
            intake_ticket_id="SN-001",
            existing_run_id=build_run_id,
        )
        assert result.is_interrupted  # paused at WAITING_DEV

        # Simulate developer submitting a PR.
        store.set_build_resume_pending(build_run_id, "dev_submitted_pr", "https://github.com/pr/1")
        pending = store.get_build_resume_pending(build_run_id)
        result = await orchestrator.resume_workflow(
            run_id=build_run_id, responder_input=pending[1], resume_context=pending[0]
        )
        store.clear_build_resume_pending(build_run_id)
        assert result.is_interrupted  # paused at WAITING_PR_REVIEW

        # Reviewer approves.
        store.set_build_resume_pending(build_run_id, "pr_review_decision", "approve")
        pending = store.get_build_resume_pending(build_run_id)
        result = await orchestrator.resume_workflow(
            run_id=build_run_id, responder_input=pending[1], resume_context=pending[0]
        )
        store.clear_build_resume_pending(build_run_id)

        # Workflow should have reached DEPLOYING and called the ACA service.
        assert not result.is_interrupted
        status = getattr(result.build_state.workflow_status, "value", str(result.build_state.workflow_status))
        assert status == "DEPLOYING"
        mock_aca.deploy.assert_called_once()

        # Audit log should mention the ACA URL.
        audit_events = [e["event"] for e in result.build_state.audit_log]
        assert "DEPLOYING" in audit_events
        deploy_entry = next(e for e in result.build_state.audit_log if e["event"] == "DEPLOYING")
        assert "test-hello-world.example.com" in deploy_entry["details"]
