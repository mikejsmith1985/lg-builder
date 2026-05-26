"""
Jira REST API client — wraps issue fetch and comment creation for both
Jira Cloud (API token + email) and Jira Data Center (Personal Access Token).
Configure via environment variables (see .env.example).
"""

import os
import requests
from requests.auth import HTTPBasicAuth
from typing import Any, Dict, Optional


# ── Authentication Mode Constants ──
AUTH_MODE_CLOUD = "cloud"
AUTH_MODE_DATA_CENTER = "data_center"

REQUEST_TIMEOUT_SECONDS = 30


class JiraAuthenticationError(Exception):
    """Raised when Jira credentials are missing or rejected."""


class JiraIssueNotFoundError(Exception):
    """Raised when the requested Jira issue key does not exist."""


class JiraClient:
    """
    Connects to a Jira instance and provides methods to fetch issues
    and post comments. Supports both Cloud and Data Center authentication.

    Cloud:       Set JIRA_URL, JIRA_USERNAME, JIRA_API_TOKEN
    Data Center: Set JIRA_URL, JIRA_PERSONAL_TOKEN
    """

    def __init__(
        self,
        jira_base_url: Optional[str] = None,
        jira_username: Optional[str] = None,
        jira_api_token: Optional[str] = None,
        jira_personal_access_token: Optional[str] = None,
    ):
        self._base_url = (jira_base_url or os.getenv("JIRA_URL", "")).rstrip("/")
        self._username = jira_username or os.getenv("JIRA_USERNAME", "")
        self._api_token = jira_api_token or os.getenv("JIRA_API_TOKEN", "")
        self._personal_access_token = (
            jira_personal_access_token or os.getenv("JIRA_PERSONAL_TOKEN", "")
        )
        self._auth_mode = self._resolve_auth_mode()

    # ── Private Helpers ──

    def _resolve_auth_mode(self) -> str:
        """Determine which authentication strategy to use based on available credentials."""
        if self._personal_access_token:
            return AUTH_MODE_DATA_CENTER
        if self._username and self._api_token:
            return AUTH_MODE_CLOUD
        raise JiraAuthenticationError(
            "No valid Jira credentials found. "
            "Set JIRA_USERNAME + JIRA_API_TOKEN (Cloud) "
            "or JIRA_PERSONAL_TOKEN (Data Center)."
        )

    def _build_request_headers(self) -> Dict[str, str]:
        """Build HTTP headers for the current authentication mode."""
        base_headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self._auth_mode == AUTH_MODE_DATA_CENTER:
            base_headers["Authorization"] = f"Bearer {self._personal_access_token}"
        return base_headers

    def _get_basic_auth(self) -> Optional[HTTPBasicAuth]:
        """Return HTTP Basic Auth for Cloud mode, or None for Data Center (uses Bearer token)."""
        if self._auth_mode == AUTH_MODE_CLOUD:
            return HTTPBasicAuth(self._username, self._api_token)
        return None

    def _make_get_request(self, endpoint_path: str) -> Dict[str, Any]:
        """Execute a GET request against the Jira REST API and return parsed JSON."""
        full_url = f"{self._base_url}/rest/api/2/{endpoint_path}"
        response = requests.get(
            full_url,
            headers=self._build_request_headers(),
            auth=self._get_basic_auth(),
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        if response.status_code == 404:
            raise JiraIssueNotFoundError(f"No issue found at: {full_url}")
        response.raise_for_status()
        return response.json()

    def _make_post_request(self, endpoint_path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a POST request against the Jira REST API and return parsed JSON."""
        full_url = f"{self._base_url}/rest/api/2/{endpoint_path}"
        response = requests.post(
            full_url,
            headers=self._build_request_headers(),
            auth=self._get_basic_auth(),
            json=payload,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        return response.json()

    # ── Public API ──

    def fetch_issue(self, issue_key: str) -> Dict[str, Any]:
        """
        Fetch a Jira issue by its key (e.g., PROJ-123).
        Returns the full issue dict including all standard and custom fields.
        Raises JiraIssueNotFoundError if the key does not exist.
        """
        return self._make_get_request(f"issue/{issue_key}")

    def fetch_issue_subtasks(self, issue_key: str) -> list:
        """
        Return the list of subtask summaries for a given issue.
        Returns an empty list if the issue has no subtasks.
        """
        issue_data = self.fetch_issue(issue_key)
        return issue_data.get("fields", {}).get("subtasks", [])

    def fetch_remote_links(self, issue_key: str) -> list:
        """
        Return all remote links attached to a Jira issue (e.g., linked PRs, docs).
        Returns an empty list if no remote links exist.
        """
        try:
            return self._make_get_request(f"issue/{issue_key}/remotelink")
        except Exception:
            return []

    def post_evaluation_comment(self, issue_key: str, comment_body: str) -> Dict[str, Any]:
        """
        Post a formatted evaluation comment to a Jira issue.
        Returns the created comment object from Jira.
        Raises an HTTPError if the comment could not be created.
        """
        payload = {"body": comment_body}
        return self._make_post_request(f"issue/{issue_key}/comment", payload)
