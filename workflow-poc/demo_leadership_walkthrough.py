"""
Leadership walkthrough demo for POC-9.10 with deterministic end-to-end outcomes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile

from agent_service import AgentServiceConfig, AgentType
from agent_services import GapAgentService, IntakeAgentService, JiraAgentService, ValidatorAgentService
from langgraph_orchestrator import FileStateCheckpointer, LangGraphWorkflowOrchestrator


LEADERSHIP_RESULTS_FILE_NAME = "leadership_demo_results.json"


class DemoJiraIssueCreator:
    """Deterministic Jira creator for leadership walkthrough without external API calls."""

    def __init__(self):
        self.issue_counter = 0

    def create_issue_from_workflow(self, jira_content, normalized_ticket, project_key):
        del jira_content, normalized_ticket, project_key
        self.issue_counter += 1
        jira_issue_id = f"INT-DEMO-{self.issue_counter}"
        return {
            "jira_issue_id": jira_issue_id,
            "jira_issue_url": f"https://example.atlassian.net/browse/{jira_issue_id}",
            "mapped_fields": {"project": {"key": "INT"}},
            "raw_response": {"id": str(self.issue_counter)},
        }


@dataclass(frozen=True)
class LeadershipScenarioResult:
    """Represents one scenario outcome in leadership walkthrough output."""

    scenario_name: str
    route_name: str
    is_interrupted: bool
    workflow_status: str
    jira_issue_id: str | None
    question_count: int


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
        jira_service.jira_issue_creator = DemoJiraIssueCreator()
        return jira_service
    raise ValueError(f"Unsupported agent type: {agent_type}")


def _create_ready_payload() -> dict:
    return {
        "sys_id": "demo-ready-1",
        "number": "INC-DEMO-001",
        "short_description": "Shipment notification retry hardening",
        "description": (
            "Business value: reduce support escalations and improve customer trust. "
            "As a support specialist, I need shipment retries handled automatically. "
            "Acceptance criteria: 1) retry failed events three times; 2) alert operations within 2 minutes; "
            "3) dashboard shows successful recovery. "
            "System constraints: depends on carrier API with 100 requests per minute and encryption controls."
        ),
        "priority": "2",
        "category": "integration",
        "caller_id": {"display_value": "Maya Patel"},
        "u_requester_role": "Support Specialist",
    }


def _create_not_ready_payload() -> dict:
    return {
        "sys_id": "demo-not-ready-1",
        "number": "INC-DEMO-002",
        "short_description": "Finance export reliability follow-up",
        "description": (
            "Business value: reduce partner payment delays. "
            "As a finance analyst, I need reliable partner invoice exports."
        ),
        "priority": "3",
        "category": "finance",
        "caller_id": {"display_value": "Jordan Lee"},
        "u_requester_role": "Finance Analyst",
    }


async def run_leadership_walkthrough() -> dict:
    """Run both happy and not-ready scenarios and return summary output for leadership demo."""
    with tempfile.TemporaryDirectory() as checkpoint_directory:
        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=_create_service(AgentType.INTAKE, "Intake Agent"),
            validator_service=_create_service(AgentType.VALIDATOR, "Validator Agent"),
            gap_service=_create_service(AgentType.GAP, "Gap Agent"),
            jira_service=_create_service(AgentType.JIRA, "Jira Agent"),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=checkpoint_directory),
        )

        workflow_orchestrator._build_fallback_raw_ticket = lambda ticket_identifier: _create_ready_payload()
        happy_path_execution = await workflow_orchestrator.run_workflow(ticket_identifier="INC-DEMO-001")
        happy_path_summary = LeadershipScenarioResult(
            scenario_name="ready_path",
            route_name=happy_path_execution.route_name,
            is_interrupted=happy_path_execution.is_interrupted,
            workflow_status=happy_path_execution.ticket_state.workflow_status,
            jira_issue_id=happy_path_execution.ticket_state.jira_issue_id,
            question_count=len(happy_path_execution.ticket_state.po_questions),
        )

        workflow_orchestrator._build_fallback_raw_ticket = lambda ticket_identifier: _create_not_ready_payload()
        not_ready_execution = await workflow_orchestrator.run_workflow(ticket_identifier="INC-DEMO-002")
        resumed_execution = await workflow_orchestrator.resume_workflow(
            run_id=not_ready_execution.run_id,
            product_owner_response_text=(
                "Acceptance criteria: 1) export succeeds for CSV and PDF; "
                "2) retry failed jobs within 5 minutes; 3) notify finance operations. "
                "System constraints: depends on partner API with rate limit 60 requests per minute and encryption controls are mandatory."
            ),
        )
        not_ready_path_summary = LeadershipScenarioResult(
            scenario_name="not_ready_then_resume_path",
            route_name=resumed_execution.route_name,
            is_interrupted=not_ready_execution.is_interrupted,
            workflow_status=resumed_execution.ticket_state.workflow_status,
            jira_issue_id=resumed_execution.ticket_state.jira_issue_id,
            question_count=len(not_ready_execution.ticket_state.po_questions),
        )

        return {
            "generated_timestamp": datetime.now(timezone.utc).isoformat(),
            "scenarios": [asdict(happy_path_summary), asdict(not_ready_path_summary)],
            "observability_provider": "logging (supports langsmith/application_insights via env)",
        }


def save_leadership_results(leadership_summary: dict, output_file_path: Path) -> None:
    """Persist leadership walkthrough results for documentation and issue evidence."""
    output_file_path.write_text(
        json.dumps(leadership_summary, indent=2),
        encoding="utf-8",
    )


if __name__ == "__main__":
    import asyncio

    leadership_summary = asyncio.run(run_leadership_walkthrough())
    output_file_path = Path(__file__).with_name(LEADERSHIP_RESULTS_FILE_NAME)
    save_leadership_results(leadership_summary, output_file_path)
    print(f"Leadership demo results saved to {output_file_path}")
