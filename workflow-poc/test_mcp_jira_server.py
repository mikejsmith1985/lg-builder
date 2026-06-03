"""
Tests for the repo-owned Jira MCP server.
"""

from __future__ import annotations

from mcp_jira_server import build_issue_fields, jira_create_issue, jira_transition_issue


def test_build_issue_fields_includes_optional_fields():
    """GIVEN optional values WHEN Jira fields are built THEN they are included in the payload."""
    issue_fields = build_issue_fields(
        project_key="SBRO",
        issuetype_name="Story",
        summary="Test summary",
        description="Test description",
        priority_name="High",
        labels=["dbai", "mcp"],
        custom_fields={"customfield_12345": "value"},
    )

    assert issue_fields["project"]["key"] == "SBRO"
    assert issue_fields["issuetype"]["name"] == "Story"
    assert issue_fields["priority"]["name"] == "High"
    assert issue_fields["labels"] == ["dbai", "mcp"]
    assert issue_fields["customfield_12345"] == "value"


def test_jira_create_issue_returns_normalized_workflow_payload(monkeypatch):
    """GIVEN a created Jira issue WHEN the MCP tool runs THEN workflow-friendly fields are returned."""

    class StubJiraApiClient:
        base_url = "https://example.atlassian.net"

        def create_issue(self, issue_fields):
            assert issue_fields["summary"] == "Test summary"
            return {"id": "123", "key": "SBRO-123"}

    monkeypatch.setattr("mcp_jira_server.create_jira_api_client", lambda: StubJiraApiClient())

    tool_response = jira_create_issue(
        project_key="SBRO",
        issuetype_name="Story",
        summary="Test summary",
        description="Test description",
    )

    assert tool_response["issue_key"] == "SBRO-123"
    assert tool_response["issue_url"] == "https://example.atlassian.net/browse/SBRO-123"


def test_jira_transition_issue_delegates_to_client(monkeypatch):
    """GIVEN a transition name WHEN the MCP tool runs THEN the client is asked to transition (A2)."""
    calls: list[tuple[str, str]] = []

    class StubJiraApiClient:
        def transition_issue(self, issue_key, transition_name):
            calls.append((issue_key, transition_name))

    monkeypatch.setattr("mcp_jira_server.create_jira_api_client", lambda: StubJiraApiClient())

    tool_response = jira_transition_issue(issue_key="SBRO-123", transition_name="In Progress")

    assert calls == [("SBRO-123", "In Progress")]
    assert tool_response["status"] == "transitioned"
    assert tool_response["issue_key"] == "SBRO-123"
    assert tool_response["transition_name"] == "In Progress"
