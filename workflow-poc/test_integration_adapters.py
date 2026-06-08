"""
Tests for integration adapter mode selection and local MCP routing.
"""

from __future__ import annotations

import os
from typing import Any

import pytest

from integration_adapters import (
    IntegrationMode,
    IntegrationModeError,
    JiraIntegrationAdapter,
    LocalSubprocessMcpToolInvoker,
    McpJiraAdapter,
    McpServiceNowAdapter,
    McpServiceNowRecordClient,
    RestJiraAdapter,
    RestServiceNowAdapter,
    ServiceNowIntegrationAdapter,
    create_service_now_record_client,
    resolve_integration_mode,
    unwrap_mcp_result_payload,
)


class StubMcpToolInvoker:
    """Return deterministic MCP tool responses while recording each invocation."""

    def __init__(self, response_by_tool: dict[str, Any]):
        self.response_by_tool = response_by_tool
        self.calls: list[dict[str, Any]] = []

    def call_tool(self, server_name: str, tool_name: str, tool_arguments: dict[str, Any] | None = None) -> Any:
        tool_identifier = f"{server_name}.{tool_name}"
        self.calls.append(
            {
                "server_name": server_name,
                "tool_name": tool_name,
                "tool_arguments": tool_arguments,
            }
        )
        return self.response_by_tool[tool_identifier]


def test_resolve_integration_mode_defaults_to_rest_when_not_set():
    """GIVEN no INTEGRATION_MODE environment variable WHEN resolved THEN REST mode is selected."""
    original_integration_mode = os.getenv("INTEGRATION_MODE")
    try:
        if "INTEGRATION_MODE" in os.environ:
            del os.environ["INTEGRATION_MODE"]
        resolved_mode = resolve_integration_mode()
        assert resolved_mode == IntegrationMode.REST
    finally:
        if original_integration_mode is not None:
            os.environ["INTEGRATION_MODE"] = original_integration_mode


def test_resolve_integration_mode_selects_mcp_when_set():
    """GIVEN INTEGRATION_MODE=mcp WHEN resolved THEN MCP mode is selected."""
    original_integration_mode = os.getenv("INTEGRATION_MODE")
    try:
        os.environ["INTEGRATION_MODE"] = "mcp"
        resolved_mode = resolve_integration_mode()
        assert resolved_mode == IntegrationMode.MCP
    finally:
        if original_integration_mode is not None:
            os.environ["INTEGRATION_MODE"] = original_integration_mode
        elif "INTEGRATION_MODE" in os.environ:
            del os.environ["INTEGRATION_MODE"]


def test_resolve_integration_mode_normalizes_case():
    """GIVEN INTEGRATION_MODE with mixed case WHEN resolved THEN mode is normalized."""
    original_integration_mode = os.getenv("INTEGRATION_MODE")
    try:
        os.environ["INTEGRATION_MODE"] = "REST"
        assert resolve_integration_mode() == IntegrationMode.REST

        os.environ["INTEGRATION_MODE"] = "McP"
        assert resolve_integration_mode() == IntegrationMode.MCP
    finally:
        if original_integration_mode is not None:
            os.environ["INTEGRATION_MODE"] = original_integration_mode
        elif "INTEGRATION_MODE" in os.environ:
            del os.environ["INTEGRATION_MODE"]


def test_resolve_integration_mode_rejects_invalid_mode():
    """GIVEN invalid INTEGRATION_MODE value WHEN resolved THEN IntegrationModeError is raised."""
    original_integration_mode = os.getenv("INTEGRATION_MODE")
    try:
        os.environ["INTEGRATION_MODE"] = "graphql"
        with pytest.raises(IntegrationModeError, match="Unsupported integration mode"):
            resolve_integration_mode()
    finally:
        if original_integration_mode is not None:
            os.environ["INTEGRATION_MODE"] = original_integration_mode
        elif "INTEGRATION_MODE" in os.environ:
            del os.environ["INTEGRATION_MODE"]


