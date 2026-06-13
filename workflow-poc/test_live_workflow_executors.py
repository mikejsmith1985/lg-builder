"""
Tests for the live workflow executors (the wire from the runner to the real services).

Uses fake async services so the executor wiring — request building, response mapping, and state
threading between steps — is proven without any credentials. A credentialed session swaps in the
real services via build_live_executors_from_environment().
"""

from __future__ import annotations

from agent_registry import AGENT_ID_INTAKE, AGENT_ID_JIRA, build_builtin_agents
from live_workflow_executors import build_live_executors
from workflow_builder import build_linear_workflow
from workflow_runner import STEP_STATUS_RAN, run_workflow


class _FakeIntakeService:
    async def process_request(self, request):
        assert request["ticket_id"] == "INC123"
        return {"success": True, "normalized_data": {"title": "Export CSV", "description": "normalized desc"}}


class _FakeJiraService:
    def __init__(self):
        self.seen_normalized = None

    async def process_request(self, request):
        # Proves state threaded: the Jira step sees the intake step's normalized_data.
        self.seen_normalized = request["normalized_data"]
        return {"success": True, "jira_content": {}, "jira_issue_id": "SDLC-42", "jira_issue_url": "http://j/SDLC-42"}


class _FailingService:
    async def process_request(self, request):
        return {"success": False, "error_message": "boom"}


def test_live_executors_run_intake_then_jira_with_state_threading():
    """GIVEN fake intake + jira services THEN the runner drives them and threads normalized_data through."""
    agents = build_builtin_agents()
    jira = _FakeJiraService()
    executors = build_live_executors(
        intake_service=_FakeIntakeService(),
        validator_service=_FailingService(),  # unused in this workflow
        gap_service=_FailingService(),
        jira_service=jira,
    )
    workflow = build_linear_workflow(
        name="Intake -> Jira",
        trigger="Run me to intake then create Jira.",
        description="",
        worker_agent_ids=[AGENT_ID_INTAKE, AGENT_ID_JIRA],
        agents=agents,
    )

    run = run_workflow(workflow, {"ticket_id": "INC123"}, agents, executors=executors)

    assert run.completed is True
    assert [s.status for s in run.steps] == [STEP_STATUS_RAN, STEP_STATUS_RAN]
    # The Jira step received the intake step's normalized_data (state threaded through the run).
    assert jira.seen_normalized == {"title": "Export CSV", "description": "normalized desc"}
    assert run.steps[1].output == {"jira_issue_id": "SDLC-42", "jira_issue_url": "http://j/SDLC-42"}


def test_live_executor_records_a_service_failure_as_an_error_step():
    """GIVEN a failing service THEN the step is recorded as an error and the run is not complete."""
    agents = build_builtin_agents()
    executors = build_live_executors(
        intake_service=_FailingService(),
        validator_service=_FailingService(),
        gap_service=_FailingService(),
        jira_service=_FailingService(),
    )
    workflow = build_linear_workflow(
        name="Intake only", trigger="run me", description="",
        worker_agent_ids=[AGENT_ID_INTAKE], agents=agents,
    )

    run = run_workflow(workflow, {"ticket_id": "INC1"}, agents, executors=executors)

    assert run.completed is False
    assert run.steps[0].status == "error"
    assert "boom" in run.steps[0].summary


def test_ensure_connector_env_from_store_fills_missing_without_overriding():
    """GIVEN a saved config WHEN bridging to env THEN missing connector vars are filled (setdefault)."""
    import os
    from live_workflow_executors import ensure_connector_env_from_store

    class _SN:
        instance_url = "https://demo.service-now.com"
        username = "snuser"
        password = "snpass"

    class _Jira:
        base_url = "https://demo.atlassian.net"
        username = "jirauser"
        api_token = "jiratoken"
        project_key = "DEMO"

    class _Cfg:
        servicenow = _SN()
        jira = _Jira()

    class _Store:
        def get_active_config(self):
            return _Cfg()

    keys = ["SNOW_DEV_ADMIN_URL", "JIRA_BASE_URL", "JIRA_PROJECT_KEY", "SNOW_DEV_ADMIN_USERNAME"]
    saved = {k: os.environ.pop(k, None) for k in keys}
    os.environ["JIRA_BASE_URL"] = "https://already-set.example"  # team.env precedence
    try:
        ensure_connector_env_from_store(_Store())
        assert os.environ["SNOW_DEV_ADMIN_URL"] == "https://demo.service-now.com"
        assert os.environ["SNOW_DEV_ADMIN_USERNAME"] == "snuser"
        assert os.environ["JIRA_PROJECT_KEY"] == "DEMO"
        # setdefault never overrides an env value that is already present.
        assert os.environ["JIRA_BASE_URL"] == "https://already-set.example"
    finally:
        for k in keys:
            os.environ.pop(k, None)
            if saved[k] is not None:
                os.environ[k] = saved[k]
