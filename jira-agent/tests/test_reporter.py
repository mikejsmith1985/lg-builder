"""
Unit tests for the evaluation reporter.
Verifies that formatted comments contain expected content for both DoR and DoD results.
"""

from agent.criteria import DEFINITION_OF_READY_CRITERIA, DEFINITION_OF_DONE_CRITERIA
from agent.dor_evaluator import DoREvaluationResult, CriterionResult as DoRCriterionResult
from agent.dod_evaluator import DoDEvaluationResult, CriterionResult as DoDCriterionResult
from agent.reporter import format_dor_comment, format_dod_comment


def build_passing_dor_result() -> DoREvaluationResult:
    """Build a DoR result where all criteria pass."""
    criterion_results = [
        DoRCriterionResult(criterion=criterion, is_passing=True, actual_value="Sample value")
        for criterion in DEFINITION_OF_READY_CRITERIA
    ]
    return DoREvaluationResult(
        issue_key="PROJ-1",
        issue_summary="Sample issue",
        criterion_results=criterion_results,
        is_ready=True,
    )


def build_failing_dor_result() -> DoREvaluationResult:
    """Build a DoR result where the first criterion fails."""
    criterion_results = [
        DoRCriterionResult(criterion=criterion, is_passing=(idx > 0), actual_value="Sample value")
        for idx, criterion in enumerate(DEFINITION_OF_READY_CRITERIA)
    ]
    return DoREvaluationResult(
        issue_key="PROJ-2",
        issue_summary="Failing issue",
        criterion_results=criterion_results,
        is_ready=False,
    )


class TestDoRCommentFormatting:
    """Tests for DoR comment formatting."""

    def test_passing_comment_contains_ready_label(self):
        """A passing DoR result should include 'READY FOR SPRINT' in the comment."""
        passing_result = build_passing_dor_result()
        comment_text = format_dor_comment(passing_result)
        assert "READY FOR SPRINT" in comment_text

    def test_failing_comment_contains_not_ready_label(self):
        """A failing DoR result should include 'NOT READY' in the comment."""
        failing_result = build_failing_dor_result()
        comment_text = format_dor_comment(failing_result)
        assert "NOT READY" in comment_text

    def test_comment_contains_issue_key(self):
        """The formatted comment should include the issue key."""
        passing_result = build_passing_dor_result()
        comment_text = format_dor_comment(passing_result)
        assert "PROJ-1" in comment_text

    def test_failing_comment_includes_guidance(self):
        """Failing criteria should include guidance text in the comment."""
        failing_result = build_failing_dor_result()
        comment_text = format_dor_comment(failing_result)
        assert "💡" in comment_text

    def test_comment_contains_agent_signature(self):
        """Every comment should include the agent signature line."""
        passing_result = build_passing_dor_result()
        comment_text = format_dor_comment(passing_result)
        assert "ai-transformation-vision" in comment_text
