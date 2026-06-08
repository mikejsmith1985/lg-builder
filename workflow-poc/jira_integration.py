"""
Jira API integration logic for creating issues from validated workflow output.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any, Optional
from urllib import error, parse, request

from integration_adapters import ensure_rest_mode_for_direct_client


JIRA_BASE_URL_CANDIDATES = (
    "JIRA_BASE_URL",
    "JIRA_URL",
)
JIRA_USERNAME_CANDIDATES = (
    "JIRA_USERNAME",
    "ATLASSIAN_USERNAME",
)
JIRA_API_TOKEN_CANDIDATES = (
    "JIRA_API_TOKEN",
    "JIRA_PASSWORD",
    "ATLASSIAN_API_TOKEN",
)
JIRA_PROJECT_KEY_CANDIDATES = (
    "JIRA_PROJECT_KEY",
    "JIRA_DEFAULT_PROJECT_KEY",
)
DEFAULT_JIRA_PROJECT_KEY = "SDLC"
DEFAULT_JIRA_ISSUE_TYPE_NAME = "Story"
MAX_JIRA_SUMMARY_LENGTH = 255
DEFAULT_JIRA_PRIORITY_NAME = "Medium"
DEFAULT_JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY = "customfield_10137"
JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY_ENV_NAME = "JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY"
# Optional Jira custom field for storing the originating ServiceNow ticket number.
# Set JIRA_SNOW_TICKET_FIELD_KEY to a custom field name (e.g. "customfield_10200") to enable.
JIRA_SNOW_TICKET_FIELD_KEY_ENV_NAME = "JIRA_SNOW_TICKET_FIELD_KEY"
# Set JIRA_PRIORITY_ENABLED=true to include the priority field; omit for team-managed projects
# that reject unknown fields and return HTTP 400.
JIRA_PRIORITY_ENABLED_ENV_KEY = "JIRA_PRIORITY_ENABLED"
# v3 JQL search path — the v2 /rest/api/2/search endpoint was decommissioned (HTTP 410 Gone).
JIRA_JQL_SEARCH_API_PATH = "/rest/api/3/search/jql"
SUPPORTED_JIRA_PRIORITY_NAMES = {
    "highest": "Highest",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "lowest": "Lowest",
}
JIRA_PRIORITY_ALIASES = {
    "critical": "High",
    "planning": "Medium",
}


class JiraApiError(RuntimeError):
    """Raised when Jira API communication or payload handling fails."""


def _get_first_non_empty_environment_value(variable_names: tuple[str, ...]) -> Optional[str]:
    for variable_name in variable_names:
        variable_value = os.getenv(variable_name)
        if variable_value:
            return variable_value
    return None


def _extract_jira_base_url(base_url_value: str) -> str:
    parsed_url = parse.urlparse(base_url_value)
    if parsed_url.scheme and parsed_url.netloc:
        return f"{parsed_url.scheme}://{parsed_url.netloc}"
    return base_url_value.rstrip("/")


def _normalize_jira_priority_name(priority_value: Any) -> str:
    """Translate workflow priorities into a Jira-safe priority name accepted by standard projects."""
    normalized_priority_key = str(priority_value or DEFAULT_JIRA_PRIORITY_NAME).strip().lower()
    if normalized_priority_key in SUPPORTED_JIRA_PRIORITY_NAMES:
        return SUPPORTED_JIRA_PRIORITY_NAMES[normalized_priority_key]
    if normalized_priority_key in JIRA_PRIORITY_ALIASES:
        return JIRA_PRIORITY_ALIASES[normalized_priority_key]
    return DEFAULT_JIRA_PRIORITY_NAME


class JiraApiClient:
    """HTTP client for creating Jira issues through authenticated REST calls."""

    def __init__(
        self,
        base_url: Optional[str] = None,
        username: Optional[str] = None,
        api_token: Optional[str] = None,
    ):
        ensure_rest_mode_for_direct_client("JiraApiClient")
        configured_base_url = base_url or _get_first_non_empty_environment_value(JIRA_BASE_URL_CANDIDATES)
        configured_username = username or _get_first_non_empty_environment_value(JIRA_USERNAME_CANDIDATES)
        configured_api_token = api_token or _get_first_non_empty_environment_value(JIRA_API_TOKEN_CANDIDATES)

        if not configured_base_url:
            raise JiraApiError("Jira base URL is not configured in environment.")
        if not configured_username or not configured_api_token:
            raise JiraApiError("Jira credentials are not configured in environment.")

        self.base_url = _extract_jira_base_url(configured_base_url)
        self.username = configured_username
        self.api_token = configured_api_token

    def create_issue(self, issue_fields: dict[str, Any]) -> dict[str, Any]:
        jira_endpoint_url = f"{self.base_url}/rest/api/2/issue"
        request_payload = json.dumps({"fields": issue_fields}).encode("utf-8")
        request_headers = self._build_headers()
        http_request = request.Request(
            jira_endpoint_url,
            data=request_payload,
            headers=request_headers,
            method="POST",
        )

        try:
            with request.urlopen(http_request, timeout=20) as response:
                response_payload = response.read().decode("utf-8")
        except error.HTTPError as http_error:
            body = ""
            try:
                body = http_error.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise JiraApiError(
                f"Jira API request failed with status {http_error.code}. Body: {body[:500]}"
            ) from http_error
        except error.URLError as url_error:
            raise JiraApiError(f"Jira API connection failed: {url_error.reason}") from url_error

        parsed_response = json.loads(response_payload)
        jira_issue_key = parsed_response.get("key")
        jira_issue_id = parsed_response.get("id")
        if not jira_issue_key or not jira_issue_id:
            raise JiraApiError("Jira API response did not include issue key/id.")

        return parsed_response

    def add_comment(self, issue_key: str, comment_body: str) -> None:
        """Post a visible comment to a Jira issue so the issue narrates workflow progress.

        Used by the Jira<->ServiceNow sync to keep the Jira issue from going stale during a
        long-running build: each lifecycle transition leaves a human-readable note on the issue.
        """
        self._post_json(f"{self.base_url}/rest/api/2/issue/{issue_key}/comment", {"body": comment_body})

    def add_remote_link(self, issue_key: str, link_url: str, link_title: str) -> None:
        """Attach a remote 'web link' to a Jira issue, pointing back at the originating ServiceNow
        incident — the reciprocal of the incident's Jira Key field, so the two records cross-reference.
        """
        self._post_json(
            f"{self.base_url}/rest/api/2/issue/{issue_key}/remotelink",
            {"object": {"url": link_url, "title": link_title}},
        )

    def get_remote_links(self, issue_key: str) -> list[dict[str, Any]]:
        """Return all remote links attached to a Jira issue (e.g. GitHub PRs, ServiceNow links)."""
        url = f"{self.base_url}/rest/api/2/issue/{issue_key}/remotelink"
        http_request = request.Request(url, headers=self._build_headers())
        try:
            with request.urlopen(http_request, timeout=20) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception:
            return []

    def _post_json(self, endpoint_url: str, payload: dict[str, Any]) -> None:
        """POST a JSON body to a Jira endpoint, raising JiraApiError on failure (response ignored)."""
        http_request = request.Request(
            endpoint_url,
            data=json.dumps(payload).encode("utf-8"),
            headers=self._build_headers(),
            method="POST",
        )
        try:
            with request.urlopen(http_request, timeout=20):
                return
        except error.HTTPError as http_error:
            failure_body = ""
            try:
                failure_body = http_error.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise JiraApiError(
                f"Jira API request failed with status {http_error.code}. Body: {failure_body[:300]}"
            ) from http_error
        except error.URLError as url_error:
            raise JiraApiError(f"Jira API connection failed: {url_error.reason}") from url_error

    def get_issue(self, issue_id: str) -> dict[str, Any]:
        """Fetch a single Jira issue by key or numeric ID and return the full parsed response."""
        jira_endpoint_url = f"{self.base_url}/rest/api/2/issue/{issue_id}"
        http_request = request.Request(
            jira_endpoint_url,
            headers=self._build_headers(),
            method="GET",
        )
        try:
            with request.urlopen(http_request, timeout=20) as response:
                response_payload = response.read().decode("utf-8")
        except error.HTTPError as http_error:
            raise JiraApiError(f"Jira get issue failed with status {http_error.code}.") from http_error
        except error.URLError as url_error:
            raise JiraApiError(f"Jira get issue connection failed: {url_error.reason}") from url_error
        return json.loads(response_payload)

    def get_transitions(self, issue_key: str) -> list[dict[str, Any]]:
        """Return the list of available workflow transitions for a Jira issue.

        Each entry contains at minimum 'id' and 'name' so callers can locate
        the transition that matches their target status name.
        """
        jira_endpoint_url = f"{self.base_url}/rest/api/2/issue/{issue_key}/transitions"
        http_request = request.Request(
            jira_endpoint_url,
            headers=self._build_headers(),
            method="GET",
        )
        try:
            with request.urlopen(http_request, timeout=20) as response:
                response_payload = response.read().decode("utf-8")
        except error.HTTPError as http_error:
            raise JiraApiError(
                f"Jira get transitions failed with status {http_error.code} for issue {issue_key}."
            ) from http_error
        except error.URLError as url_error:
            raise JiraApiError(
                f"Jira get transitions connection failed: {url_error.reason}"
            ) from url_error
        return json.loads(response_payload).get("transitions", [])

    def transition_issue(self, issue_key: str, transition_name: str) -> None:
        """Transition a Jira issue to a new workflow status by transition name.

        Performs a case-insensitive name lookup first, then falls back to a
        partial-match so callers can use friendly names like "Done" or "Close"
        without knowing the exact Jira workflow label.

        Raises:
            JiraApiError: If the transition name is not found or the API call fails.
        """
        available_transitions = self.get_transitions(issue_key)
        # Prefer exact case-insensitive match.
        resolved_transition_id = next(
            (t["id"] for t in available_transitions if t["name"].lower() == transition_name.lower()),
            None,
        )
        # Fall back to partial match (e.g. "done" matches "Done (Auto)").
        if resolved_transition_id is None:
            resolved_transition_id = next(
                (
                    t["id"]
                    for t in available_transitions
                    if transition_name.lower() in t["name"].lower()
                ),
                None,
            )
        if resolved_transition_id is None:
            available_names = [t.get("name", "") for t in available_transitions]
            raise JiraApiError(
                f"No transition matching '{transition_name}' found for issue {issue_key}. "
                f"Available transitions: {available_names}"
            )

        jira_endpoint_url = f"{self.base_url}/rest/api/2/issue/{issue_key}/transitions"
        request_payload = json.dumps({"transition": {"id": resolved_transition_id}}).encode("utf-8")
        http_request = request.Request(
            jira_endpoint_url,
            data=request_payload,
            headers=self._build_headers(),
            method="POST",
        )
        try:
            with request.urlopen(http_request, timeout=20) as response:
                # 204 No Content is the success response for transitions.
                _ = response.read()
        except error.HTTPError as http_error:
            body = ""
            try:
                body = http_error.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            raise JiraApiError(
                f"Jira transition failed with status {http_error.code} for issue {issue_key}. "
                f"Body: {body[:300]}"
            ) from http_error
        except error.URLError as url_error:
            raise JiraApiError(
                f"Jira transition connection failed: {url_error.reason}"
            ) from url_error

    def search_issues(self, jql: str, max_results: int = 100) -> list[dict[str, Any]]:
        """Execute a JQL search against the Jira REST API v3 endpoint and return the raw issue list."""
        from urllib.parse import urlencode
        query_string = urlencode({"jql": jql, "maxResults": max_results, "fields": "assignee"})
        jira_endpoint_url = f"{self.base_url}{JIRA_JQL_SEARCH_API_PATH}?{query_string}"
        http_request = request.Request(
            jira_endpoint_url,
            headers=self._build_headers(),
            method="GET",
        )
        try:
            with request.urlopen(http_request, timeout=20) as response:
                response_payload = response.read().decode("utf-8")
        except error.HTTPError as http_error:
            raise JiraApiError(f"Jira JQL search failed with status {http_error.code}.") from http_error
        except error.URLError as url_error:
            raise JiraApiError(f"Jira JQL search connection failed: {url_error.reason}") from url_error
        return json.loads(response_payload).get("issues", [])

    def _build_headers(self) -> dict[str, str]:
        credentials_bytes = f"{self.username}:{self.api_token}".encode("utf-8")
        encoded_credentials = base64.b64encode(credentials_bytes).decode("ascii")
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Authorization": f"Basic {encoded_credentials}",
        }


class JiraFieldMapper:
    """Map workflow outputs into Jira API field payloads with project assignment."""

    def map_fields(
        self,
        jira_content: dict[str, Any],
        normalized_ticket: dict[str, Any],
        project_key: str,
        issue_type_name: str = DEFAULT_JIRA_ISSUE_TYPE_NAME,
    ) -> dict[str, Any]:
        """Map workflow jira_content and normalized_ticket into a Jira API fields payload for issue creation."""
        story_summary = str(jira_content.get("summary") or "Validated Requirement Story").strip()
        story_description_markdown = str(
            jira_content.get("markdown_body") or jira_content.get("business_context") or ""
        ).strip()
        normalized_category = str(normalized_ticket.get("category") or "workflow").strip().lower().replace(" ", "-")
        normalized_priority = _normalize_jira_priority_name(normalized_ticket.get("priority"))
        acceptance_criteria_field_key = (
            os.getenv(JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY_ENV_NAME, DEFAULT_JIRA_ACCEPTANCE_CRITERIA_FIELD_KEY)
            .strip()
        )
        acceptance_criteria_text = self._build_acceptance_criteria_field_text(jira_content)

        # Build labels — append a snow-ref label when the ticket originates from ServiceNow.
        additional_metadata = normalized_ticket.get("additional_metadata") or {}
        snow_ticket_number = (
            str(additional_metadata.get("source_ticket_number") or "").strip()
            or str(additional_metadata.get("source_ticket_id") or "").strip()
        )
        issue_labels = ["dbai-poc", normalized_category]
        if snow_ticket_number:
            issue_labels.append(f"snow-ref:{snow_ticket_number}")

        mapped_fields = {
            "project": {"key": project_key},
            "issuetype": {"name": issue_type_name},
            "summary": story_summary[:MAX_JIRA_SUMMARY_LENGTH],
            "description": story_description_markdown,
            "labels": issue_labels,
        }
        if os.environ.get(JIRA_PRIORITY_ENABLED_ENV_KEY, "").lower() == "true":
            mapped_fields["priority"] = {"name": normalized_priority}
        if acceptance_criteria_field_key and acceptance_criteria_text:
            mapped_fields[acceptance_criteria_field_key] = acceptance_criteria_text

        # Write the SNow ticket number into a dedicated Jira custom field when configured.
        snow_ticket_field_key = os.getenv(JIRA_SNOW_TICKET_FIELD_KEY_ENV_NAME, "").strip()
        if snow_ticket_field_key and snow_ticket_number:
            mapped_fields[snow_ticket_field_key] = snow_ticket_number

        return mapped_fields

    def _build_acceptance_criteria_field_text(self, jira_content: dict[str, Any]) -> str:
        """Build a plain-text acceptance-criteria value suitable for Jira custom fields."""
        acceptance_criteria_value = jira_content.get("acceptance_criteria")
        if isinstance(acceptance_criteria_value, list):
            acceptance_criteria_items = [str(criteria_item).strip() for criteria_item in acceptance_criteria_value]
            non_empty_acceptance_criteria_items = [
                criteria_item for criteria_item in acceptance_criteria_items if criteria_item
            ]
            return "\n".join(
                f"{criteria_index}. {criteria_text}"
                for criteria_index, criteria_text in enumerate(non_empty_acceptance_criteria_items, start=1)
            )
        if isinstance(acceptance_criteria_value, str):
            return acceptance_criteria_value.strip()
        return ""


class JiraIssueCreator:
    """Create Jira issues from composed Jira markdown content and mapped fields."""

    def __init__(
        self,
        api_client: Optional[JiraApiClient] = None,
        field_mapper: Optional[JiraFieldMapper] = None,
        default_project_key: Optional[str] = None,
        default_issue_type_name: str = DEFAULT_JIRA_ISSUE_TYPE_NAME,
    ):
        self.api_client = api_client
        self.field_mapper = field_mapper or JiraFieldMapper()
        self.default_project_key = (
            default_project_key
            or _get_first_non_empty_environment_value(JIRA_PROJECT_KEY_CANDIDATES)
            or DEFAULT_JIRA_PROJECT_KEY
        )
        self.default_issue_type_name = default_issue_type_name

    def create_issue_from_workflow(
        self,
        jira_content: dict[str, Any],
        normalized_ticket: dict[str, Any],
        project_key: Optional[str] = None,
        field_configs: Optional[list] = None,
    ) -> dict[str, Any]:
        selected_project_key = project_key or self.default_project_key
        mapped_issue_fields = self.field_mapper.map_fields(
            jira_content=jira_content,
            normalized_ticket=normalized_ticket,
            project_key=selected_project_key,
            issue_type_name=self.default_issue_type_name,
        )

        # Apply per-field config overrides when field_configs are provided.
        if field_configs:
            additional_metadata = (normalized_ticket.get("additional_metadata") or {})
            for fc in field_configs:
                fkey = getattr(fc, "field_key", None) or (fc.get("field_key") if isinstance(fc, dict) else None)
                vsource = getattr(fc, "value_source", None) or (fc.get("value_source") if isinstance(fc, dict) else None)
                if not fkey or not vsource:
                    continue
                if vsource == "fixed":
                    fval = getattr(fc, "fixed_value", None) if not isinstance(fc, dict) else fc.get("fixed_value", "")
                    if fval is not None and fval != "":
                        # Format known structured fields correctly.
                        if fkey == "priority":
                            mapped_issue_fields[fkey] = {"name": str(fval)}
                        elif fkey == "issuetype":
                            mapped_issue_fields[fkey] = {"name": str(fval)}
                        else:
                            mapped_issue_fields[fkey] = str(fval)
                elif vsource == "snow_field":
                    snow_fname = getattr(fc, "snow_field_name", "") if not isinstance(fc, dict) else fc.get("snow_field_name", "")
                    if snow_fname:
                        snow_val = additional_metadata.get(snow_fname) or normalized_ticket.get(snow_fname)
                        if snow_val is not None:
                            mapped_issue_fields[fkey] = str(snow_val)
                elif vsource == "ai_generated":
                    # Map known AI-generated fields from jira_content.
                    if fkey == "summary":
                        ai_val = jira_content.get("summary")
                        if ai_val:
                            mapped_issue_fields[fkey] = str(ai_val)[:MAX_JIRA_SUMMARY_LENGTH]
                    elif fkey == "description":
                        ai_val = jira_content.get("markdown_body") or jira_content.get("business_context")
                        if ai_val:
                            mapped_issue_fields[fkey] = str(ai_val)
                    # Other ai_generated fields are already handled by JiraFieldMapper above.

        active_api_client = self.api_client or JiraApiClient()
        created_issue_response = active_api_client.create_issue(mapped_issue_fields)
        jira_issue_key = str(created_issue_response["key"])

        return {
            "jira_issue_id": jira_issue_key,
            "jira_issue_url": f"{active_api_client.base_url}/browse/{jira_issue_key}",
            "mapped_fields": mapped_issue_fields,
            "raw_response": created_issue_response,
        }
