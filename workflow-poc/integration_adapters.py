"""
Integration adapter boundary for REST vs MCP mode selection.

This module provides a clean seam between workflow logic and external integrations,
enabling runtime mode selection between REST API clients and MCP-native tooling.
"""

from __future__ import annotations

from enum import Enum
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import TYPE_CHECKING, Any, Optional, Protocol

if TYPE_CHECKING:
    from intake_logic import ServiceNowApiClient, TicketContentNormalizer
    from jira_integration import JiraApiClient, JiraFieldMapper


class IntegrationMode(str, Enum):
    """Runtime integration mode: REST uses HTTP clients, MCP uses native MCP tools."""

    REST = "rest"
    MCP = "mcp"


class IntegrationModeError(RuntimeError):
    """Raised when integration mode is unsupported or MCP implementation is unavailable."""


INTEGRATION_MODE_ENVIRONMENT_NAME = "INTEGRATION_MODE"
SUPPORTED_INTEGRATION_MODES = {"rest", "mcp"}
DEFAULT_JIRA_PROJECT_KEY = "SBRO"
DEFAULT_JIRA_ISSUE_TYPE_NAME = "Story"
SUPPORTED_MCP_SERVER_NAMES = ("jira", "servicenow")


def resolve_integration_mode() -> IntegrationMode:
    """Resolve runtime integration mode from environment, defaulting to REST for backward compatibility."""
    configured_mode_value = os.getenv(INTEGRATION_MODE_ENVIRONMENT_NAME, IntegrationMode.REST.value)
    normalized_mode_value = configured_mode_value.strip().lower()
    if normalized_mode_value not in SUPPORTED_INTEGRATION_MODES:
        raise IntegrationModeError(
            f"Unsupported integration mode '{configured_mode_value}'. "
            f"Supported modes: {', '.join(SUPPORTED_INTEGRATION_MODES)}."
        )
    return IntegrationMode(normalized_mode_value)


def ensure_rest_mode_for_direct_client(direct_client_name: str) -> None:
        """Block direct REST clients when MCP mode is selected so proof cannot silently downgrade."""
        if resolve_integration_mode() == IntegrationMode.MCP:
            raise IntegrationModeError(
                f"{direct_client_name} uses direct REST calls and cannot run when INTEGRATION_MODE=mcp. "
                "Implement or inject a real MCP adapter instead."
            )


class McpToolInvokerProtocol(Protocol):
    """Run one tool call against a selected MCP server and return the decoded JSON payload."""

    def call_tool(self, server_name: str, tool_name: str, tool_arguments: dict[str, Any] | None = None) -> Any:
        """Run one tool call against the selected MCP server."""


class LocalSubprocessMcpToolInvoker:
    """Invoke repo-owned MCP server scripts through the helper subprocess runner."""

    def __init__(
        self,
        python_executable: Optional[str] = None,
        runner_script_path: Optional[Path] = None,
    ):
        self.python_executable = python_executable or sys.executable
        self.runner_script_path = runner_script_path or Path(__file__).with_name("mcp_tool_runner.py")

    def call_tool(self, server_name: str, tool_name: str, tool_arguments: dict[str, Any] | None = None) -> Any:
        """Call one MCP tool through the helper runner and decode its JSON output."""
        if server_name not in SUPPORTED_MCP_SERVER_NAMES:
            raise IntegrationModeError(
                f"Unsupported MCP server '{server_name}'. Supported: {', '.join(SUPPORTED_MCP_SERVER_NAMES)}."
            )

        completed_process = subprocess.run(
            [
                self.python_executable,
                str(self.runner_script_path),
                "--server",
                server_name,
                "--tool",
                tool_name,
                "--arguments-json",
                json.dumps(tool_arguments or {}),
            ],
            capture_output=True,
            text=True,
            check=False,
            env=os.environ.copy(),
        )
        if completed_process.returncode != 0:
            runner_error_output = (completed_process.stderr or completed_process.stdout).strip()
            raise IntegrationModeError(
                f"MCP tool call failed for {server_name}.{tool_name}: {runner_error_output or 'unknown error'}"
            )

        try:
            return json.loads(completed_process.stdout.strip())
        except json.JSONDecodeError as json_decode_error:
            raise IntegrationModeError(
                f"MCP tool call for {server_name}.{tool_name} returned non-JSON output."
            ) from json_decode_error


