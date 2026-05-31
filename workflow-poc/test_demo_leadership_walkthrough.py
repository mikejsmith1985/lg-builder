"""
Tests for leadership walkthrough demo scenarios and persisted result output.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from demo_leadership_walkthrough import (
    REAL_MODE_ENV_NAME,
    _resolve_walkthrough_mode,
    resolve_results_output_path,
    run_leadership_walkthrough,
    save_leadership_results,
)
from intake_logic import ServiceNowApiClient
from jira_integration import JiraIssueCreator


@pytest.mark.asyncio
async def test_leadership_walkthrough_runs_both_scenarios():
    """GIVEN leadership walkthrough WHEN executed THEN both scenarios complete with Jira IDs."""
    leadership_summary = await run_leadership_walkthrough()
    scenario_summaries = leadership_summary["scenarios"]

    assert len(scenario_summaries) == 2
    assert scenario_summaries[0]["scenario_name"] == "ready_path"
    assert scenario_summaries[0]["jira_issue_id"] is not None
    assert scenario_summaries[1]["scenario_name"] == "not_ready_then_resume_path"
    assert scenario_summaries[1]["jira_issue_id"] is not None
    assert scenario_summaries[1]["question_count"] > 0


def test_leadership_walkthrough_results_are_persisted(tmp_path: Path):
    """GIVEN walkthrough summary WHEN saved THEN JSON result file is created for demo evidence."""
    output_file_path = tmp_path / "leadership_demo_results.json"
    leadership_summary = {
        "generated_timestamp": "2026-01-01T00:00:00+00:00",
        "scenarios": [{"scenario_name": "ready_path"}],
        "observability_provider": "logging",
    }

    save_leadership_results(leadership_summary=leadership_summary, output_file_path=output_file_path)

    assert output_file_path.exists()
    assert "\"ready_path\"" in output_file_path.read_text(encoding="utf-8")


def test_resolve_results_output_path_prefers_checkpoint_directory(monkeypatch, tmp_path: Path):
    """Configured checkpoint directory should be used for persisted walkthrough evidence."""
    checkpoint_directory_path = tmp_path / "checkpoints"
    monkeypatch.setenv("HITL_CHECKPOINTS_DIR", str(checkpoint_directory_path))

    resolved_output_path = resolve_results_output_path()

    assert resolved_output_path == checkpoint_directory_path / "leadership_demo_results.json"


@pytest.mark.asyncio
async def test_leadership_walkthrough_real_mode_uses_service_now_and_jira(monkeypatch):
    """GIVEN real mode WHEN executed THEN ServiceNow and Jira live hooks are invoked."""
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net")
    monkeypatch.setenv("JIRA_USERNAME", "jira-user")
    monkeypatch.setenv("JIRA_API_TOKEN", "jira-token")
    monkeypatch.setenv("JIRA_PROJECT_KEY", "SBRO")
    monkeypatch.setenv("SERVICE_NOW_INSTANCE_URL", "https://example.service-now.com")
    monkeypatch.setenv("SERVICE_NOW_USERNAME", "service-now-user")
    monkeypatch.setenv("SERVICE_NOW_PASSWORD", "service-now-password")
    monkeypatch.setenv(REAL_MODE_ENV_NAME, "1")

    live_ticket_payloads = [
        {
            "sys_id": "live-ready-1",
            "number": "INC900001",
            "short_description": "Live ready ticket",
            "description": (
                "Business value: reduce escalation volume. "
                "As a support specialist, I need a live-ready case. "
                "Acceptance criteria: 1) ready path works; 2) Jira issue is created. "
                "System constraints: depends on live API with rate limit 10 per minute."
            ),
            "priority": "2",
            "category": "integration",
            "caller_id": {"display_value": "Maya Patel"},
            "u_requester_role": "Support Specialist",
        },
        {
            "sys_id": "live-not-ready-1",
            "number": "INC900002",
            "short_description": "Live incomplete ticket",
            "description": "Business value: reduce payment delays. As a finance analyst, I need clearer requirements.",
            "priority": "3",
            "category": "finance",
            "caller_id": {"display_value": "Jordan Lee"},
            "u_requester_role": "Finance Analyst",
        },
    ]

    raw_ticket_by_identifier = {ticket_payload["number"]: ticket_payload for ticket_payload in live_ticket_payloads}

    monkeypatch.setattr(
        ServiceNowApiClient,
        "fetch_recent_tickets",
        lambda self, limit=10, query="active=true": live_ticket_payloads,
    )
    monkeypatch.setattr(
        ServiceNowApiClient,
        "fetch_ticket",
        lambda self, ticket_identifier: raw_ticket_by_identifier[ticket_identifier],
    )
    monkeypatch.setattr(
        JiraIssueCreator,
        "create_issue_from_workflow",
        lambda self, jira_content, normalized_ticket, project_key: {
            "jira_issue_id": f"{project_key}-123",
            "jira_issue_url": f"https://example.atlassian.net/browse/{project_key}-123",
            "mapped_fields": {"project": {"key": project_key}},
            "raw_response": {"id": "123"},
        },
    )

    leadership_summary = await run_leadership_walkthrough(use_real_services=True)
    scenario_summaries = leadership_summary["scenarios"]

    assert scenario_summaries[0]["jira_issue_id"] == "SBRO-123"
    assert scenario_summaries[1]["jira_issue_id"] == "SBRO-123"


def test_walkthrough_mode_auto_selects_real_when_bootstrap_ready():
    """GIVEN auto mode WHEN bootstrap reports readiness THEN real mode is selected."""
    selected_mode, bootstrap_summary = _resolve_walkthrough_mode(
        requested_mode="auto",
        bootstrap_environment=lambda: {"can_use_live_integrations": True, "missing_required_runtime_items": []},
    )

    assert selected_mode == "real"
    assert bootstrap_summary["can_use_live_integrations"] is True


def test_walkthrough_mode_auto_falls_back_to_demo_when_not_ready():
    """GIVEN auto mode WHEN bootstrap reports missing requirements THEN demo mode is selected."""
    selected_mode, bootstrap_summary = _resolve_walkthrough_mode(
        requested_mode="auto",
        bootstrap_environment=lambda: {
            "can_use_live_integrations": False,
            "missing_required_runtime_items": ["JIRA_BASE_URL"],
        },
    )

    assert selected_mode == "demo"
    assert bootstrap_summary["missing_required_runtime_items"] == ["JIRA_BASE_URL"]


def test_walkthrough_mode_real_fails_when_bootstrap_not_ready():
    """GIVEN real mode WHEN bootstrap reports missing requirements THEN clear error is raised."""
    with pytest.raises(ValueError, match="Missing: JIRA_BASE_URL"):
        _resolve_walkthrough_mode(
            requested_mode="real",
            bootstrap_environment=lambda: {
                "can_use_live_integrations": False,
                "missing_required_runtime_items": ["JIRA_BASE_URL"],
            },
        )


def test_walkthrough_mode_real_surfaces_mcp_block_reason():
    """GIVEN real mode in MCP configuration WHEN bootstrap blocks live use THEN MCP capability error is raised."""
    with pytest.raises(ValueError, match="MCP mode is selected"):
        _resolve_walkthrough_mode(
            requested_mode="real",
            bootstrap_environment=lambda: {
                "can_use_live_integrations": False,
                "missing_required_runtime_items": [],
                "mcp_mode_warning": (
                    "MCP mode is selected, but the repo-owned Jira and ServiceNow MCP runtime files are not available."
                ),
            },
        )


@pytest.mark.asyncio
async def test_leadership_walkthrough_real_mode_enforces_bootstrap_when_called_directly(monkeypatch):
    """GIVEN real walkthrough is called directly WHEN MCP mode is blocked THEN the function fails before live ticket reads."""
    monkeypatch.setattr(
        "demo_leadership_walkthrough.ensure_live_integration_environment",
        lambda: {
            "can_use_live_integrations": False,
            "missing_required_runtime_items": [],
            "mcp_mode_warning": (
                "MCP mode is selected, but the repo-owned Jira and ServiceNow MCP runtime files are not available."
            ),
        },
    )

    with pytest.raises(ValueError, match="MCP mode is selected"):
        await run_leadership_walkthrough(use_real_services=True)
