"""
Tests for the GitHub PR polling integration.

All tests mock the GitHub REST API so no network calls are made.
Each test runs in under 10ms.
"""

from __future__ import annotations

import pytest

from github_integration import (
    GithubPrPoller,
    extract_jira_id_from_branch,
    branch_matches_jira_id,
    GITHUB_API_BASE_URL,
)


# ── Unit tests — branch matching logic ───────────────────────────────────────


def test_branch_matches_jira_id_when_id_present():
    """GIVEN a branch name containing the Jira ID WHEN checked THEN returns True."""
    assert branch_matches_jira_id("feature/SBRO-28-invoice-api", "SBRO-28") is True


def test_branch_matches_jira_id_case_insensitive():
    """GIVEN a branch with lowercase Jira ID WHEN checked THEN still matches."""
    assert branch_matches_jira_id("feature/sbro-28-fix", "SBRO-28") is True


def test_branch_does_not_match_different_jira_id():
    """GIVEN a branch with a different Jira ID WHEN checked THEN returns False."""
    assert branch_matches_jira_id("feature/SBRO-99-other-ticket", "SBRO-28") is False


def test_branch_matches_jira_id_bare_in_name():
    """GIVEN a branch whose name IS the Jira ID WHEN checked THEN returns True."""
    assert branch_matches_jira_id("SBRO-28", "SBRO-28") is True


def test_branch_does_not_partially_match_numeric_suffix():
    """GIVEN branch with SBRO-280 WHEN checked for SBRO-28 THEN returns False (no partial match)."""
    assert branch_matches_jira_id("feature/SBRO-280-other", "SBRO-28") is False


# ── Unit tests — GithubPrPoller ───────────────────────────────────────────────


class _MockResponse:
    def __init__(self, json_data: list, status_code: int = 200):
        self._json_data = json_data
        self.status_code = status_code

    def json(self) -> list:
        return self._json_data

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


def _make_pr(branch: str, html_url: str) -> dict:
    """Build a minimal GitHub PR payload."""
    return {
        "html_url": html_url,
        "head": {"ref": branch},
        "state": "open",
    }


def test_poller_returns_pr_url_when_branch_matches(monkeypatch):
    """GIVEN an open PR whose branch contains the Jira ID WHEN polled THEN returns its URL."""
    prs = [_make_pr("feature/SBRO-28-invoice-api", "https://github.com/org/repo/pull/42")]

    def fake_get(url, headers, timeout, **kwargs):
        return _MockResponse(prs)

    monkeypatch.setattr("github_integration.requests.get", fake_get)
    poller = GithubPrPoller(api_token="ghp_test", repo="org/repo")

    result = poller.find_pr_url_for_jira_id("SBRO-28")

    assert result == "https://github.com/org/repo/pull/42"


def test_poller_returns_none_when_no_matching_branch(monkeypatch):
    """GIVEN open PRs with non-matching branches WHEN polled THEN returns None."""
    prs = [
        _make_pr("feature/SBRO-99-unrelated", "https://github.com/org/repo/pull/10"),
        _make_pr("main", "https://github.com/org/repo/pull/11"),
    ]

    def fake_get(url, headers, timeout, **kwargs):
        return _MockResponse(prs)

    monkeypatch.setattr("github_integration.requests.get", fake_get)
    poller = GithubPrPoller(api_token="ghp_test", repo="org/repo")

    result = poller.find_pr_url_for_jira_id("SBRO-28")

    assert result is None


def test_poller_returns_none_when_no_open_prs(monkeypatch):
    """GIVEN no open PRs WHEN polled THEN returns None."""
    def fake_get(url, headers, timeout, **kwargs):
        return _MockResponse([])

    monkeypatch.setattr("github_integration.requests.get", fake_get)
    poller = GithubPrPoller(api_token="ghp_test", repo="org/repo")

    result = poller.find_pr_url_for_jira_id("SBRO-28")

    assert result is None


def test_poller_sends_correct_auth_header(monkeypatch):
    """GIVEN an API token WHEN polling THEN the Authorization header is set correctly."""
    captured_headers = {}

    def fake_get(url, headers, timeout, **kwargs):
        captured_headers.update(headers)
        return _MockResponse([])

    monkeypatch.setattr("github_integration.requests.get", fake_get)
    poller = GithubPrPoller(api_token="ghp_my_token", repo="org/repo")
    poller.find_pr_url_for_jira_id("SBRO-28")

    assert captured_headers.get("Authorization") == "Bearer ghp_my_token"


def test_poller_calls_correct_github_api_url(monkeypatch):
    """GIVEN a repo 'org/repo' WHEN polling THEN the correct GitHub API URL is called."""
    captured_urls = []

    def fake_get(url, headers, timeout, **kwargs):
        captured_urls.append(url)
        return _MockResponse([])

    monkeypatch.setattr("github_integration.requests.get", fake_get)
    poller = GithubPrPoller(api_token="ghp_test", repo="org/repo")
    poller.find_pr_url_for_jira_id("SBRO-28")

    assert len(captured_urls) == 1
    assert "org/repo/pulls" in captured_urls[0]
    assert captured_urls[0].startswith(GITHUB_API_BASE_URL)


def test_poller_returns_none_on_api_error(monkeypatch):
    """GIVEN a GitHub API error WHEN polling THEN returns None gracefully (no exception)."""
    def fake_get(url, headers, timeout, **kwargs):
        raise ConnectionError("network down")

    monkeypatch.setattr("github_integration.requests.get", fake_get)
    poller = GithubPrPoller(api_token="ghp_test", repo="org/repo")

    result = poller.find_pr_url_for_jira_id("SBRO-28")

    assert result is None


def test_poller_skips_when_no_token():
    """GIVEN no API token WHEN find_pr_url_for_jira_id called THEN returns None immediately."""
    poller = GithubPrPoller(api_token="", repo="org/repo")
    result = poller.find_pr_url_for_jira_id("SBRO-28")
    assert result is None


def test_poller_skips_when_no_repo():
    """GIVEN no repo configured WHEN find_pr_url_for_jira_id called THEN returns None immediately."""
    poller = GithubPrPoller(api_token="ghp_test", repo="")
    result = poller.find_pr_url_for_jira_id("SBRO-28")
    assert result is None


def test_poller_returns_first_match_when_multiple_prs_match(monkeypatch):
    """GIVEN two PRs both matching WHEN polled THEN returns the first one (chronological order)."""
    prs = [
        _make_pr("feature/SBRO-28-v1", "https://github.com/org/repo/pull/40"),
        _make_pr("feature/SBRO-28-v2", "https://github.com/org/repo/pull/41"),
    ]

    def fake_get(url, headers, timeout, **kwargs):
        return _MockResponse(prs)

    monkeypatch.setattr("github_integration.requests.get", fake_get)
    poller = GithubPrPoller(api_token="ghp_test", repo="org/repo")

    result = poller.find_pr_url_for_jira_id("SBRO-28")

    assert result == "https://github.com/org/repo/pull/40"
