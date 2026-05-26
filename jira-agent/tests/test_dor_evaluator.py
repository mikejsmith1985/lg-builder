"""
Unit tests for the Definition of Ready evaluator.
All tests use mocked Jira issue dicts — no live Jira connection required.
"""

import pytest
from agent.dor_evaluator import evaluate_issue_for_readiness


# ── Test Fixtures ──

def build_minimal_passing_issue(issue_key: str = "PROJ-1") -> dict:
    """Build the minimum Jira issue dict that passes all REQUIRED DoR criteria."""
    return {
        "key": issue_key,
        "fields": {
            "summary": "Implement user authentication flow with OAuth2",
            "description": (
                "This ticket covers the implementation of OAuth2 login for the web application. "
                "Acceptance Criteria: User can log in with valid credentials. "
                "User sees an error message when credentials are invalid. "
                "Session expires after 30 minutes of inactivity."
            ),
            "issuetype": {"name": "Story"},
            "priority": {"name": "High"},
            "assignee": {"displayName": "Jane Smith"},
            "customfield_10016": 5,  # story points
        },
    }


def build_empty_issue(issue_key: str = "PROJ-2") -> dict:
    """Build a Jira issue with no meaningful fields set."""
    return {
        "key": issue_key,
        "fields": {
            "summary": "",
            "description": None,
            "issuetype": {"name": "Task"},
            "priority": None,
            "assignee": None,
            "customfield_10016": None,
        },
    }


# ── DoR Evaluation Tests ──

class TestDoREvaluationOverallResult:
    """Tests for the overall is_ready flag on a DoR evaluation."""

    def test_fully_populated_issue_is_ready(self):
        """A well-formed issue with all required fields should pass DoR."""
        issue_data = build_minimal_passing_issue()
        evaluation_result = evaluate_issue_for_readiness(issue_data)
        assert evaluation_result.is_ready is True

    def test_empty_issue_is_not_ready(self):
        """An issue with no meaningful fields should fail DoR."""
        issue_data = build_empty_issue()
        evaluation_result = evaluate_issue_for_readiness(issue_data)
        assert evaluation_result.is_ready is False

    def test_issue_key_is_preserved_in_result(self):
        """The evaluation result should carry the original issue key."""
        issue_data = build_minimal_passing_issue(issue_key="TEST-99")
        evaluation_result = evaluate_issue_for_readiness(issue_data)
        assert evaluation_result.issue_key == "TEST-99"


class TestSummaryEvaluation:
    """Tests for the summary quality criterion."""

    def test_descriptive_summary_passes(self):
        """A specific, non-vague summary should pass."""
        issue_data = build_minimal_passing_issue()
        issue_data["fields"]["summary"] = "Add rate limiting to the payment API endpoint"
        result = evaluate_issue_for_readiness(issue_data)
        summary_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dor-summary")
        assert summary_result.is_passing is True

    def test_vague_summary_fails(self):
        """A summary matching a vague pattern should fail."""
        issue_data = build_minimal_passing_issue()
        issue_data["fields"]["summary"] = "Bug fix"
        result = evaluate_issue_for_readiness(issue_data)
        summary_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dor-summary")
        assert summary_result.is_passing is False

    def test_empty_summary_fails(self):
        """An empty summary should fail."""
        issue_data = build_minimal_passing_issue()
        issue_data["fields"]["summary"] = ""
        result = evaluate_issue_for_readiness(issue_data)
        summary_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dor-summary")
        assert summary_result.is_passing is False


class TestDescriptionEvaluation:
    """Tests for the description presence criterion."""

    def test_short_description_fails(self):
        """A description shorter than the minimum threshold should fail."""
        issue_data = build_minimal_passing_issue()
        issue_data["fields"]["description"] = "Short."
        result = evaluate_issue_for_readiness(issue_data)
        desc_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dor-description")
        assert desc_result.is_passing is False

    def test_no_description_fails(self):
        """A None description should fail."""
        issue_data = build_minimal_passing_issue()
        issue_data["fields"]["description"] = None
        result = evaluate_issue_for_readiness(issue_data)
        desc_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dor-description")
        assert desc_result.is_passing is False


class TestAcceptanceCriteriaEvaluation:
    """Tests for the acceptance criteria presence criterion."""

    def test_description_with_acceptance_criteria_passes(self):
        """A description containing 'acceptance criteria' should pass."""
        issue_data = build_minimal_passing_issue()
        issue_data["fields"]["description"] = (
            "This story implements the login page. "
            "Acceptance Criteria: User can log in with valid credentials. "
            "User sees error message with invalid credentials."
        )
        result = evaluate_issue_for_readiness(issue_data)
        ac_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dor-acceptance-criteria")
        assert ac_result.is_passing is True

    def test_description_without_acceptance_criteria_fails(self):
        """A description with no AC keywords should fail."""
        issue_data = build_minimal_passing_issue()
        issue_data["fields"]["description"] = "This is a description with no keywords about readiness or completeness at all."
        result = evaluate_issue_for_readiness(issue_data)
        ac_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dor-acceptance-criteria")
        assert ac_result.is_passing is False


class TestStoryPointsEvaluation:
    """Tests for the story points criterion."""

    def test_story_points_set_passes(self):
        """An issue with story points set should pass."""
        issue_data = build_minimal_passing_issue()
        issue_data["fields"]["customfield_10016"] = 3
        result = evaluate_issue_for_readiness(issue_data)
        sp_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dor-story-points")
        assert sp_result.is_passing is True

    def test_no_story_points_fails(self):
        """An issue with no story points should fail."""
        issue_data = build_minimal_passing_issue()
        issue_data["fields"]["customfield_10016"] = None
        result = evaluate_issue_for_readiness(issue_data)
        sp_result = next(r for r in result.criterion_results if r.criterion.criterion_id == "dor-story-points")
        assert sp_result.is_passing is False