def unwrap_mcp_result_payload(mcp_response: Any) -> Any:
    """Unwrap the default FastMCP `result` envelope when a tool returns a bare list or scalar."""
    if isinstance(mcp_response, dict) and set(mcp_response.keys()) == {"result"}:
        return mcp_response["result"]
    return mcp_response


def _extract_unique_assignees(issues: list[Any]) -> list[str]:
    """Extract a de-duplicated, ordered list of assignee identifiers from a Jira issue list.

    Preference order per issue: emailAddress → displayName → accountId.
    Issues with no assignee field or a null assignee are skipped.
    """
    seen: set[str] = set()
    result: list[str] = []
    for issue in issues:
        fields = issue.get("fields", {}) if isinstance(issue, dict) else {}
        assignee = fields.get("assignee") if fields else None
        if not assignee:
            continue
        identifier = (
            assignee.get("emailAddress")
            or assignee.get("displayName")
            or assignee.get("accountId")
            or ""
        )
        if identifier and identifier not in seen:
            seen.add(identifier)
            result.append(identifier)
    return result


class JiraIntegrationProtocol(Protocol):
    """Protocol defining the Jira integration contract independent of implementation."""

    def create_issue_from_workflow(
        self,
        jira_content: dict[str, Any],
        normalized_ticket: dict[str, Any],
        project_key: Optional[str] = None,
        field_configs: Optional[list] = None,
    ) -> dict[str, Any]:
        """
        Create a Jira issue from workflow output.

        Returns a dict containing:
        - jira_issue_id: str
        - jira_issue_url: str | None
        - mapped_fields: dict
        - raw_response: dict (implementation-specific)
        """
        ...

    def get_issue(self, issue_id: str) -> dict[str, Any]:
        """Fetch a single Jira issue by key or ID and return its raw response dict.

        Used by runners to retrieve actual ticket content (summary, description,
        acceptance criteria) before invoking run_workflow so the AI planning agent
        receives real context instead of an empty dict.
        """
        ...

    def search_assignees(self, jql: str, max_results: int = 100) -> list[str]:
        """Run a JQL query and return unique assignee identifiers (email → displayName → accountId).

        Issues with no assignee are skipped.  The list is de-duplicated and
        ordered by first appearance so round-robin assignment is deterministic.
        """
        ...

    def transition_issue(self, issue_key: str, transition_name: str) -> None:
        """Transition a Jira issue to a new workflow status by transition name.

        Used by the runners to auto-advance the Jira issue as the build/production
        lifecycle progresses (PR detected → In Progress, deploying → In Review,
        production complete → Done).  The name is resolved case-insensitively.
        """
        ...

    def add_comment(self, issue_key: str, comment_body: str) -> None:
        """Post a visible comment to a Jira issue so the issue narrates workflow progress."""
        ...

    def add_remote_link(self, issue_key: str, link_url: str, link_title: str) -> None:
        """Attach a remote web link to a Jira issue (e.g. ServiceNow back-reference)."""
        ...

    def get_remote_links(self, issue_key: str) -> list[dict[str, Any]]:
        """Return all remote links attached to a Jira issue (e.g. linked GitHub PRs)."""
        ...


class ServiceNowIntegrationProtocol(Protocol):
    """Protocol defining the ServiceNow integration contract independent of implementation."""

    def fetch_and_normalize(self, ticket_identifier: str) -> dict[str, Any]:
        """
        Fetch a ServiceNow ticket and normalize to internal schema.

        Returns normalized ticket dict containing:
        - title: str
        - description: str
        - priority: str
        - category: str
        - requester_name: str
        - requester_role: str
        - additional_metadata: dict
        """
        ...


