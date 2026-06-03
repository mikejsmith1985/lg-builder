"""
End-to-end test for the composable action flow: two Creates (Jira + GitHub) plus a Writeback.

This is the Phase-4 in-process proof of the whole feature: a real ServiceNow-originated ticket runs
through the full orchestrator graph (intake → validation → the ordered action steps) and BOTH a Jira
issue and a GitHub issue are created, then the originating ServiceNow ticket is written back — exactly
the flow the builder can now compose. External systems are faked (the live run against real
Jira/GitHub/ServiceNow + the Playwright UI drive are deferred to a credentialed session), but the
orchestration, the per-connector adapter dispatch, the shared created_refs, and the ordering are all
exercised for real.
"""

from __future__ import annotations

import tempfile

import pytest

from admin_console_models import WorkflowBlueprintConfig
from connector_action_adapters import ActionResult
from langgraph_orchestrator import FileStateCheckpointer, LangGraphWorkflowOrchestrator


class _StaticAsyncService:
    """Async agent-service stub returning queued responses in order."""

    def __init__(self, responses: list[dict]):
        self._responses = responses
        self.invocation_count = 0

    async def process_request(self, request_payload: dict) -> dict:
        del request_payload
        response = self._responses[min(self.invocation_count, len(self._responses) - 1)]
        self.invocation_count += 1
        return response


class _RecordingGitHubAdapter:
    """GitHub connector adapter that records calls and returns a fixed created issue reference."""

    connector = "github"

    def __init__(self) -> None:
        self.create_configs: list[dict] = []

    async def create(self, ticket_state, config):
        self.create_configs.append(config)
        return ActionResult(
            is_success=True,
            summary="Created GitHub issue #501",
            ref_key="501",
            ref_url="https://github.com/acme/repo/issues/501",
        )

    async def writeback(self, ticket_state, config):
        return ActionResult(is_success=True, summary="Commented on GitHub issue")

    async def close(self, ticket_state, config):
        return ActionResult(is_success=True, summary="Closed GitHub issue")


class _RecordingServiceNowOutbound:
    """Records ServiceNow write-back attempts so the test can assert the loop was closed."""

    def __init__(self) -> None:
        self.mark_ready_invocations: list[dict] = []

    def mark_ticket_ready_for_development(self, ticket_record_identifier, jira_issue_id, jira_issue_url):
        self.mark_ready_invocations.append(
            {
                "ticket_record_identifier": ticket_record_identifier,
                "jira_issue_id": jira_issue_id,
                "jira_issue_url": jira_issue_url,
            }
        )


def _ready_intake_response() -> dict:
    """An intake result for a ServiceNow-originated, implementation-ready ticket."""
    return {
        "success": True,
        "ticket_id": "INC500",
        "normalized_data": {
            "title": "Reliable outbound status retries",
            "description": (
                "Business value: protect customer trust. As a support specialist I need outbound "
                "status updates retried reliably. Acceptance criteria: retries happen three times "
                "and operations is alerted. System constraints: carrier API rate limits apply."
            ),
            "priority": "High",
            "category": "integration",
            "requester_name": "Maya Patel",
            "requester_role": "Support Specialist",
            # Marks the ticket as ServiceNow-originated so the write-back targets the right record.
            "additional_metadata": {"source": "ServiceNow", "source_ticket_id": "snow-sys-500"},
        },
    }


def _ready_validation_response() -> dict:
    return {
        "success": True,
        "validation_result": {
            "is_ready": True,
            "business_value_found": True,
            "user_persona_identified": True,
            "acceptance_criteria_explicit": True,
            "system_constraints_identified": True,
            "missing_criteria": [],
            "justification": "All Definition of Ready criteria are present.",
            "criteria_details": [],
        },
    }


def _jira_create_response() -> dict:
    return {
        "success": True,
        "jira_issue_id": "SBRO-500",
        "jira_issue_url": "https://example.atlassian.net/browse/SBRO-500",
        "jira_content": {
            "summary": "Reliable outbound status retries",
            "business_context": "Protect customer trust.",
            "user_story": "As a support specialist I need reliable retries so customers stay informed.",
            "technical_scope": ["Add retry with backoff"],
            "constraints": ["Honor carrier rate limits"],
            "acceptance_criteria": ["Retries three times", "Alerts operations"],
            "edge_cases": ["Carrier timeout"],
            "markdown_body": "# Reliable outbound status retries",
        },
    }


