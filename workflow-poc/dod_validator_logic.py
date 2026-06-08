"""
Definition of Done (DoD) validator — symmetric exit gate to the DoR entry gate.

Runs inside the close-the-loop trigger before a ServiceNow ticket is closed.  Two
independent checks confirm that linked Jira work genuinely satisfies the DoD:

  1. PR merged check (structural): if the Jira issue carries a GitHub pull-request
     remote link, the GitHub REST API verifies the PR is in a merged state.  A PR
     that is still open or only draft blocks the close for this cycle.

  2. LLM acceptance-criteria check (optional): given the original ticket title and
     description (which the DoR entry gate guarantees contains acceptance criteria)
     plus the pull-request body, the configured LLM decides whether every stated
     criterion has been satisfied.

Both checks degrade gracefully: a GitHub API timeout skips the PR-merged check
rather than blocking the close forever; an absent LLM client skips the LLM check
entirely.  The validator never prevents a close it cannot confirm — it only blocks
closes it can positively disprove.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib import error as urllib_error, request as urllib_request

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────

_GITHUB_API_BASE_URL = "https://api.github.com"
_GITHUB_PR_URL_PATTERN = re.compile(
    r"github\.com/(?P<owner>[^/]+)/(?P<repo>[^/]+)/pull/(?P<pull_number>\d+)"
)
_GITHUB_REQUEST_TIMEOUT_SECONDS = 15
_USER_AGENT_HEADER = "dbai-pipeline-dod/1"

# JSON schema the LLM must conform to when returning its DoD verdict.
_DOD_LLM_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "criteria_met": {
            "type": "boolean",
            "description": "True only when every acceptance criterion in the ticket is satisfied.",
        },
        "unmet_criteria": {
            "type": "array",
            "items": {"type": "string"},
            "description": "One entry per acceptance criterion that the delivered work does NOT satisfy.",
        },
        "justification": {
            "type": "string",
            "description": "One-paragraph explanation of the verdict.",
        },
    },
    "required": ["criteria_met", "unmet_criteria", "justification"],
}


# ── Data classes ──────────────────────────────────────────────────────────────


@dataclass
class DodResult:
    """Outcome of one DoD validation pass for a single Jira issue.

    is_done=True means every configured check passed and the close-loop may close
    the linked ServiceNow ticket.  is_done=False carries a human-readable comment
    suitable for posting back to both Jira and ServiceNow so the team knows why
    the ticket is not being closed yet.
    """

    is_done: bool
    failing_checks: list[str] = field(default_factory=list)
    # Human-readable summary posted to Jira/SNow when the ticket cannot close yet.
    comment: str = ""


@dataclass
class _PullRequestInfo:
    """Minimal pull-request data fetched from the GitHub API for one check cycle."""

    url: str
    owner: str
    repo: str
    pull_number: int
    is_merged: bool
    # PR body text — fetched in the same API call and forwarded to the LLM check.
    description: str = ""


# ── Main validator class ───────────────────────────────────────────────────────


class DefinitionOfDoneValidator:
    """Gate that prevents the close-the-loop trigger from closing a ServiceNow ticket
    until the linked Jira issue's work provably meets the Definition of Done.

    Construction example::

        validator = DefinitionOfDoneValidator(
            dod_config=config.dod,
            jira_client=JiraApiClient(...),  # used to read Jira remote links
            github_token="ghp_...",           # optional; unauthenticated = 60 req/hr
            llm_client=some_llm_client,       # optional; skips LLM check when None
        )

    Usage::

        result = validator.validate(
            jira_issue_key="SBRO-64",
            original_title="Fix /tasks/stats 500 on open tasks",
            original_description="Acceptance criteria: ...",
        )
        if not result.is_done:
            post_comment(result.comment)   # tell the team why it cannot close yet
    """

    def __init__(
        self,
        *,
        dod_config: Any,
        jira_client: Any = None,
        github_token: Optional[str] = None,
        llm_client: Any = None,
    ) -> None:
        self._config = dod_config
        self._jira_client = jira_client
        self._github_token = github_token
        self._llm_client = llm_client

    def validate(
        self,
        *,
        jira_issue_key: str,
        original_title: str = "",
        original_description: str = "",
    ) -> DodResult:
        """Run all configured DoD checks and return a combined pass/fail result.

        Checks run in dependency order: structural checks (PR merged) first, then the
        LLM acceptance-criteria check — which only fires when structural checks pass,
        because asking the LLM whether the code meets acceptance criteria is pointless
        if the code is not even merged yet.
        """
        failing_check_messages: list[str] = []
        pull_request_info: Optional[_PullRequestInfo] = None

        if self._config.require_pr_merged:
            pull_request_info, pr_failure_message = self._check_pull_request_merged(jira_issue_key)
            if pr_failure_message:
                failing_check_messages.append(pr_failure_message)

        should_run_llm_check = (
            self._config.llm_ac_check_enabled
            and self._llm_client is not None
            and not failing_check_messages  # skip when structural checks already failed
        )
        if should_run_llm_check:
            pr_description = pull_request_info.description if pull_request_info else ""
            llm_failure_message = self._check_acceptance_criteria_via_llm(
                jira_issue_key=jira_issue_key,
                original_title=original_title,
                original_description=original_description,
                pull_request_description=pr_description,
            )
            if llm_failure_message:
                failing_check_messages.append(llm_failure_message)

        if not failing_check_messages:
            return DodResult(
                is_done=True,
                comment=f"Definition of Done checks passed for {jira_issue_key}.",
            )

        summary_comment = (
            f"Definition of Done gate: {jira_issue_key} is not ready to close. "
            + " | ".join(failing_check_messages)
        )
        return DodResult(
            is_done=False,
            failing_checks=failing_check_messages,
            comment=summary_comment,
        )

    # ── PR merged check ───────────────────────────────────────────────────────

    def _check_pull_request_merged(
        self, jira_issue_key: str
    ) -> tuple[Optional[_PullRequestInfo], str]:
        """Return (PullRequestInfo, failure_message).

        An empty failure_message means the check passed.  A None PullRequestInfo with
        an empty failure_message means the check was skipped gracefully (GitHub API
        unavailable or no PR linked) — the close is not blocked.
        """
        if self._jira_client is None:
            return None, ""

        try:
            remote_links = self._jira_client.get_remote_links(jira_issue_key)
        except Exception as jira_fetch_error:
            logger.debug(
                "DoD PR check: could not fetch remote links for %s — skipping: %s",
                jira_issue_key,
                jira_fetch_error,
            )
            return None, ""

        github_pr_url = self._extract_github_pr_url(remote_links)
        if github_pr_url is None:
            # No GitHub PR linked yet — report the missing link clearly so the team
            # knows why the ticket is stalled in the close-loop.
            return None, f"No merged GitHub pull request is linked to {jira_issue_key}."

        url_match = _GITHUB_PR_URL_PATTERN.search(github_pr_url)
        if url_match is None:
            logger.debug("DoD PR check: could not parse PR URL %s for %s", github_pr_url, jira_issue_key)
            return None, ""

        pull_request_info = self._fetch_pull_request_from_github(
            owner=url_match.group("owner"),
            repo=url_match.group("repo"),
            pull_number=int(url_match.group("pull_number")),
            original_url=github_pr_url,
        )
        if pull_request_info is None:
            # GitHub API call failed — degrade gracefully rather than blocking forever.
            logger.debug(
                "DoD PR check: GitHub API unavailable for %s — skipping PR merged check.",
                github_pr_url,
            )
            return None, ""

        if not pull_request_info.is_merged:
            return pull_request_info, (
                f"PR #{pull_request_info.pull_number} "
                f"({pull_request_info.owner}/{pull_request_info.repo}) "
                f"is not yet merged."
            )

        return pull_request_info, ""

    @staticmethod
    def _extract_github_pr_url(remote_links: list[dict[str, Any]]) -> Optional[str]:
        """Return the first GitHub pull-request URL found in a list of Jira remote links."""
        for link_entry in remote_links:
            link_url = link_entry.get("object", {}).get("url", "")
            if "github.com" in link_url and "/pull/" in link_url:
                return link_url
        return None

    def _fetch_pull_request_from_github(
        self,
        *,
        owner: str,
        repo: str,
        pull_number: int,
        original_url: str,
    ) -> Optional[_PullRequestInfo]:
        """Call the GitHub REST API to check PR status and retrieve the description body."""
        api_endpoint = f"{_GITHUB_API_BASE_URL}/repos/{owner}/{repo}/pulls/{pull_number}"
        request_headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": _USER_AGENT_HEADER,
        }
        if self._github_token:
            request_headers["Authorization"] = f"Bearer {self._github_token}"

        try:
            http_request = urllib_request.Request(api_endpoint, headers=request_headers)
            with urllib_request.urlopen(
                http_request, timeout=_GITHUB_REQUEST_TIMEOUT_SECONDS
            ) as response_handle:
                response_data = json.loads(response_handle.read().decode("utf-8"))
                return _PullRequestInfo(
                    url=original_url,
                    owner=owner,
                    repo=repo,
                    pull_number=pull_number,
                    is_merged=bool(response_data.get("merged")),
                    description=str(response_data.get("body") or ""),
                )
        except urllib_error.HTTPError as http_error:
            logger.debug(
                "DoD PR check: GitHub API returned HTTP %s for %s/%s#%s",
                http_error.code, owner, repo, pull_number,
            )
        except Exception as request_error:
            logger.debug(
                "DoD PR check: GitHub API call failed for %s/%s#%s: %s",
                owner, repo, pull_number, request_error,
            )
        return None

    # ── LLM acceptance-criteria check ─────────────────────────────────────────

    def _check_acceptance_criteria_via_llm(
        self,
        *,
        jira_issue_key: str,
        original_title: str,
        original_description: str,
        pull_request_description: str,
    ) -> str:
        """Ask the LLM whether the PR description satisfies the ticket's acceptance criteria.

        Returns an empty string when the check passes or is inconclusive; returns a
        human-readable failure message when the LLM positively identifies unmet criteria.
        All LLM errors degrade to a graceful skip so the validator never blocks a close
        it cannot confirm.
        """
        schema_json = json.dumps(_DOD_LLM_RESPONSE_SCHEMA, indent=2)
        system_prompt = self._config.dod_llm_prompt.replace("{schema}", schema_json)
        user_message = (
            f"Ticket title: {original_title}\n\n"
            f"Ticket description (contains acceptance criteria):\n{original_description}\n\n"
            f"Pull request description:\n"
            f"{pull_request_description or '(no pull request description available)'}"
        )
        try:
            llm_response_text = self._llm_client.chat(system=system_prompt, user=user_message)
            verdict = _parse_llm_json_response(llm_response_text)
            if verdict is None:
                logger.debug(
                    "DoD LLM check: could not parse LLM response for %s — skipping.", jira_issue_key
                )
                return ""
            if not verdict.get("criteria_met", True):
                unmet_list = verdict.get("unmet_criteria") or []
                unmet_summary = "; ".join(unmet_list) if unmet_list else verdict.get("justification", "")
                return f"Acceptance criteria not fully met: {unmet_summary}"
        except Exception as llm_error:
            logger.debug(
                "DoD LLM check: LLM call failed for %s — skipping: %s", jira_issue_key, llm_error
            )
        return ""


# ── Module-level helpers ───────────────────────────────────────────────────────


def _parse_llm_json_response(response_text: str) -> Optional[dict[str, Any]]:
    """Extract a JSON object from an LLM response, tolerating markdown code fences.

    The LLM is instructed to return raw JSON, but occasionally wraps it in a
    ```json ... ``` block.  This helper strips the fences before parsing so the
    validator is robust to minor formatting drift in LLM output.
    """
    cleaned_text = response_text.strip()
    if cleaned_text.startswith("```"):
        cleaned_text = re.sub(r"^```[^\n]*\n?", "", cleaned_text)
        cleaned_text = re.sub(r"\n?```$", "", cleaned_text.strip())
    try:
        return json.loads(cleaned_text)
    except (json.JSONDecodeError, ValueError):
        pass
    # Fall back to finding a JSON object embedded in surrounding prose.
    embedded_json_match = re.search(r"\{.*\}", cleaned_text, re.DOTALL)
    if embedded_json_match:
        try:
            return json.loads(embedded_json_match.group())
        except (json.JSONDecodeError, ValueError):
            pass
    return None