class ServiceNowRecordClientProtocol(Protocol):
    """Minimal ServiceNow client shape needed by the runner and write-back integrations."""

    def fetch_ticket(self, ticket_identifier: str) -> dict[str, Any]:
        """Fetch a single raw ServiceNow record by ticket number or sys_id."""

    def fetch_recent_tickets(self, limit: int = 10, query: str = "active=true") -> list[dict[str, Any]]:
        """Fetch recent raw ServiceNow records for the polling loop."""

    def patch_ticket_record(self, ticket_record_identifier: str, field_updates: dict[str, Any]) -> dict[str, Any]:
        """Patch one ServiceNow ticket record with the provided fields."""

    def add_comment(self, ticket_record_identifier: str, comment_text: str) -> None:
        """Add a visible work-note comment to a ServiceNow record."""


class RestJiraAdapter:
    """REST-based Jira integration adapter using JiraApiClient."""

    def __init__(
        self,
        api_client: Optional["JiraApiClient"] = None,
        field_mapper: Optional["JiraFieldMapper"] = None,
        default_project_key: Optional[str] = None,
    ):
        self.api_client = api_client
        if field_mapper is None:
            from jira_integration import JiraFieldMapper

            self.field_mapper = JiraFieldMapper()
        else:
            self.field_mapper = field_mapper
        self.default_project_key = default_project_key

    def create_issue_from_workflow(
        self,
        jira_content: dict[str, Any],
        normalized_ticket: dict[str, Any],
        project_key: Optional[str] = None,
        field_configs: Optional[list] = None,
    ) -> dict[str, Any]:
        """Create Jira issue via REST API using existing JiraIssueCreator logic."""
        from jira_integration import JiraIssueCreator

        issue_creator = JiraIssueCreator(
            api_client=self.api_client,
            field_mapper=self.field_mapper,
            default_project_key=self.default_project_key,
        )
        # Forward the admin-console field configurations so custom Jira fields are populated; the
        # workflow service always passes this argument, so the adapter must accept and pass it on.
        return issue_creator.create_issue_from_workflow(
            jira_content, normalized_ticket, project_key, field_configs=field_configs
        )

    def get_issue(self, issue_id: str) -> dict[str, Any]:
        """Fetch a single Jira issue via the REST API."""
        from jira_integration import JiraApiClient

        api_client = self.api_client or JiraApiClient()
        return api_client.get_issue(issue_id)

    def search_assignees(self, jql: str, max_results: int = 100) -> list[str]:
        """Run a JQL search via the Jira REST API and return unique assignee identifiers."""
        from jira_integration import JiraApiClient

        api_client = self.api_client or JiraApiClient()
        issues = api_client.search_issues(jql=jql, max_results=max_results)
        return _extract_unique_assignees(issues)

    def transition_issue(self, issue_key: str, transition_name: str) -> None:
        """Transition a Jira issue to a new workflow status via the REST client."""
        from jira_integration import JiraApiClient

        api_client = self.api_client or JiraApiClient()
        api_client.transition_issue(issue_key, transition_name)

    def add_comment(self, issue_key: str, comment_body: str) -> None:
        """Post a visible comment to a Jira issue via the REST client."""
        from jira_integration import JiraApiClient

        api_client = self.api_client or JiraApiClient()
        api_client.add_comment(issue_key, comment_body)

    def add_remote_link(self, issue_key: str, link_url: str, link_title: str) -> None:
        """Attach a remote web link to a Jira issue via the REST client."""
        from jira_integration import JiraApiClient

        api_client = self.api_client or JiraApiClient()
        api_client.add_remote_link(issue_key, link_url, link_title)

    def get_remote_links(self, issue_key: str) -> list[dict[str, Any]]:
        """Return all remote links attached to a Jira issue via the REST client."""
        from jira_integration import JiraApiClient

        api_client = self.api_client or JiraApiClient()
        return api_client.get_remote_links(issue_key)


