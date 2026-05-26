"""
Unit tests for the Definition of Done evaluator.
All tests use mocked Jira issue dicts — no live Jira connection required.
"""

import pytest
from agent.dod_evaluator import evaluate_issue_for_completion


def build_passing_done_issue(issue_key: str = "PROJ-10") -> dict:
    """Build a Jira issue dict that represents a fully completed ticket."""
    return {
        "key": issue_key,
        "fields": {
            "summary": "Implement OAuth2 login — DONE",
            "status": {
                "name": "Done",
                "statusCategory": {"key": "done"},
            },
            "resolution": {"name": "Fixed"},
            "description": "Implementation notes: Deployed OAuth2 via Auth0. Resolved by switching to PKCE flow.",
        },
    }


def build_open_issue(issue_key: str = "PROJ-11") -> dict:
    """Build a Jira issue dict that is still in progress."""
    return {
        "key": issue_key,
        "fields": {
            "summary": "Still in progress",
            "status": {
                "name": "In Progress",
                "statusCategory": {"key": "indeterminate"},
            },
            "resolution": None,
            "description": "Work in progress.",
        },
    }


class TestDoDEvaluationOverallResult:
    """Tests for the overall is_done flag."""

    def test_closed_resolved_issue_is_done(self):
        """A closed, resolved issue with no open subtasks should pass DoD."""
        issue_data = build_passing_done_issue()
        result = evaluate_issue_for_completion(issue_data, remote_links=[{"url": "https://github.com/pr/1"}], subtasks=[])
        assert result.is_done is True

    def test_open_issue_is_not_done(self):
        """An open, unresolved issue should fail DoD."""
        issue_data = build_open_issue()
        result = evaluate_issue_for_completion(issue_data, remote_links=[], subtasks=[])
        assert result.is_done is False


class TestStatusEvaluation:
    """Tests for the status criterion."""

    def test_done_status_passes(self):
        """An issue in 'done' status category should pass."""
        issue_data = build_passing_done_issue()
        result = evaluate_issue_for_completion(issue_data, remote_links=[], subtasks=[])
        status_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dod-status")
        assert status_result.is_passing is True

    def test_in_progress_status_fails(self):
        """An issue with 'indeterminate' status should fail."""
        issue_data = build_open_issue()
        result = evaluate_issue_for_completion(issue_data, remote_links=[], subtasks=[])
        status_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dod-status")
        assert status_result.is_passing is False


class TestOpenSubtasksEvaluation:
    """Tests for the open subtasks criterion."""

    def test_no_subtasks_passes(self):
        """An issue with no subtasks should pass this criterion."""
        issue_data = build_passing_done_issue()
        result = evaluate_issue_for_completion(issue_data, remote_links=[], subtasks=[])
        subtask_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dod-no-open-subtasks")
        assert subtask_result.is_passing is True

    def test_open_subtask_fails(self):
        """An issue with one open subtask should fail this criterion."""
        issue_data = build_passing_done_issue()
        open_subtask = {"fields": {"status": {"statusCategory": {"key": "new"}}}}
        result = evaluate_issue_for_completion(issue_data, remote_links=[], subtasks=[open_subtask])
        subtask_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dod-no-open-subtasks")
        assert subtask_result.is_passing is False

    def test_closed_subtask_passes(self):
        """An issue where all subtasks are done should pass."""
        issue_data = build_passing_done_issue()
        closed_subtask = {"fields": {"status": {"statusCategory": {"key": "done"}}}}
        result = evaluate_issue_for_completion(issue_data, remote_links=[], subtasks=[closed_subtask])
        subtask_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dod-no-open-subtasks")
        assert subtask_result.is_passing is True