def test_rest_jira_adapter_delegates_to_jira_api_client():
    """GIVEN REST mode WHEN Jira adapter creates issue THEN JiraApiClient is used."""
    from jira_integration import JiraFieldMapper

    class StubJiraApiClient:
        def __init__(self):
            self.base_url = "https://test.atlassian.net"
            self.create_issue_called_with: dict | None = None

        def create_issue(self, issue_fields: dict) -> dict:
            self.create_issue_called_with = issue_fields
            return {"id": "10001", "key": "TEST-1"}

    stub_client = StubJiraApiClient()
    adapter = RestJiraAdapter(api_client=stub_client, field_mapper=JiraFieldMapper(), default_project_key="TEST")
    jira_content = {"summary": "Test story", "markdown_body": "# Test"}
    normalized_ticket = {"category": "test", "priority": "Medium"}

    result = adapter.create_issue_from_workflow(jira_content, normalized_ticket)

    assert result["jira_issue_id"] == "TEST-1"
    assert result["jira_issue_url"] == "https://test.atlassian.net/browse/TEST-1"
    assert stub_client.create_issue_called_with is not None


def test_mcp_jira_adapter_routes_issue_creation_through_local_tool_invoker():
    """GIVEN MCP mode WHEN Jira adapter creates an issue THEN the local Jira MCP tool is called."""
    stub_tool_invoker = StubMcpToolInvoker(
        {
            "jira.jira_create_issue": {
                "issue_key": "SBRO-321",
                "issue_id": "321",
                "issue_url": "https://example.atlassian.net/browse/SBRO-321",
            }
        }
    )
    adapter = McpJiraAdapter(tool_invoker=stub_tool_invoker, default_project_key="SBRO")

    result = adapter.create_issue_from_workflow(
        {
            "summary": "Test story",
            "markdown_body": "# Test",
            "acceptance_criteria": ["Service retries complete within five minutes."],
        },
        {"category": "test", "priority": "Medium"},
    )

    assert result["jira_issue_id"] == "SBRO-321"
    assert result["jira_issue_url"] == "https://example.atlassian.net/browse/SBRO-321"
    assert stub_tool_invoker.calls[0]["server_name"] == "jira"
    assert stub_tool_invoker.calls[0]["tool_name"] == "jira_create_issue"
    custom_fields = stub_tool_invoker.calls[0]["tool_arguments"]["custom_fields"]
    assert "customfield_10137" in custom_fields


def test_mcp_jira_adapter_routes_transition_through_local_tool_invoker():
    """GIVEN MCP mode WHEN the Jira adapter transitions an issue THEN the jira_transition_issue
    MCP tool is called with the issue key and transition name (A2)."""
    stub_tool_invoker = StubMcpToolInvoker(
        {"jira.jira_transition_issue": {"status": "transitioned"}}
    )
    adapter = McpJiraAdapter(tool_invoker=stub_tool_invoker, default_project_key="SBRO")

    adapter.transition_issue("SBRO-321", "In Review")

    assert stub_tool_invoker.calls[0]["server_name"] == "jira"
    assert stub_tool_invoker.calls[0]["tool_name"] == "jira_transition_issue"
    assert stub_tool_invoker.calls[0]["tool_arguments"] == {
        "issue_key": "SBRO-321",
        "transition_name": "In Review",
    }


def test_rest_servicenow_adapter_delegates_to_api_client():
    """GIVEN REST mode WHEN ServiceNow adapter fetches ticket THEN ServiceNowApiClient is used."""
    from intake_logic import TicketContentNormalizer

    class StubServiceNowApiClient:
        def fetch_ticket(self, ticket_identifier: str) -> dict[str, Any]:
            return {
                "number": ticket_identifier,
                "short_description": "Test ticket",
                "description": "Test description",
                "priority": "2",
            }

    stub_client = StubServiceNowApiClient()
    adapter = RestServiceNowAdapter(api_client=stub_client, normalizer=TicketContentNormalizer())

    result = adapter.fetch_and_normalize("INC0001")

    assert result["title"] == "Test ticket"
    assert result["priority"] == "High"


def test_mcp_servicenow_adapter_routes_ticket_fetch_through_local_tool_invoker():
    """GIVEN MCP mode WHEN ServiceNow adapter fetches a ticket THEN the local ServiceNow MCP tool is called."""
    stub_tool_invoker = StubMcpToolInvoker(
        {
            "servicenow.servicenow_fetch_ticket": {
                "raw_ticket_payload": {"number": "INC0001"},
                "normalized_ticket_payload": {"title": "Test ticket", "description": "Test description"},
            }
        }
    )
    adapter = McpServiceNowAdapter(tool_invoker=stub_tool_invoker)

    result = adapter.fetch_and_normalize("INC0001")

    assert result["title"] == "Test ticket"
    assert stub_tool_invoker.calls[0]["server_name"] == "servicenow"
    assert stub_tool_invoker.calls[0]["tool_name"] == "servicenow_fetch_ticket"


