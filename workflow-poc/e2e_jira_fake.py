"""Deterministic in-memory Jira issue creator for hermetic end-to-end tests.

The end-to-end pytest suites already mock Discord (fake bot tokens / channel IDs); this
provides the equivalent stand-in for the Jira layer so those suites never make a live
Jira API call. Hitting a real Jira from the default test run is fragile by design: it
needs real credentials, depends on the network and on ambient ``JIRA_*`` environment
variables leaking in from other tests, and creates real issues in a live project on every
run. True live verification is covered separately by the gated live harness.

This stand-in mirrors the return contract of
``jira_integration.JiraIssueCreator.create_issue_from_workflow`` so it can be assigned to
``JiraAgentService.jira_issue_creator`` and be used transparently in place of the real one.
"""

from __future__ import annotations

from typing import Any, Optional


class FakeJiraIssueCreator:
    """Return deterministic Jira issue identifiers without making any network call."""

    def __init__(self, default_project_key: str = "ACRP"):
        self._default_project_key = default_project_key
        self._created_issue_count = 0

    def create_issue_from_workflow(
        self,
        jira_content: dict[str, Any],
        normalized_ticket: dict[str, Any],
        project_key: Optional[str] = None,
        field_configs: Optional[list] = None,
    ) -> dict[str, Any]:
        """Produce a fake but well-formed issue-creation result for the given content."""
        del field_configs  # fake ignores per-field overrides; real creator applies them
        self._created_issue_count += 1
        resolved_project_key = project_key or self._default_project_key
        issue_id = f"{resolved_project_key}-{self._created_issue_count}"
        return {
            "jira_issue_id": issue_id,
            "jira_issue_url": f"https://jira.invalid/browse/{issue_id}",
            "mapped_fields": {"project": {"key": resolved_project_key}},
        }
