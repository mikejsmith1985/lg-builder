"""
Leadership walkthrough demo for POC-9.10 with deterministic end-to-end outcomes.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile

from agent_service import AgentServiceConfig, AgentType
from agent_services import GapAgentService, IntakeAgentService, JiraAgentService, ValidatorAgentService
from integration_adapters import create_service_now_record_client
from langgraph_orchestrator import FileStateCheckpointer, LangGraphWorkflowOrchestrator
from intake_logic import TicketContentNormalizer
from runtime_env_bootstrap import ensure_live_integration_environment
from validator_logic import RequirementsValidatorOrchestrator


LEADERSHIP_RESULTS_FILE_NAME = "leadership_demo_results.json"
REAL_MODE_ENV_NAME = "POC_USE_REAL_SERVICES"
SUPPORTED_WALKTHROUGH_MODES = ("auto", "real", "demo")
HITL_CHECKPOINTS_DIRECTORY_ENV_NAME = "HITL_CHECKPOINTS_DIR"


class DemoJiraIssueCreator:
    """Deterministic Jira creator for leadership walkthrough without external API calls."""

    def __init__(self):
        self.issue_counter = 0

    def create_issue_from_workflow(self, jira_content, normalized_ticket, project_key, field_configs=None):
        del jira_content, normalized_ticket, project_key, field_configs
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


def _create_service(agent_type: AgentType, service_name: str, use_real_services: bool):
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
        if not use_real_services:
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


def _select_live_service_now_tickets() -> tuple[dict, dict]:
    """Choose one ready and one not-ready live ServiceNow ticket for the walkthrough."""
    service_now_api_client = create_service_now_record_client()
    live_ticket_payloads = service_now_api_client.fetch_recent_tickets(limit=10, query="active=true")
    validator_orchestrator = RequirementsValidatorOrchestrator()
    ticket_content_normalizer = TicketContentNormalizer()

    ready_ticket_payload = None
    not_ready_ticket_payload = None

    for raw_ticket_payload in live_ticket_payloads:
        normalized_ticket_data = ticket_content_normalizer.normalize_ticket(raw_ticket_payload)
        validation_result = validator_orchestrator.validate_ticket(
            raw_title=normalized_ticket_data["title"],
            raw_description=normalized_ticket_data["description"],
            normalized_data=normalized_ticket_data,
        )
        if validation_result.is_ready and ready_ticket_payload is None:
            ready_ticket_payload = raw_ticket_payload
        if not validation_result.is_ready and not_ready_ticket_payload is None:
            not_ready_ticket_payload = raw_ticket_payload
        if ready_ticket_payload and not_ready_ticket_payload:
            return ready_ticket_payload, not_ready_ticket_payload

    raise ValueError(
        "Unable to find both a ready and not-ready live ServiceNow ticket for the leadership walkthrough."
    )


def _build_product_owner_response(gap_questions: list[str]) -> str:
    gap_question_summary = "; ".join(gap_questions)
    return (
        "Acceptance criteria: 1) export succeeds for CSV and PDF; "
        "2) retry failed jobs within 5 minutes; 3) notify finance operations. "
        "System constraints: depends on partner API with rate limit 60 requests per minute and encryption controls are mandatory. "
        f"Questions addressed: {gap_question_summary}"
    )


def _resolve_walkthrough_mode(
    requested_mode: str,
    bootstrap_environment: Callable[[], dict] = ensure_live_integration_environment,
) -> tuple[str, dict | None]:
    """Resolve walkthrough execution mode and bootstrap live integration environment when needed."""
    if requested_mode == "demo":
        return "demo", None

    bootstrap_summary = bootstrap_environment()
    can_use_live_integrations = bootstrap_summary.get("can_use_live_integrations", False)
    if requested_mode == "real":
        if not can_use_live_integrations:
            mcp_mode_warning = bootstrap_summary.get("mcp_mode_warning")
            if mcp_mode_warning:
                raise ValueError(mcp_mode_warning)
            missing_runtime_items = bootstrap_summary.get("missing_required_runtime_items", [])
            missing_item_summary = ", ".join(missing_runtime_items) if missing_runtime_items else "unknown runtime requirement"
            raise ValueError(
                f"Real mode requires live integration readiness. Missing: {missing_item_summary}."
            )
        return "real", bootstrap_summary

    if can_use_live_integrations:
        return "real", bootstrap_summary
    return "demo", bootstrap_summary


async def run_leadership_walkthrough(use_real_services: bool = False) -> dict:
    """Run both happy and not-ready scenarios and return summary output for leadership demo."""
    if use_real_services:
        bootstrap_summary = ensure_live_integration_environment()
        if not bootstrap_summary.get("can_use_live_integrations", False):
            mcp_mode_warning = bootstrap_summary.get("mcp_mode_warning")
            if mcp_mode_warning:
                raise ValueError(mcp_mode_warning)
            missing_runtime_items = bootstrap_summary.get("missing_required_runtime_items", [])
            missing_item_summary = ", ".join(missing_runtime_items) if missing_runtime_items else "unknown runtime requirement"
            raise ValueError(f"Real mode requires live integration readiness. Missing: {missing_item_summary}.")

    with tempfile.TemporaryDirectory() as checkpoint_directory:
        if use_real_services:
            ready_ticket_payload, not_ready_ticket_payload = _select_live_service_now_tickets()
        else:
            ready_ticket_payload = _create_ready_payload()
            not_ready_ticket_payload = _create_not_ready_payload()

        workflow_orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=_create_service(AgentType.INTAKE, "Intake Agent", use_real_services),
            validator_service=_create_service(AgentType.VALIDATOR, "Validator Agent", use_real_services),
            gap_service=_create_service(AgentType.GAP, "Gap Agent", use_real_services),
            jira_service=_create_service(AgentType.JIRA, "Jira Agent", use_real_services),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=checkpoint_directory),
        )

        workflow_orchestrator._build_fallback_raw_ticket = lambda ticket_identifier: ready_ticket_payload
        happy_path_execution = await workflow_orchestrator.run_workflow(
            ticket_identifier=ready_ticket_payload["number"],
            intake_fetch_raw_data=use_real_services,
        )
        happy_path_summary = LeadershipScenarioResult(
            scenario_name="ready_path",
            route_name=happy_path_execution.route_name,
            is_interrupted=happy_path_execution.is_interrupted,
            workflow_status=happy_path_execution.ticket_state.workflow_status,
            jira_issue_id=happy_path_execution.ticket_state.jira_issue_id,
            question_count=len(happy_path_execution.ticket_state.po_questions),
        )

        workflow_orchestrator._build_fallback_raw_ticket = lambda ticket_identifier: not_ready_ticket_payload
        not_ready_execution = await workflow_orchestrator.run_workflow(
            ticket_identifier=not_ready_ticket_payload["number"],
            intake_fetch_raw_data=use_real_services,
        )
        resumed_execution = await workflow_orchestrator.resume_workflow(
            run_id=not_ready_execution.run_id,
            product_owner_response_text=_build_product_owner_response(not_ready_execution.ticket_state.po_questions),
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


def resolve_results_output_path() -> Path:
    """Resolve the walkthrough evidence path, preferring the shared checkpoint directory."""
    checkpoint_directory_value = os.getenv(HITL_CHECKPOINTS_DIRECTORY_ENV_NAME)
    if checkpoint_directory_value:
        checkpoint_directory_path = Path(checkpoint_directory_value)
        checkpoint_directory_path.mkdir(parents=True, exist_ok=True)
        return checkpoint_directory_path / LEADERSHIP_RESULTS_FILE_NAME
    return Path(__file__).with_name(LEADERSHIP_RESULTS_FILE_NAME)


def _parse_arguments() -> argparse.Namespace:
    """Parse command-line arguments for auto, real, or deterministic walkthrough execution."""
    argument_parser = argparse.ArgumentParser(description="Run the leadership walkthrough demo.")
    argument_parser.add_argument(
        "--mode",
        choices=SUPPORTED_WALKTHROUGH_MODES,
        default="auto",
        help="Execution mode: auto (default), real, or demo.",
    )
    return argument_parser.parse_args()


if __name__ == "__main__":
    import asyncio

    parsed_arguments = _parse_arguments()
    env_requests_real_mode = os.getenv(REAL_MODE_ENV_NAME, "").lower() in {
        "1",
        "true",
        "yes",
    }
    requested_mode = parsed_arguments.mode
    if requested_mode == "auto" and env_requests_real_mode:
        requested_mode = "real"
    selected_mode, mode_summary = _resolve_walkthrough_mode(requested_mode=requested_mode)
    should_use_real_services = selected_mode == "real"
    leadership_summary = asyncio.run(run_leadership_walkthrough(use_real_services=should_use_real_services))
    output_file_path = resolve_results_output_path()
    save_leadership_results(leadership_summary, output_file_path)
    if mode_summary is not None and requested_mode == "auto" and selected_mode == "demo":
        missing_item_summary = ", ".join(mode_summary.get("missing_required_runtime_items", []))
        print(
            f"Auto mode could not enable live integrations (missing: {missing_item_summary or 'unknown'}). "
            "Falling back to deterministic demo."
        )
    print(f"Leadership demo results saved to {output_file_path} (mode={selected_mode})")