def test_jira_integration_adapter_factory_creates_rest_adapter():
    """GIVEN REST mode WHEN JiraIntegrationAdapter created THEN RestJiraAdapter is returned."""
    original_integration_mode = os.getenv("INTEGRATION_MODE")
    try:
        os.environ["INTEGRATION_MODE"] = "rest"
        adapter = JiraIntegrationAdapter.create()
        assert isinstance(adapter, RestJiraAdapter)
    finally:
        if original_integration_mode is not None:
            os.environ["INTEGRATION_MODE"] = original_integration_mode
        elif "INTEGRATION_MODE" in os.environ:
            del os.environ["INTEGRATION_MODE"]


def test_jira_integration_adapter_factory_creates_mcp_adapter():
    """GIVEN MCP mode WHEN JiraIntegrationAdapter created THEN McpJiraAdapter is returned."""
    original_integration_mode = os.getenv("INTEGRATION_MODE")
    try:
        os.environ["INTEGRATION_MODE"] = "mcp"
        adapter = JiraIntegrationAdapter.create()
        assert isinstance(adapter, McpJiraAdapter)
    finally:
        if original_integration_mode is not None:
            os.environ["INTEGRATION_MODE"] = original_integration_mode
        elif "INTEGRATION_MODE" in os.environ:
            del os.environ["INTEGRATION_MODE"]


def test_servicenow_integration_adapter_factory_creates_rest_adapter():
    """GIVEN REST mode WHEN ServiceNowIntegrationAdapter created THEN RestServiceNowAdapter is returned."""
    original_integration_mode = os.getenv("INTEGRATION_MODE")
    try:
        os.environ["INTEGRATION_MODE"] = "rest"
        adapter = ServiceNowIntegrationAdapter.create()
        assert isinstance(adapter, RestServiceNowAdapter)
    finally:
        if original_integration_mode is not None:
            os.environ["INTEGRATION_MODE"] = original_integration_mode
        elif "INTEGRATION_MODE" in os.environ:
            del os.environ["INTEGRATION_MODE"]


def test_servicenow_integration_adapter_factory_creates_mcp_adapter():
    """GIVEN MCP mode WHEN ServiceNowIntegrationAdapter created THEN McpServiceNowAdapter is returned."""
    original_integration_mode = os.getenv("INTEGRATION_MODE")
    try:
        os.environ["INTEGRATION_MODE"] = "mcp"
        adapter = ServiceNowIntegrationAdapter.create()
        assert isinstance(adapter, McpServiceNowAdapter)
    finally:
        if original_integration_mode is not None:
            os.environ["INTEGRATION_MODE"] = original_integration_mode
        elif "INTEGRATION_MODE" in os.environ:
            del os.environ["INTEGRATION_MODE"]


def test_create_service_now_record_client_returns_mcp_proxy_in_mcp_mode():
    """GIVEN MCP mode WHEN runtime ServiceNow client is created THEN the MCP proxy is returned."""
    original_integration_mode = os.getenv("INTEGRATION_MODE")
    try:
        os.environ["INTEGRATION_MODE"] = "mcp"
        service_now_client = create_service_now_record_client(
            tool_invoker=StubMcpToolInvoker({"servicenow.servicenow_fetch_recent_tickets": []})
        )
        assert isinstance(service_now_client, McpServiceNowRecordClient)
    finally:
        if original_integration_mode is not None:
            os.environ["INTEGRATION_MODE"] = original_integration_mode
        elif "INTEGRATION_MODE" in os.environ:
            del os.environ["INTEGRATION_MODE"]


def test_mcp_service_now_record_client_routes_recent_fetch_and_patch():
    """GIVEN the MCP ServiceNow record client WHEN recent tickets and updates are requested THEN MCP tools are used."""
    stub_tool_invoker = StubMcpToolInvoker(
        {
            "servicenow.servicenow_fetch_recent_tickets": {"result": [{"number": "INC0001"}]},
            "servicenow.servicenow_patch_ticket_record": {"result": "updated", "status": "ok"},
        }
    )
    service_now_client = McpServiceNowRecordClient(tool_invoker=stub_tool_invoker)

    recent_ticket_payloads = service_now_client.fetch_recent_tickets()
    patch_response = service_now_client.patch_ticket_record("record-1", {"state": "2"})

    assert recent_ticket_payloads == [{"number": "INC0001"}]
    assert patch_response == {"result": "updated", "status": "ok"}
    assert [call["tool_name"] for call in stub_tool_invoker.calls] == [
        "servicenow_fetch_recent_tickets",
        "servicenow_patch_ticket_record",
    ]


