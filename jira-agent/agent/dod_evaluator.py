"""
Definition of Done evaluator — inspects a Jira issue's fields and scores it
against the DoD criteria defined in criteria.py. Returns a structured result
that reporter.py can render and post back to Jira.
"""

from dataclasses import dataclass, field
from typing import List

from .criteria import (
    DEFINITION_OF_DONE_CRITERIA,
    CriterionSeverity,
    EvaluationCriterion,
)


CLOSED_STATUS_CATEGORIES = {"done", "closed", "resolved"}
VALID_RESOLUTION_VALUES = {"fixed", "done", "resolved", "complete", "completed", "won't fix", "wontfix", "cannot reproduce"}


@dataclass
class CriterionResult:
    """The pass/fail outcome of a single DoD criterion check."""
    criterion: EvaluationCriterion
    is_passing: bool
    actual_value: str


@dataclass
class DoDEvaluationResult:
    """
    The full DoD evaluation outcome for a single Jira issue.
    is_done is True only when all REQUIRED criteria pass.
    """
    issue_key: str
    issue_summary: str
    criterion_results: List[CriterionResult] = field(default_factory=list)
    is_done: bool = False

    def count_passing(self) -> int:
        """Return the number of criteria that passed."""
        return sum(1 for result in self.criterion_results if result.is_passing)

    def count_failing_required(self) -> int:
        """Return the number of REQUIRED criteria that failed."""
        return sum(
            1 for result in self.criterion_results
            if not result.is_passing and result.criterion.severity == CriterionSeverity.REQUIRED
        )


def evaluate_issue_for_completion(
    issue_data: dict,
    remote_links: list,
    subtasks: list,
) -> DoDEvaluationResult:
    """
    Evaluate a Jira issue against all Definition of Done criteria.
    Requires the full issue dict plus remote_links and subtasks lists
    (fetched separately from JiraClient to keep this function pure).
    Returns a DoDEvaluationResult with per-criterion outcomes.
    """
    issue_fields = issue_data.get("fields", {})
    issue_key = issue_data.get("key", "UNKNOWN")
    issue_summary = issue_fields.get("summary", "")

    criterion_results = []
    for criterion in DEFINITION_OF_DONE_CRITERIA:
        result = _evaluate_single_dod_criterion(criterion, issue_fields, remote_links, subtasks)
        criterion_results.append(result)

    evaluation_result = DoDEvaluationResult(
        issue_key=issue_key,
        issue_summary=issue_summary,
        criterion_results=criterion_results,
    )
    evaluation_result.is_done = evaluation_result.count_failing_required() == 0
    return evaluation_result


# ── Private Criterion Checkers ──

def _evaluate_single_dod_criterion(
    criterion: EvaluationCriterion,
    issue_fields: dict,
    remote_links: list,
    subtasks: list,
) -> CriterionResult:
    """Route a single DoD criterion to its specific check function."""
    if criterion.criterion_id == "dod-status":
        return _check_status_is_closed(criterion, issue_fields)
    if criterion.criterion_id == "dod-resolution":
        return _check_resolution_is_set(criterion, issue_fields)
    if criterion.criterion_id == "dod-description-updated":
        return _check_description_has_implementation_notes(criterion, issue_fields)
    if criterion.criterion_id == "dod-no-open-subtasks":
        return _check_no_open_subtasks(criterion, subtasks)
    if criterion.criterion_id == "dod-linked-pr":
        return _check_remote_links_exist(criterion, remote_links, issue_fields)
    return CriterionResult(criterion=criterion, is_passing=False, actual_value="Unknown criterion — no checker registered.")


def _check_status_is_closed(criterion: EvaluationCriterion, issue_fields: dict) -> CriterionResult:
    """Fail if the issue status category is not 'done' or equivalent."""
    status_category = (
        (issue_fields.get("status") or {})
        .get("statusCategory", {})
        .get("key", "")
        .lower()
    )
    status_name = (issue_fields.get("status") or {}).get("name", "Unknown")
    is_closed = status_category in CLOSED_STATUS_CATEGORIES
    actual_value = f"Status: {status_name} (category: {status_category})"
    return CriterionResult(criterion=criterion, is_passing=is_closed, actual_value=actual_value)


def _check_resolution_is_set(criterion: EvaluationCriterion, issue_fields: dict) -> CriterionResult:
    """Fail if no resolution has been set on the issue."""
    resolution_name = (issue_fields.get("resolution") or {}).get("name", "").lower()
    is_resolved = resolution_name in VALID_RESOLUTION_VALUES
    actual_value = resolution_name.capitalize() if resolution_name else "Resolution not set."
    return CriterionResult(criterion=criterion, is_passing=is_resolved, actual_value=actual_value)


def _check_description_has_implementation_notes(criterion: EvaluationCriterion, issue_fields: dict) -> CriterionResult:
    """Warn if the description doesn't appear to contain implementation notes or updates."""
    description_text = (issue_fields.get("description") or "").lower()
    implementation_keywords = ["implemented", "solution", "fix:", "resolved by", "approach:", "notes:", "deployed"]
    has_implementation_notes = any(keyword in description_text for keyword in implementation_keywords)
    actual_value = "Implementation notes detected." if has_implementation_notes else "No implementation notes found in description."
    return CriterionResult(criterion=criterion, is_passing=has_implementation_notes, actual_value=actual_value)


def _check_no_open_subtasks(criterion: EvaluationCriterion, subtasks: list) -> CriterionResult:
    """Fail if any subtasks remain in an open (non-done) status."""
    open_subtasks = [
        subtask for subtask in subtasks
        if (subtask.get("fields", {}).get("status", {}).get("statusCategory", {}).get("key", "") != "done")
    ]
    has_open_subtasks = len(open_subtasks) > 0
    actual_value = (
        f"{len(open_subtasks)} open subtask(s) remaining." if has_open_subtasks
        else "All subtasks are closed."
    )
    return CriterionResult(criterion=criterion, is_passing=not has_open_subtasks, actual_value=actual_value)


def _check_remote_links_exist(criterion: EvaluationCriterion, remote_links: list, issue_fields: dict) -> CriterionResult:
    """Warn if no remote links (PRs, deployments, docs) are attached to the issue."""
    # Also check the description for inline PR references as a fallback
    description_text = (issue_fields.get("description") or "").lower()
    has_pr_in_description = any(ref in description_text for ref in ["github.com", "pull request", "pr #", "pr:", "/pull/"])
    has_remote_links = len(remote_links) > 0 or has_pr_in_description
    actual_value = (
        f"{len(remote_links)} remote link(s) attached." if has_remote_links
        else "No remote links or PR references found."
    )
    return CriterionResult(criterion=criterion, is_passing=has_remote_links, actual_value=actual_value)
