"""
Tests for the live playbook executors (the wire from the runner to the real services).

Uses fake async services so the executor wiring — request building, response mapping, and state
threading between steps — is proven without any credentials. A credentialed session swaps in the
real services via build_live_executors_from_environment().
"""

from __future__ import annotations

from agent_registry import AGENT_ID_INTAKE, AGENT_ID_JIRA, build_builtin_agents
from live_playbook_executors import build_live_executors
from playbook_builder import build_linear_playbook
from playbook_runner import STEP_STATUS_RAN, run_playbook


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
        validator_service=_FailingService(),  # unused in this playbook
        gap_service=_FailingService(),
        jira_service=jira,
    )
    playbook = build_linear_playbook(
        name="Intake -> Jira",
        trigger="Run me to intake then create Jira.",
        description="",
        worker_agent_ids=[AGENT_ID_INTAKE, AGENT_ID_JIRA],
        agents=agents,
    )

    run = run_playbook(playbook, {"ticket_id": "INC123"}, agents, executors=executors)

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
    playbook = build_linear_playbook(
        name="Intake only", trigger="run me", description="",
        worker_agent_ids=[AGENT_ID_INTAKE], agents=agents,
    )

    run = run_playbook(playbook, {"ticket_id": "INC1"}, agents, executors=executors)

    assert run.completed is False
    assert run.steps[0].status == "error"
    assert "boom" in run.steps[0].summary