def test_unwrap_mcp_result_payload_returns_bare_result_value():
    """GIVEN a FastMCP result envelope WHEN unwrapped THEN the inner result is returned."""
    assert unwrap_mcp_result_payload({"result": ["INC0001"]}) == ["INC0001"]


def test_local_subprocess_mcp_tool_invoker_raises_clear_error_for_non_json_output(monkeypatch, tmp_path):
    """GIVEN a malformed MCP runner response WHEN decoded THEN a clear IntegrationModeError is raised."""

    class StubCompletedProcess:
        returncode = 0
        stdout = "not-json"
        stderr = ""

    monkeypatch.setattr("integration_adapters.subprocess.run", lambda *args, **kwargs: StubCompletedProcess())

    tool_invoker = LocalSubprocessMcpToolInvoker(runner_script_path=tmp_path / "mcp_tool_runner.py")
    with pytest.raises(IntegrationModeError, match="returned non-JSON output"):
        tool_invoker.call_tool("jira", "jira_create_issue", {"summary": "Test"})


def test_rest_jira_adapter_add_comment_delegates_to_api_client():
    """GIVEN REST mode WHEN add_comment is called THEN JiraApiClient.add_comment is invoked."""
    from jira_integration import JiraFieldMapper

    calls: list[tuple[str, str]] = []

    class StubJiraApiClient:
        base_url = "https://test.atlassian.net"

        def add_comment(self, issue_key: str, comment_body: str) -> None:
            calls.append((issue_key, comment_body))

    adapter = RestJiraAdapter(api_client=StubJiraApiClient(), field_mapper=JiraFieldMapper())
    adapter.add_comment("TEST-1", "Pipeline progressing.")

    assert calls == [("TEST-1", "Pipeline progressing.")]


def test_rest_jira_adapter_add_remote_link_delegates_to_api_client():
    """GIVEN REST mode WHEN add_remote_link is called THEN JiraApiClient.add_remote_link is invoked."""
    from jira_integration import JiraFieldMapper

    calls: list[tuple[str, str, str]] = []

    class StubJiraApiClient:
        base_url = "https://test.atlassian.net"

        def add_remote_link(self, issue_key: str, link_url: str, link_title: str) -> None:
            calls.append((issue_key, link_url, link_title))

    adapter = RestJiraAdapter(api_client=StubJiraApiClient(), field_mapper=JiraFieldMapper())
    adapter.add_remote_link("TEST-1", "https://snow.example.com/INC001", "ServiceNow INC001")

    assert calls == [("TEST-1", "https://snow.example.com/INC001", "ServiceNow INC001")]


def test_rest_jira_adapter_get_remote_links_delegates_to_api_client():
    """GIVEN REST mode WHEN get_remote_links is called THEN JiraApiClient.get_remote_links is invoked."""
    from jira_integration import JiraFieldMapper

    class StubJiraApiClient:
        base_url = "https://test.atlassian.net"

        def get_remote_links(self, issue_key: str) -> list:
            return [{"id": 1, "object": {"url": "https://snow.example.com/INC001", "title": "INC001"}}]

    adapter = RestJiraAdapter(api_client=StubJiraApiClient(), field_mapper=JiraFieldMapper())
    links = adapter.get_remote_links("TEST-1")

    assert len(links) == 1
    assert links[0]["object"]["title"] == "INC001"


def test_mcp_jira_adapter_add_comment_routes_through_tool_invoker():
    """GIVEN MCP mode WHEN add_comment is called THEN jira_add_comment MCP tool is invoked."""
    stub_tool_invoker = StubMcpToolInvoker(
        {"jira.jira_add_comment": {"issue_key": "SBRO-1", "status": "commented"}}
    )
    adapter = McpJiraAdapter(tool_invoker=stub_tool_invoker, default_project_key="SBRO")

    adapter.add_comment("SBRO-1", "Deployed to staging.")

    assert stub_tool_invoker.calls[0]["tool_name"] == "jira_add_comment"
    assert stub_tool_invoker.calls[0]["tool_arguments"] == {
        "issue_key": "SBRO-1",
        "comment_body": "Deployed to staging.",
    }


