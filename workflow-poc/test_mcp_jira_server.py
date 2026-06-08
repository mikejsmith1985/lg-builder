"""
Tests for the repo-owned Jira MCP server.
"""

from __future__ import annotations

from mcp_jira_server import (
    build_issue_fields,
    jira_add_comment,
    jira_add_remote_link,
    jira_create_issue,
    jira_get_issue,
    jira_get_remote_links,
    jira_search_issues,
    jira_transition_issue,
)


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


def test_jira_get_issue_returns_full_payload(monkeypatch):
    """GIVEN an issue key WHEN the MCP tool fetches the issue THEN the full payload is returned."""

    class StubJiraApiClient:
        def get_issue(self, issue_id: str) -> dict:
            return {"id": "10001", "key": issue_id, "fields": {"status": {"name": "In Progress"}}}

    monkeypatch.setattr("mcp_jira_server.create_jira_api_client", lambda: StubJiraApiClient())

    tool_response = jira_get_issue("SBRO-42")

    assert tool_response["key"] == "SBRO-42"
    assert tool_response["fields"]["status"]["name"] == "In Progress"


def test_jira_search_issues_wraps_result_under_issues_key(monkeypatch):
    """GIVEN a JQL query WHEN the MCP search tool runs THEN issues are returned under an 'issues' key."""

    class StubJiraApiClient:
        def search_issues(self, jql: str, max_results: int = 100) -> list:
            assert "assignee" in jql
            return [{"key": "SBRO-1"}, {"key": "SBRO-2"}]

    monkeypatch.setattr("mcp_jira_server.create_jira_api_client", lambda: StubJiraApiClient())

    tool_response = jira_search_issues(jql='assignee = "user@example.com"', max_results=50)

    assert "issues" in tool_response
    assert len(tool_response["issues"]) == 2
    assert tool_response["issues"][0]["key"] == "SBRO-1"


def test_jira_add_comment_delegates_to_client(monkeypatch):
    """GIVEN a comment body WHEN the MCP tool posts it THEN the client add_comment is called."""
    calls: list[tuple[str, str]] = []

    class StubJiraApiClient:
        def add_comment(self, issue_key: str, comment_body: str) -> None:
            calls.append((issue_key, comment_body))

    monkeypatch.setattr("mcp_jira_server.create_jira_api_client", lambda: StubJiraApiClient())

    tool_response = jira_add_comment("SBRO-10", "Build passed validation.")

    assert calls == [("SBRO-10", "Build passed validation.")]
    assert tool_response["issue_key"] == "SBRO-10"
    assert tool_response["status"] == "commented"


def test_jira_add_remote_link_delegates_to_client(monkeypatch):
    """GIVEN a link URL and title WHEN the MCP tool attaches it THEN the client add_remote_link is called."""
    calls: list[tuple[str, str, str]] = []

    class StubJiraApiClient:
        def add_remote_link(self, issue_key: str, link_url: str, link_title: str) -> None:
            calls.append((issue_key, link_url, link_title))

    monkeypatch.setattr("mcp_jira_server.create_jira_api_client", lambda: StubJiraApiClient())

    tool_response = jira_add_remote_link("SBRO-10", "https://snow.example.com/INC001", "ServiceNow INC001")

    assert calls == [("SBRO-10", "https://snow.example.com/INC001", "ServiceNow INC001")]
    assert tool_response["issue_key"] == "SBRO-10"
    assert tool_response["link_url"] == "https://snow.example.com/INC001"
    assert tool_response["status"] == "linked"


def test_jira_get_remote_links_returns_list(monkeypatch):
    """GIVEN remote links on a Jira issue WHEN the MCP tool fetches them THEN the list is returned."""

    class StubJiraApiClient:
        def get_remote_links(self, issue_key: str) -> list:
            return [{"id": 1, "object": {"url": "https://snow.example.com/INC001", "title": "ServiceNow INC001"}}]

    monkeypatch.setattr("mcp_jira_server.create_jira_api_client", lambda: StubJiraApiClient())

    tool_response = jira_get_remote_links("SBRO-10")

    assert isinstance(tool_response, list)
    assert len(tool_response) == 1
    assert tool_response[0]["object"]["title"] == "ServiceNow INC001"
