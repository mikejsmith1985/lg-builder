"""
GitHub write connector: create / comment / label / close issues via the GitHub REST API.

Where ``github_integration.py`` only *reads* GitHub (polling for PRs), this module *writes* — it is
the net-new capability behind the composable "Create / Writeback / Close → GitHub" action steps.

Authentication uses a GitHub **App** (App ID + PEM private key + installation id) rather than a
personal token: we mint a short-lived RS256 JWT, exchange it for a ~1-hour installation access
token, and cache that token until it nears expiry. This keeps long-lived secrets out of the running
process and scopes write access to exactly the installation the operator authorized.

Issue creation (not pull-request or branch creation) is the entire write surface — opening PRs is the
coding agent's job, not intake orchestration.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

import jwt
import requests

from connector_action_adapters import (
    ACTION_CONNECTOR_GITHUB,
    ActionExecutionError,
    ActionResult,
)

logger = logging.getLogger(__name__)

DEFAULT_GITHUB_API_BASE_URL = "https://api.github.com"
GITHUB_REQUEST_TIMEOUT_SECONDS = 15.0
# GitHub caps the app JWT lifetime at 10 minutes; we use 9 to absorb clock skew between us and GitHub.
APP_JWT_LIFETIME_SECONDS = 540
APP_JWT_BACKDATED_SECONDS = 60
# Refresh the installation token this many seconds before it actually expires, so an in-flight action
# never fails on a token that lapsed mid-request.
INSTALLATION_TOKEN_REFRESH_MARGIN_SECONDS = 120
GITHUB_API_VERSION = "2022-11-28"


class GitHubAuthError(ActionExecutionError):
    """Raised when minting a GitHub App installation token fails (bad key, wrong ids, revoked app)."""


def build_app_jwt(app_id: str, private_key_pem: str, *, issued_at_epoch: Optional[float] = None) -> str:
    """Build the short-lived RS256 JWT that authenticates *as the GitHub App* (not an installation).

    The JWT is backdated 60s to tolerate our clock running ahead of GitHub's, and lives 9 minutes —
    just long enough to exchange it for an installation token.
    """
    issued_at = int(issued_at_epoch if issued_at_epoch is not None else time.time())
    token_claims = {
        "iat": issued_at - APP_JWT_BACKDATED_SECONDS,
        "exp": issued_at + APP_JWT_LIFETIME_SECONDS,
        "iss": str(app_id),
    }
    return jwt.encode(token_claims, private_key_pem, algorithm="RS256")


def _parse_github_timestamp_to_epoch(timestamp_text: str) -> Optional[float]:
    """Parse a GitHub ISO-8601 timestamp (e.g. '2026-06-03T20:00:00Z') to epoch seconds, or None."""
    if not timestamp_text:
        return None
    try:
        normalized = timestamp_text.replace("Z", "+00:00")
        return datetime.fromisoformat(normalized).replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


class GitHubInstallationTokenProvider:
    """Mints and caches GitHub App installation access tokens.

    A token is reused until it nears expiry, then a fresh one is minted on demand. The HTTP session is
    injectable so tests can run entirely offline without a real GitHub App or private key.
    """

    def __init__(
        self,
        app_id: str,
        private_key_pem: str,
        installation_id: str,
        *,
        api_base_url: str = DEFAULT_GITHUB_API_BASE_URL,
        session: Optional[Any] = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._app_id = str(app_id).strip()
        self._private_key_pem = private_key_pem
        self._installation_id = str(installation_id).strip()
        self._api_base_url = api_base_url.rstrip("/")
        self._session = session or requests.Session()
        self._clock = clock
        self._cached_token: Optional[str] = None
        self._cached_token_expiry_epoch: float = 0.0

    def get_token(self) -> str:
        """Return a valid installation token, minting a new one only when the cached one is stale."""
        now_epoch = self._clock()
        if self._cached_token and now_epoch < self._cached_token_expiry_epoch:
            return self._cached_token
        return self._mint_token(now_epoch)

    def _mint_token(self, now_epoch: float) -> str:
        """Exchange a freshly signed app JWT for an installation access token."""
        if not self._app_id or not self._private_key_pem or not self._installation_id:
            raise GitHubAuthError("GitHub App credentials are incomplete (need app id, private key, installation id).")
        try:
            app_jwt = build_app_jwt(self._app_id, self._private_key_pem, issued_at_epoch=now_epoch)
        except Exception as signing_error:  # invalid/garbled PEM, unsupported key, etc.
            raise GitHubAuthError(f"Could not sign GitHub App JWT: {signing_error}") from signing_error

        token_url = f"{self._api_base_url}/app/installations/{self._installation_id}/access_tokens"
        try:
            response = self._session.post(
                token_url,
                headers={
                    "Authorization": f"Bearer {app_jwt}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": GITHUB_API_VERSION,
                },
                timeout=GITHUB_REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
        except requests.RequestException as request_error:
            raise GitHubAuthError(f"GitHub installation token request failed: {request_error}") from request_error

        token_payload = response.json()
        installation_token = token_payload.get("token")
        if not installation_token:
            raise GitHubAuthError("GitHub did not return an installation token.")

        expiry_epoch = _parse_github_timestamp_to_epoch(token_payload.get("expires_at", ""))
        # Fall back to a conservative 30-minute lifetime if GitHub omitted/garbled the expiry.
        safe_expiry = (expiry_epoch or now_epoch + 1800) - INSTALLATION_TOKEN_REFRESH_MARGIN_SECONDS
        self._cached_token = installation_token
        self._cached_token_expiry_epoch = safe_expiry
        return installation_token


class GitHubWriteClient:
    """Thin REST client for the issue-write surface, authenticated by an installation token provider."""

    def __init__(
        self,
        repo: str,
        token_provider: GitHubInstallationTokenProvider,
        *,
        api_base_url: str = DEFAULT_GITHUB_API_BASE_URL,
        session: Optional[Any] = None,
    ) -> None:
        self._repo = repo.strip()
        self._token_provider = token_provider
        self._api_base_url = api_base_url.rstrip("/")
        self._session = session or requests.Session()

    def create_issue(self, title: str, body: str = "", labels: Optional[list[str]] = None) -> dict[str, Any]:
        """Create an issue and return its number + html url in a connector-agnostic shape."""
        request_body: dict[str, Any] = {"title": title, "body": body}
        if labels:
            request_body["labels"] = list(labels)
        created = self._request("POST", f"/repos/{self._repo}/issues", request_body)
        return {"number": created.get("number"), "url": created.get("html_url"), "raw": created}

    def comment_issue(self, issue_number: int | str, body: str) -> dict[str, Any]:
        """Post a comment on an existing issue."""
        return self._request("POST", f"/repos/{self._repo}/issues/{issue_number}/comments", {"body": body})

    def add_labels(self, issue_number: int | str, labels: list[str]) -> dict[str, Any]:
        """Add one or more labels to an existing issue (additive — does not replace existing labels)."""
        return self._request("POST", f"/repos/{self._repo}/issues/{issue_number}/labels", {"labels": list(labels)})

    def close_issue(self, issue_number: int | str) -> dict[str, Any]:
        """Close an existing issue by setting its state to closed."""
        return self._request("PATCH", f"/repos/{self._repo}/issues/{issue_number}", {"state": "closed"})

    def test_connection(self) -> tuple[bool, str]:
        """Verify the App can authenticate and reach the configured repo. Never raises — returns (ok, msg)."""
        if not self._repo:
            return False, "No GitHub repository configured (expected 'owner/name')."
        try:
            repo_payload = self._request("GET", f"/repos/{self._repo}", None)
        except GitHubAuthError as auth_error:
            return False, f"GitHub App authentication failed: {auth_error}"
        except ActionExecutionError as api_error:
            return False, f"Could not reach repo '{self._repo}': {api_error}"
        full_name = repo_payload.get("full_name", self._repo)
        return True, f"Connected to {full_name} as the configured GitHub App."

    def _request(self, method: str, path: str, json_body: Optional[dict[str, Any]]) -> dict[str, Any]:
        """Issue one authenticated REST call, raising ActionExecutionError on any HTTP/transport failure."""
        request_url = f"{self._api_base_url}{path}"
        headers = {
            "Authorization": f"Bearer {self._token_provider.get_token()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
        }
        try:
            response = self._session.request(
                method, request_url, headers=headers, json=json_body, timeout=GITHUB_REQUEST_TIMEOUT_SECONDS
            )
            response.raise_for_status()
        except requests.RequestException as request_error:
            raise ActionExecutionError(f"GitHub API {method} {path} failed: {request_error}") from request_error
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()


# ── The connector adapter the orchestrator dispatches generic actions to ───────


class GitHubActionAdapter:
    """Implements the generic Create / Writeback / Close actions against GitHub issues."""

    connector = ACTION_CONNECTOR_GITHUB

    def __init__(self, client: GitHubWriteClient, default_labels: Optional[list[str]] = None) -> None:
        self._client = client
        self._default_labels = list(default_labels or [])

    async def create(self, ticket_state: Any, config: dict[str, Any]) -> ActionResult:
        """Create a GitHub issue from the ticket, recording its number so later steps can find it."""
        title = config.get("title") or self._derive_title(ticket_state)
        body = config.get("body") or self._derive_body(ticket_state)
        labels = list(config.get("labels") or self._default_labels)
        created = self._client.create_issue(title=title, body=body, labels=labels)
        issue_number = created.get("number")
        return ActionResult(
            is_success=True,
            summary=f"Created GitHub issue #{issue_number} in {self._client_repo()}",
            ref_key=str(issue_number) if issue_number is not None else None,
            ref_url=created.get("url"),
            detail=created,
        )

    async def writeback(self, ticket_state: Any, config: dict[str, Any]) -> ActionResult:
        """Comment on (and optionally label) the GitHub issue an earlier Create made."""
        issue_number = self._require_github_issue_number(ticket_state)
        comment_body = config.get("comment") or self._derive_comment(ticket_state)
        if comment_body:
            self._client.comment_issue(issue_number, comment_body)
        labels = config.get("labels")
        if labels:
            self._client.add_labels(issue_number, list(labels))
        return ActionResult(is_success=True, summary=f"Updated GitHub issue #{issue_number}")

    async def close(self, ticket_state: Any, config: dict[str, Any]) -> ActionResult:
        """Close the GitHub issue an earlier Create made, optionally leaving a closing comment."""
        issue_number = self._require_github_issue_number(ticket_state)
        closing_comment = config.get("comment")
        if closing_comment:
            self._client.comment_issue(issue_number, closing_comment)
        self._client.close_issue(issue_number)
        return ActionResult(is_success=True, summary=f"Closed GitHub issue #{issue_number}")

    # ── Helpers ────────────────────────────────────────────────────────────────

    def _client_repo(self) -> str:
        return getattr(self._client, "_repo", "")

    def _require_github_issue_number(self, ticket_state: Any) -> str:
        """Find the issue number a prior Create→GitHub recorded; fail clearly if none exists."""
        created_refs = getattr(ticket_state, "created_refs", None) or {}
        github_ref = created_refs.get(ACTION_CONNECTOR_GITHUB) or {}
        issue_number = github_ref.get("key")
        if not issue_number:
            raise ActionExecutionError(
                "GitHub writeback/close needs a GitHub issue created earlier in this flow, "
                "but no 'create → github' step ran before it."
            )
        return str(issue_number)

    def _derive_title(self, ticket_state: Any) -> str:
        normalized = getattr(ticket_state, "normalized_data", None)
        if normalized is not None and getattr(normalized, "title", ""):
            return normalized.title
        return getattr(ticket_state, "raw_title", "") or "Intake request"

    def _derive_body(self, ticket_state: Any) -> str:
        normalized = getattr(ticket_state, "normalized_data", None)
        description = ""
        if normalized is not None:
            description = getattr(normalized, "description", "") or ""
        if not description:
            description = getattr(ticket_state, "raw_description", "") or ""
        source_ticket_id = getattr(ticket_state, "ticket_id", "")
        footer = f"\n\n---\n_Created automatically from intake ticket {source_ticket_id}._" if source_ticket_id else ""
        return f"{description}{footer}"

    def _derive_comment(self, ticket_state: Any) -> str:
        jira_issue_id = getattr(ticket_state, "jira_issue_id", "")
        if jira_issue_id:
            return f"Linked Jira issue: {jira_issue_id}"
        return ""


def build_github_action_adapter(github_config: Any, *, session: Optional[Any] = None) -> Optional[GitHubActionAdapter]:
    """Construct a GitHubActionAdapter from stored connection config, or None when not configured.

    Returning None (rather than raising) keeps the orchestrator wiring simple: a deployment without
    GitHub credentials simply has no GitHub adapter registered, and the palette won't offer GitHub.
    """
    if github_config is None:
        return None
    repo = getattr(github_config, "repo", "")
    app_id = getattr(github_config, "app_id", "")
    private_key = getattr(github_config, "private_key", "")
    installation_id = getattr(github_config, "installation_id", "")
    if not (repo and app_id and private_key and installation_id):
        return None
    token_provider = GitHubInstallationTokenProvider(
        app_id=app_id,
        private_key_pem=private_key,
        installation_id=installation_id,
        session=session,
    )
    client = GitHubWriteClient(repo=repo, token_provider=token_provider, session=session)
    default_labels = list(getattr(github_config, "default_labels", []) or [])
    return GitHubActionAdapter(client=client, default_labels=default_labels)
