"""
GitHub REST API integration for PR detection.

Polls the GitHub API for open pull requests matching a Jira issue ID in the
branch name. Used by the build runner to auto-detect when a developer has
opened a PR so the build pipeline can advance without manual Discord input.

No webhooks required — polling is consistent with the ServiceNow polling
pattern already used throughout this project and works in any environment
without a public URL.
"""

from __future__ import annotations

import logging
import re
from typing import Optional

import requests

logger = logging.getLogger(__name__)

GITHUB_API_BASE_URL = "https://api.github.com"
GITHUB_REQUEST_TIMEOUT_SECONDS = 10.0
GITHUB_PRS_PER_PAGE = 100


def branch_matches_jira_id(branch_name: str, jira_id: str) -> bool:
    """Return True when the branch name contains the Jira ID as a whole token.

    Matches case-insensitively and requires a word boundary after the numeric
    part so SBRO-28 does not accidentally match SBRO-280.
    """
    escaped = re.escape(jira_id)
    pattern = rf"(?i){escaped}(?!\d)"
    return bool(re.search(pattern, branch_name))


def extract_jira_id_from_branch(branch_name: str) -> Optional[str]:
    """Extract the first Jira-style ID (e.g. SBRO-28) found in a branch name."""
    match = re.search(r"[A-Z]+-\d+", branch_name, re.IGNORECASE)
    return match.group(0).upper() if match else None


class GithubPrPoller:
    """Poll the GitHub REST API for open PRs matching a Jira ID in the branch name.

    Designed to be called every build-runner poll cycle. Returns None on any
    error rather than raising so a transient GitHub API failure never crashes
    the runner loop.
    """

    def __init__(self, api_token: str, repo: str):
        self._api_token = api_token.strip()
        self._repo = repo.strip()

    def find_pr_url_for_jira_id(self, jira_id: str) -> Optional[str]:
        """Return the HTML URL of the first open PR whose branch contains jira_id, or None.

        Returns None immediately when token or repo is not configured so the
        poller is safe to call even before the operator has set up GitHub config.
        """
        if not self._api_token or not self._repo:
            return None

        open_prs = self._fetch_open_prs()
        if open_prs is None:
            return None

        for pull_request in open_prs:
            branch_name = (pull_request.get("head") or {}).get("ref", "")
            if branch_matches_jira_id(branch_name, jira_id):
                return str(pull_request.get("html_url", ""))

        return None

    def _fetch_open_prs(self) -> Optional[list[dict]]:
        """Fetch all open PRs from GitHub API. Returns None on any error."""
        api_url = f"{GITHUB_API_BASE_URL}/repos/{self._repo}/pulls"
        request_headers = {
            "Authorization": f"Bearer {self._api_token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        try:
            response = requests.get(
                api_url,
                headers=request_headers,
                timeout=GITHUB_REQUEST_TIMEOUT_SECONDS,
                params={"state": "open", "per_page": GITHUB_PRS_PER_PAGE},
            )
            response.raise_for_status()
            return response.json()
        except Exception as fetch_error:
            logger.warning("GitHub PR fetch failed for repo %s: %s", self._repo, fetch_error)
            return None


def build_github_pr_poller_from_config(
    api_token: str,
    repo: str,
) -> GithubPrPoller:
    """Construct a GithubPrPoller from stored config values."""
    return GithubPrPoller(api_token=api_token, repo=repo)