class McpJiraAdapter:
    """MCP-native Jira integration adapter backed by a repo-owned Jira MCP server."""

    def __init__(
        self,
        tool_invoker: Optional[McpToolInvokerProtocol] = None,
        field_mapper: Optional["JiraFieldMapper"] = None,
        default_project_key: Optional[str] = None,
        default_issue_type_name: str = DEFAULT_JIRA_ISSUE_TYPE_NAME,
    ):
        if field_mapper is None:
            from jira_integration import JiraFieldMapper

            self.field_mapper = JiraFieldMapper()
        else:
            self.field_mapper = field_mapper
        self.default_project_key = (
            default_project_key
            or os.getenv("JIRA_PROJECT_KEY")
            or os.getenv("JIRA_DEFAULT_PROJECT_KEY")
            or DEFAULT_JIRA_PROJECT_KEY
        )
        self.default_issue_type_name = default_issue_type_name
        self.tool_invoker = tool_invoker or LocalSubprocessMcpToolInvoker()

    def create_issue_from_workflow(
        self,
        jira_content: dict[str, Any],
        normalized_ticket: dict[str, Any],
        project_key: Optional[str] = None,
        field_configs: Optional[list] = None,
    ) -> dict[str, Any]:
        """Create a Jira issue by calling the repo-owned Jira MCP server.

        ``field_configs`` is accepted for contract parity with the REST adapter (the workflow service
        always passes it); the MCP path maps custom fields through its own tool payload, so it is not
        consumed here.
        """
        selected_project_key = project_key or self.default_project_key
        mapped_issue_fields = self.field_mapper.map_fields(
            jira_content=jira_content,
            normalized_ticket=normalized_ticket,
            project_key=selected_project_key,
            issue_type_name=self.default_issue_type_name,
        )
        custom_fields = {
            field_name: field_value
            for field_name, field_value in mapped_issue_fields.items()
            if field_name.startswith("customfield_")
        }
        mcp_response = self.tool_invoker.call_tool(
            server_name="jira",
            tool_name="jira_create_issue",
            tool_arguments={
                "project_key": selected_project_key,
                "issuetype_name": mapped_issue_fields["issuetype"]["name"],
                "summary": mapped_issue_fields["summary"],
                "description": mapped_issue_fields["description"],
                "priority_name": mapped_issue_fields.get("priority", {}).get("name"),
                "labels": mapped_issue_fields.get("labels"),
                "custom_fields": custom_fields or None,
            },
        )
        mcp_response = unwrap_mcp_result_payload(mcp_response)
        jira_issue_id = str(mcp_response["issue_key"])
        return {
            "jira_issue_id": jira_issue_id,
            "jira_issue_url": str(mcp_response["issue_url"]),
            "mapped_fields": mapped_issue_fields,
            "raw_response": mcp_response,
        }

    def get_issue(self, issue_id: str) -> dict[str, Any]:
        """Fetch a single Jira issue via the Jira MCP server."""
        mcp_response = self.tool_invoker.call_tool(
            server_name="jira",
            tool_name="jira_get_issue",
            tool_arguments={"issue_id": issue_id},
        )
        return unwrap_mcp_result_payload(mcp_response)

    def search_assignees(self, jql: str, max_results: int = 100) -> list[str]:
        """Run a JQL search via the Jira MCP server and return unique assignee identifiers.

        Calls the jira_search_issues tool.  The MCP server may return issues under
        an 'issues' key (Atlassian Cloud MCP shape) or directly as a list — both
        are handled so on-premises MCP server variants work without code changes.
        """
        mcp_response = self.tool_invoker.call_tool(
            server_name="jira",
            tool_name="jira_search_issues",
            tool_arguments={"jql": jql, "max_results": max_results, "fields": ["assignee"]},
        )
        mcp_response = unwrap_mcp_result_payload(mcp_response)
        if isinstance(mcp_response, list):
            issues = mcp_response
        elif isinstance(mcp_response, dict):
            issues = mcp_response.get("issues", [])
        else:
            issues = []
        return _extract_unique_assignees(issues)

    def transition_issue(self, issue_key: str, transition_name: str) -> None:
        """Transition a Jira issue via the jira_transition_issue MCP tool."""
        self.tool_invoker.call_tool(
            server_name="jira",
            tool_name="jira_transition_issue",
            tool_arguments={"issue_key": issue_key, "transition_name": transition_name},
        )

    def add_comment(self, issue_key: str, comment_body: str) -> None:
        """Post a visible comment to a Jira issue via the jira_add_comment MCP tool."""
        self.tool_invoker.call_tool(
            server_name="jira",
            tool_name="jira_add_comment",
            tool_arguments={"issue_key": issue_key, "comment_body": comment_body},
        )

    def add_remote_link(self, issue_key: str, link_url: str, link_title: str) -> None:
        """Attach a remote web link to a Jira issue via the jira_add_remote_link MCP tool."""
        self.tool_invoker.call_tool(
            server_name="jira",
            tool_name="jira_add_remote_link",
            tool_arguments={"issue_key": issue_key, "link_url": link_url, "link_title": link_title},
        )

    def get_remote_links(self, issue_key: str) -> list[dict[str, Any]]:
        """Return all remote links on a Jira issue via the jira_get_remote_links MCP tool."""
        mcp_response = self.tool_invoker.call_tool(
            server_name="jira",
            tool_name="jira_get_remote_links",
            tool_arguments={"issue_key": issue_key},
        )
        result = unwrap_mcp_result_payload(mcp_response)
        return result if isinstance(result, list) else []


