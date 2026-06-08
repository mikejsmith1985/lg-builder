"""
Expose the workflow's Jira operations through a local MCP server process.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from jira_integration import JiraApiClient


mcp = FastMCP("DBAI Jira MCP Server", json_response=True)


def create_jira_api_client() -> JiraApiClient:
    """Create the REST-backed Jira client used behind the MCP boundary."""
    return JiraApiClient()


def build_issue_fields(
    project_key: str,
    issuetype_name: str,
    summary: str,
    description: str | None = None,
    priority_name: str | None = None,
    labels: list[str] | None = None,
    custom_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a Jira field payload from MCP tool inputs."""
    issue_fields = {
        "project": {"key": project_key},
        "issuetype": {"name": issuetype_name},
        "summary": summary,
    }
    if description:
        issue_fields["description"] = description
    if priority_name:
        issue_fields["priority"] = {"name": priority_name}
    if labels:
        issue_fields["labels"] = labels
    if custom_fields:
        issue_fields.update(custom_fields)
    return issue_fields


@mcp.tool()
def jira_create_issue(
    project_key: str,
    issuetype_name: str,
    summary: str,
    description: str | None = None,
    priority_name: str | None = None,
    labels: list[str] | None = None,
    custom_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a Jira issue and return the normalized workflow fields used by the POC."""
    jira_api_client = create_jira_api_client()
    issue_fields = build_issue_fields(
        project_key=project_key,
        issuetype_name=issuetype_name,
        summary=summary,
        description=description,
        priority_name=priority_name,
        labels=labels,
        custom_fields=custom_fields,
    )
    created_issue_response = jira_api_client.create_issue(issue_fields)
    issue_key = str(created_issue_response["key"])
    issue_id = str(created_issue_response["id"])
    return {
        "issue_key": issue_key,
        "issue_id": issue_id,
        "issue_url": f"{jira_api_client.base_url}/browse/{issue_key}",
        "mapped_fields": issue_fields,
        "raw_response": created_issue_response,
    }


@mcp.tool()
def jira_transition_issue(issue_key: str, transition_name: str) -> dict[str, Any]:
    """Transition a Jira issue to a new workflow status by transition name.

    The transition name is resolved case-insensitively (with a partial-match
    fallback) against the issue's available transitions, so callers can pass
    friendly names like "In Progress", "In Review", or "Done".
    """
    jira_api_client = create_jira_api_client()
    jira_api_client.transition_issue(issue_key, transition_name)
    return {
        "issue_key": issue_key,
        "transition_name": transition_name,
        "status": "transitioned",
    }


@mcp.tool()
def jira_get_issue(issue_id: str) -> dict[str, Any]:
    """Fetch a single Jira issue by key or numeric ID and return its full payload."""
    jira_api_client = create_jira_api_client()
    return jira_api_client.get_issue(issue_id)


@mcp.tool()
def jira_search_issues(
    jql: str,
    max_results: int = 100,
    fields: list[str] | None = None,
) -> dict[str, Any]:
    """Run a JQL search and return matching issues under an 'issues' key."""
    jira_api_client = create_jira_api_client()
    issues = jira_api_client.search_issues(jql=jql, max_results=max_results)
    return {"issues": issues}


@mcp.tool()
def jira_add_comment(issue_key: str, comment_body: str) -> dict[str, Any]:
    """Post a visible comment to a Jira issue."""
    jira_api_client = create_jira_api_client()
    jira_api_client.add_comment(issue_key, comment_body)
    return {"issue_key": issue_key, "status": "commented"}


@mcp.tool()
def jira_add_remote_link(issue_key: str, link_url: str, link_title: str) -> dict[str, Any]:
    """Attach a remote web link to a Jira issue (e.g. a ServiceNow back-reference)."""
    jira_api_client = create_jira_api_client()
    jira_api_client.add_remote_link(issue_key, link_url, link_title)
    return {"issue_key": issue_key, "link_url": link_url, "status": "linked"}


@mcp.tool()
def jira_get_remote_links(issue_key: str) -> list[dict[str, Any]]:
    """Return all remote links attached to a Jira issue (e.g. linked GitHub PRs)."""
    jira_api_client = create_jira_api_client()
    return jira_api_client.get_remote_links(issue_key)


if __name__ == "__main__":
    mcp.run(transport="stdio")
