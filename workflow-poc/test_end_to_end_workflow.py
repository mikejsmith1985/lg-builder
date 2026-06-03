"""
End-to-end tests for ServiceNow intake through Jira creation workflow paths.
"""

from __future__ import annotations

import tempfile

import pytest

from agent_service import AgentServiceConfig, AgentType
from agent_services import GapAgentService, IntakeAgentService, JiraAgentService, ValidatorAgentService
from langgraph_orchestrator import FileStateCheckpointer, LangGraphWorkflowOrchestrator


class StubJiraIssueCreator:
    """Stub Jira issue creator that returns deterministic issue identifiers."""

    def __init__(self):
        self.created_issue_count = 0

    def create_issue_from_workflow(self, jira_content, normalized_ticket, project_key, field_configs=None):
        del jira_content, normalized_ticket, project_key, field_configs
        self.created_issue_count += 1
        issue_number = 900 + self.created_issue_count
        jira_issue_id = f"INT-{issue_number}"
        return {
            "jira_issue_id": jira_issue_id,
            "jira_issue_url": f"https://example.atlassian.net/browse/{jira_issue_id}",
            "mapped_fields": {"project": {"key": "INT"}},
            "raw_response": {"id": str(issue_number)},
        }


def _create_service(agent_type: AgentType, service_name: str):
    service_config = AgentServiceConfig(
        service_name=service_name,
        agent_type=agent_type,
        version="1.0.0",
        environment="development",
    )
    if agent_type == AgentType.INTAKE:
        return IntakeAgentService(service_config)
    if agent_type == AgentType.VALIDATOR:
        return ValidatorAgentService(service_config)
    if agent_type == AgentType.GAP:
        return GapAgentService(service_config)
    if agent_type == AgentType.JIRA:
        jira_service = JiraAgentService(service_config)
        jira_service.jira_issue_creator = StubJiraIssueCreator()
        return jira_service
    raise ValueError(f"Unsupported agent type: {agent_type}")


def _create_ready_servicenow_payload() -> dict:
    return {
        "sys_id": "e2e-ready-1",
        "number": "INC100001",
        "short_description": "Order status retry reliability",
        "description": (
            "Business value: reduce support escalations and protect customer trust. "
            "As a support specialist, I need outbound status updates retried reliably. "
            "Acceptance criteria: 1) failed calls retry three times; 2) alert operations within 2 minutes; "
            "3) successful retries are visible in dashboard. "
            "System constraints: depends on carrier API with 100 requests per minute and encryption controls."
        ),
        "priority": "2",
        "category": "integration",
        "caller_id": {"display_value": "Maya Patel"},
        "u_requester_role": "Support Specialist",
    }


def _create_not_ready_servicenow_payload() -> dict:
    return {
        "sys_id": "e2e-not-ready-1",
        "number": "INC100002",
        "short_description": "Partner invoice export reliability",
        "description": (
            "Business value: reduce partner payment delays. "
            "As a finance analyst, I need stable partner invoice exports."
        ),
        "priority": "3",
        "category": "finance",
        "caller_id": {"display_value": "Jordan Lee"},
        "u_requester_role": "Finance Analyst",
    }


@pytest.mark.asyncio
async def test_e2e_happy_path_servicenow_to_ready_to_jira():
    """GIVEN ready ServiceNow ticket WHEN workflow runs THEN Jira issue is created on ready path."""
    with tempfile.TemporaryDirectory() as checkpoint_directory:
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=_create_service(AgentType.INTAKE, "Intake Agent"),
            validator_service=_create_service(AgentType.VALIDATOR, "Validator Agent"),
            gap_service=_create_service(AgentType.GAP, "Gap Agent"),
            jira_service=_create_service(AgentType.JIRA, "Jira Agent"),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=checkpoint_directory),
        )
        workflow_orchestrator._build_fallback_raw_ticket = lambda ticket_identifier: _create_ready_servicenow_payload()

        execution_summary = await workflow_orchestrator.run_workflow(ticket_identifier="INC100001")

        assert execution_summary.route_name == "ready_path"
        assert execution_summary.is_interrupted is False
        assert execution_summary.ticket_state.workflow_status == "COMPLETED"
        assert execution_summary.ticket_state.jira_issue_id is not None
        assert execution_summary.ticket_state.jira_issue_id.startswith("INT-")


@pytest.mark.asyncio
async def test_e2e_not_ready_path_servicenow_to_gap_then_resume_to_jira():
    """GIVEN incomplete ServiceNow ticket WHEN resumed with PO input THEN workflow reaches Jira path."""
    with tempfile.TemporaryDirectory() as checkpoint_directory:
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=_create_service(AgentType.INTAKE, "Intake Agent"),
            validator_service=_create_service(AgentType.VALIDATOR, "Validator Agent"),
            gap_service=_create_service(AgentType.GAP, "Gap Agent"),
            jira_service=_create_service(AgentType.JIRA, "Jira Agent"),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=checkpoint_directory),
        )
        workflow_orchestrator._build_fallback_raw_ticket = lambda ticket_identifier: _create_not_ready_servicenow_payload()

        first_execution = await workflow_orchestrator.run_workflow(ticket_identifier="INC100002")
        resumed_execution = await workflow_orchestrator.resume_workflow(
            run_id=first_execution.run_id,
            product_owner_response_text=(
                "Acceptance criteria: 1) export succeeds for CSV and PDF; "
                "2) retry failures within 5 minutes; 3) notify finance operations. "
                "System constraints: partner API rate limit is 60 per minute and logs must retain encryption controls."
            ),
        )

        assert first_execution.route_name == "not_ready_path"
        assert first_execution.is_interrupted is True
        assert len(first_execution.ticket_state.po_questions) > 0
        assert resumed_execution.route_name == "ready_path"
        assert resumed_execution.ticket_state.workflow_status == "COMPLETED"
        assert resumed_execution.ticket_state.jira_issue_id is not None