class RestServiceNowAdapter:
    """REST-based ServiceNow integration adapter using ServiceNowApiClient."""

    def __init__(
        self,
        api_client: Optional["ServiceNowApiClient"] = None,
        normalizer: Optional["TicketContentNormalizer"] = None,
    ):
        self.api_client = api_client
        if normalizer is None:
            from intake_logic import TicketContentNormalizer

            self.normalizer = TicketContentNormalizer()
        else:
            self.normalizer = normalizer

    def fetch_and_normalize(self, ticket_identifier: str) -> dict[str, Any]:
        """Fetch and normalize ServiceNow ticket via REST API."""
        if self.api_client is None:
            from intake_logic import ServiceNowApiClient

            active_api_client = ServiceNowApiClient()
        else:
            active_api_client = self.api_client
        raw_ticket_payload = active_api_client.fetch_ticket(ticket_identifier)
        return self.normalizer.normalize_ticket(raw_ticket_payload)


class McpServiceNowAdapter:
    """MCP-native ServiceNow intake adapter backed by a repo-owned ServiceNow MCP server."""

    def __init__(self, tool_invoker: Optional[McpToolInvokerProtocol] = None):
        self.tool_invoker = tool_invoker or LocalSubprocessMcpToolInvoker()

    def fetch_and_normalize(self, ticket_identifier: str) -> dict[str, Any]:
        """Fetch and normalize a ServiceNow ticket through the repo-owned MCP server."""
        mcp_response = self.tool_invoker.call_tool(
            server_name="servicenow",
            tool_name="servicenow_fetch_ticket",
            tool_arguments={"ticket_identifier": ticket_identifier},
        )
        mcp_response = unwrap_mcp_result_payload(mcp_response)
        normalized_ticket_payload = mcp_response.get("normalized_ticket_payload")
        if not isinstance(normalized_ticket_payload, dict):
            raise IntegrationModeError("ServiceNow MCP response did not include normalized ticket payload.")
        return normalized_ticket_payload