def _composable_blueprint() -> WorkflowBlueprintConfig:
    """A ready path of: Create→Jira, Create→GitHub, Writeback→ServiceNow."""
    return WorkflowBlueprintConfig.from_dict(
        {
            "pipeline_steps": ["intake", "validation", "jira_create", "servicenow_writeback"],
            "is_not_ready_path_enabled": False,
            "ready_path_steps": ["jira_create", "servicenow_writeback"],
            "not_ready_path_steps": [],
            "action_steps": [
                {"instance_id": "c-jira", "action_kind": "create", "connector": "jira", "config": {}},
                {"instance_id": "c-gh", "action_kind": "create", "connector": "github", "config": {"labels": ["intake"]}},
                {"instance_id": "w-snow", "action_kind": "writeback", "connector": "servicenow", "config": {}},
            ],
        }
    )


@pytest.mark.asyncio
async def test_two_creates_and_a_writeback_run_end_to_end():
    """GIVEN a ready ticket and a Jira+GitHub create + ServiceNow writeback flow WHEN it runs THEN
    both systems get an issue and the originating ServiceNow ticket is written back, in order."""
    github_adapter = _RecordingGitHubAdapter()
    servicenow_outbound = _RecordingServiceNowOutbound()
    with tempfile.TemporaryDirectory() as checkpoint_directory:
        orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=_StaticAsyncService([_ready_intake_response()]),
            validator_service=_StaticAsyncService([_ready_validation_response()]),
            gap_service=_StaticAsyncService([{"success": True, "gap_analysis": {"questions": []}}]),
            jira_service=_StaticAsyncService([_jira_create_response()]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=checkpoint_directory),
            servicenow_outbound=servicenow_outbound,
            workflow_blueprint=_composable_blueprint(),
            connector_action_adapters={"github": github_adapter},
        )

        execution_summary = await orchestrator.run_workflow(ticket_identifier="INC500")

        ticket_state = execution_summary.ticket_state
        # The flow completed down the ready path.
        assert execution_summary.route_name == "ready_path"
        assert execution_summary.is_interrupted is False
        assert ticket_state.workflow_status == "COMPLETED"

        # Create → Jira produced an issue and recorded it for downstream steps.
        assert ticket_state.jira_issue_id == "SBRO-500"
        assert ticket_state.created_refs["jira"]["key"] == "SBRO-500"

        # Create → GitHub produced a *second* issue via the registered adapter — the composable win.
        assert github_adapter.create_configs == [{"labels": ["intake"]}]
        assert ticket_state.created_refs["github"]["key"] == "501"

        # Writeback → ServiceNow closed the loop on the originating ticket using the Jira reference.
        assert servicenow_outbound.mark_ready_invocations == [
            {
                "ticket_record_identifier": "snow-sys-500",
                "jira_issue_id": "SBRO-500",
                "jira_issue_url": "https://example.atlassian.net/browse/SBRO-500",
            }
        ]


@pytest.mark.asyncio
async def test_writeback_to_github_uses_the_issue_created_earlier_in_the_flow():
    """GIVEN a Create→GitHub then Writeback→GitHub flow WHEN it runs THEN the writeback targets the
    issue the create made (cross-action data flow via created_refs, no expression language)."""
    captured: dict = {}

    class _LinkingGitHubAdapter:
        connector = "github"

        async def create(self, ticket_state, config):
            return ActionResult(is_success=True, ref_key="777", ref_url="https://github.com/acme/repo/issues/777")

        async def writeback(self, ticket_state, config):
            captured["writeback_ref"] = ticket_state.created_refs.get("github", {}).get("key")
            return ActionResult(is_success=True)

        async def close(self, ticket_state, config):
            return ActionResult(is_success=True)

    blueprint = WorkflowBlueprintConfig.from_dict(
        {
            "pipeline_steps": ["intake", "validation", "jira_create", "servicenow_writeback"],
            "is_not_ready_path_enabled": False,
            "ready_path_steps": ["jira_create", "servicenow_writeback"],
            "not_ready_path_steps": [],
            "action_steps": [
                {"instance_id": "c-gh", "action_kind": "create", "connector": "github", "config": {}},
                {"instance_id": "w-gh", "action_kind": "writeback", "connector": "github", "config": {}},
            ],
        }
    )
    with tempfile.TemporaryDirectory() as checkpoint_directory:
        orchestrator = LangGraphWorkflowOrchestrator(
            intake_service=_StaticAsyncService([_ready_intake_response()]),
            validator_service=_StaticAsyncService([_ready_validation_response()]),
            gap_service=_StaticAsyncService([{"success": True, "gap_analysis": {"questions": []}}]),
            jira_service=_StaticAsyncService([_jira_create_response()]),
            state_checkpointer=FileStateCheckpointer(checkpoint_directory=checkpoint_directory),
            workflow_blueprint=blueprint,
            connector_action_adapters={"github": _LinkingGitHubAdapter()},
        )

        await orchestrator.run_workflow(ticket_identifier="INC501")

        # The writeback saw the issue number the create recorded.
        assert captured["writeback_ref"] == "777"