def test_mcp_jira_adapter_add_remote_link_routes_through_tool_invoker():
    """GIVEN MCP mode WHEN add_remote_link is called THEN jira_add_remote_link MCP tool is invoked."""
    stub_tool_invoker = StubMcpToolInvoker(
        {"jira.jira_add_remote_link": {"issue_key": "SBRO-1", "link_url": "https://snow.example.com/INC001", "status": "linked"}}
    )
    adapter = McpJiraAdapter(tool_invoker=stub_tool_invoker, default_project_key="SBRO")

    adapter.add_remote_link("SBRO-1", "https://snow.example.com/INC001", "ServiceNow INC001")

    assert stub_tool_invoker.calls[0]["tool_name"] == "jira_add_remote_link"
    assert stub_tool_invoker.calls[0]["tool_arguments"] == {
        "issue_key": "SBRO-1",
        "link_url": "https://snow.example.com/INC001",
        "link_title": "ServiceNow INC001",
    }


def test_mcp_jira_adapter_get_remote_links_routes_through_tool_invoker():
    """GIVEN MCP mode WHEN get_remote_links is called THEN jira_get_remote_links MCP tool is invoked."""
    stub_tool_invoker = StubMcpToolInvoker(
        {"jira.jira_get_remote_links": [{"id": 1, "object": {"url": "https://snow.example.com/INC001"}}]}
    )
    adapter = McpJiraAdapter(tool_invoker=stub_tool_invoker, default_project_key="SBRO")

    links = adapter.get_remote_links("SBRO-1")

    assert stub_tool_invoker.calls[0]["tool_name"] == "jira_get_remote_links"
    assert stub_tool_invoker.calls[0]["tool_arguments"] == {"issue_key": "SBRO-1"}
    assert len(links) == 1


def test_mcp_service_now_record_client_add_comment_routes_through_tool_invoker():
    """GIVEN MCP mode WHEN add_comment is called THEN servicenow_add_comment MCP tool is invoked."""
    stub_tool_invoker = StubMcpToolInvoker(
        {"servicenow.servicenow_add_comment": {"ticket_record_identifier": "record-1", "status": "commented"}}
    )
    client = McpServiceNowRecordClient(tool_invoker=stub_tool_invoker)

    client.add_comment("record-1", "Jira SBRO-10 moved to In Progress.")

    assert stub_tool_invoker.calls[0]["server_name"] == "servicenow"
    assert stub_tool_invoker.calls[0]["tool_name"] == "servicenow_add_comment"
    assert stub_tool_invoker.calls[0]["tool_arguments"] == {
        "ticket_record_identifier": "record-1",
        "comment_text": "Jira SBRO-10 moved to In Progress.",
    }


def test_rest_jira_adapter_accepts_and_forwards_field_configs():
    """GIVEN field_configs (always passed by the workflow service) THEN the REST adapter accepts it.

    Regression for a latent bug surfaced by the live write drive: JiraAgentService called
    create_issue_from_workflow(..., field_configs=...) but the RestJiraAdapter wrapper neither
    accepted nor forwarded that argument, raising a TypeError and breaking live Jira creation.
    """
    from jira_integration import JiraFieldMapper
    from integration_adapters import RestJiraAdapter

    class StubJiraApiClient:
        def __init__(self):
            self.base_url = "https://test.atlassian.net"
            self.create_issue_called_with = None

        def create_issue(self, issue_fields):
            self.create_issue_called_with = issue_fields
            return {"id": "10002", "key": "TEST-2"}

    stub_client = StubJiraApiClient()
    adapter = RestJiraAdapter(api_client=stub_client, field_mapper=JiraFieldMapper(), default_project_key="TEST")

    # The call shape JiraAgentService uses — field_configs as a keyword — must not raise.
    result = adapter.create_issue_from_workflow(
        {"summary": "Story", "markdown_body": "# Body"},
        {"category": "test", "priority": "Medium"},
        project_key="TEST",
        field_configs=[{"field_id": "customfield_10010", "source": "acceptance_criteria"}],
    )
    assert result["jira_issue_id"] == "TEST-2"
    assert stub_client.create_issue_called_with is not None