class McpServiceNowRecordClient:
    """ServiceNow client proxy that uses the repo-owned MCP server for raw reads and updates."""

    def __init__(self, tool_invoker: Optional[McpToolInvokerProtocol] = None):
        self.tool_invoker = tool_invoker or LocalSubprocessMcpToolInvoker()

    def fetch_ticket(self, ticket_identifier: str) -> dict[str, Any]:
        """Fetch one raw ServiceNow record through the MCP server."""
        mcp_response = self.tool_invoker.call_tool(
            server_name="servicenow",
            tool_name="servicenow_fetch_ticket",
            tool_arguments={"ticket_identifier": ticket_identifier},
        )
        mcp_response = unwrap_mcp_result_payload(mcp_response)
        raw_ticket_payload = mcp_response.get("raw_ticket_payload")
        if not isinstance(raw_ticket_payload, dict):
            raise IntegrationModeError("ServiceNow MCP response did not include raw ticket payload.")
        return raw_ticket_payload

    def fetch_recent_tickets(self, limit: int = 10, query: str = "active=true") -> list[dict[str, Any]]:
        """Fetch recent raw ServiceNow records through the MCP server."""
        mcp_response = self.tool_invoker.call_tool(
            server_name="servicenow",
            tool_name="servicenow_fetch_recent_tickets",
            tool_arguments={"limit": limit, "query": query},
        )
        mcp_response = unwrap_mcp_result_payload(mcp_response)
        if not isinstance(mcp_response, list):
            raise IntegrationModeError("ServiceNow MCP recent ticket response must be a list.")
        return mcp_response

    def patch_ticket_record(self, ticket_record_identifier: str, field_updates: dict[str, Any]) -> dict[str, Any]:
        """Patch one ServiceNow record through the MCP server."""
        mcp_response = self.tool_invoker.call_tool(
            server_name="servicenow",
            tool_name="servicenow_patch_ticket_record",
            tool_arguments={
                "ticket_record_identifier": ticket_record_identifier,
                "field_updates": field_updates,
            },
        )
        mcp_response = unwrap_mcp_result_payload(mcp_response)
        if not isinstance(mcp_response, dict):
            raise IntegrationModeError("ServiceNow MCP patch response must be a JSON object.")
        return mcp_response

    def add_comment(self, ticket_record_identifier: str, comment_text: str) -> None:
        """Add a work-note comment to a ServiceNow record through the MCP server."""
        self.tool_invoker.call_tool(
            server_name="servicenow",
            tool_name="servicenow_add_comment",
            tool_arguments={
                "ticket_record_identifier": ticket_record_identifier,
                "comment_text": comment_text,
            },
        )


def create_service_now_record_client(
    api_client: Optional["ServiceNowApiClient"] = None,
    tool_invoker: Optional[McpToolInvokerProtocol] = None,
) -> ServiceNowRecordClientProtocol:
    """Create a ServiceNow record client for the configured integration mode."""
    if api_client is not None:
        return api_client
    integration_mode = resolve_integration_mode()
    if integration_mode == IntegrationMode.REST:
        from intake_logic import ServiceNowApiClient

        return ServiceNowApiClient()
    if integration_mode == IntegrationMode.MCP:
        return McpServiceNowRecordClient(tool_invoker=tool_invoker)
    raise IntegrationModeError(f"Unsupported integration mode: {integration_mode}")


class JiraIntegrationAdapter:
    """Factory for creating Jira adapters based on runtime integration mode."""

    @staticmethod
    def create(
        api_client: Optional[JiraApiClient] = None,
        field_mapper: Optional[JiraFieldMapper] = None,
        default_project_key: Optional[str] = None,
        tool_invoker: Optional[McpToolInvokerProtocol] = None,
    ) -> JiraIntegrationProtocol:
        """Create Jira adapter for the configured integration mode."""
        integration_mode = resolve_integration_mode()
        if integration_mode == IntegrationMode.REST:
            return RestJiraAdapter(
                api_client=api_client,
                field_mapper=field_mapper,
                default_project_key=default_project_key,
            )
        if integration_mode == IntegrationMode.MCP:
            return McpJiraAdapter(
                tool_invoker=tool_invoker,
                field_mapper=field_mapper,
                default_project_key=default_project_key,
            )
        raise IntegrationModeError(f"Unsupported integration mode: {integration_mode}")


class ServiceNowIntegrationAdapter:
    """Factory for creating ServiceNow adapters based on runtime integration mode."""

    @staticmethod
    def create(
        api_client: Optional[ServiceNowApiClient] = None,
        normalizer: Optional[TicketContentNormalizer] = None,
        tool_invoker: Optional[McpToolInvokerProtocol] = None,
    ) -> ServiceNowIntegrationProtocol:
        """Create ServiceNow adapter for the configured integration mode."""
        integration_mode = resolve_integration_mode()
        if integration_mode == IntegrationMode.REST:
            return RestServiceNowAdapter(api_client=api_client, normalizer=normalizer)
        if integration_mode == IntegrationMode.MCP:
            return McpServiceNowAdapter(tool_invoker=tool_invoker)
        raise IntegrationModeError(f"Unsupported integration mode: {integration_mode}")
