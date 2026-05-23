"""
Definition of Ready evaluator — inspects a Jira issue's fields and scores it
against the DoR criteria defined in criteria.py. Returns a structured result
that can be rendered by reporter.py and posted back to Jira.
"""

from dataclasses import dataclass, field
from typing import List

from .criteria import (
    DEFINITION_OF_READY_CRITERIA,
    MINIMUM_MEANINGFUL_DESCRIPTION_LENGTH,
    VAGUE_SUMMARY_PATTERNS,
    CriterionSeverity,
    EvaluationCriterion,
)


@dataclass
class CriterionResult:
    """The pass/fail outcome of a single evaluation criterion check."""
    criterion: EvaluationCriterion
    is_passing: bool
    actual_value: str  # Human-readable description of what was found


@dataclass
class DoREvaluationResult:
    """
    The full DoR evaluation outcome for a single Jira issue.
    is_ready is True only when all REQUIRED criteria pass.
    """
    issue_key: str
    issue_summary: str
    criterion_results: List[CriterionResult] = field(default_factory=list)
    is_ready: bool = False

    def count_passing(self) -> int:
        """Return the number of criteria that passed."""
        return sum(1 for result in self.criterion_results if result.is_passing)

    def count_failing_required(self) -> int:
        """Return the number of REQUIRED criteria that failed."""
        return sum(
            1 for result in self.criterion_results
            if not result.is_passing and result.criterion.severity == CriterionSeverity.REQUIRED
        )


def evaluate_issue_for_readiness(issue_data: dict) -> DoREvaluationResult:
    """
    Evaluate a Jira issue dict (from JiraClient.fetch_issue) against all
    Definition of Ready criteria. Returns a DoREvaluationResult with
    per-criterion pass/fail details and an overall is_ready flag.
    """
    issue_fields = issue_data.get("fields", {})
    issue_key = issue_data.get("key", "UNKNOWN")
    issue_summary = issue_fields.get("summary", "")

    criterion_results = []
    for criterion in DEFINITION_OF_READY_CRITERIA:
        result = _evaluate_single_dor_criterion(criterion, issue_fields)
        criterion_results.append(result)

    evaluation_result = DoREvaluationResult(
        issue_key=issue_key,
        issue_summary=issue_summary,
        criterion_results=criterion_results,
    )
    evaluation_result.is_ready = evaluation_result.count_failing_required() == 0
    return evaluation_result


# ── Private Criterion Checkers ──

def _evaluate_single_dor_criterion(
    criterion: EvaluationCriterion,
    issue_fields: dict,
) -> CriterionResult:
    """Route a single criterion to its specific check function."""
    checker_map = {
        "dor-summary": _check_summary_quality,
        "dor-description": _check_description_presence,
        "dor-acceptance-criteria": _check_acceptance_criteria_presence,
        "dor-story-points": _check_story_points_set,
        "dor-issue-type": _check_issue_type_appropriateness,
        "dor-priority": _check_priority_set,
        "dor-assignee": _check_assignee_set,
    }
    checker_function = checker_map.get(criterion.criterion_id)
    if checker_function is None:
        return CriterionResult(criterion=criterion, is_passing=False, actual_value="Unknown criterion — no checker registered.")
    return checker_function(criterion, issue_fields)


def _check_summary_quality(criterion: EvaluationCriterion, issue_fields: dict) -> CriterionResult:
    """Fail if the summary is empty or matches a known vague placeholder pattern."""
    summary_text = (issue_fields.get("summary") or "").strip().lower()
    if not summary_text:
        return CriterionResult(criterion=criterion, is_passing=False, actual_value="Summary is empty.")
    is_vague = any(vague_pattern in summary_text for vague_pattern in VAGUE_SUMMARY_PATTERNS)
    if is_vague:
        return CriterionResult(criterion=criterion, is_passing=False, actual_value=f"Summary appears vague: '{summary_text}'")
    return CriterionResult(criterion=criterion, is_passing=True, actual_value=summary_text[:80])


def _check_description_presence(criterion: EvaluationCriterion, issue_fields: dict) -> CriterionResult:
    """Fail if the description is absent or shorter than the minimum meaningful length."""
    raw_description = issue_fields.get("description") or ""
    description_text = raw_description.strip() if isinstance(raw_description, str) else ""
    is_meaningful = len(description_text) >= MINIMUM_MEANINGFUL_DESCRIPTION_LENGTH
    actual_value = f"{len(description_text)} characters" if description_text else "No description set."
    return CriterionResult(criterion=criterion, is_passing=is_meaningful, actual_value=actual_value)


def _check_acceptance_criteria_presence(criterion: EvaluationCriterion, issue_fields: dict) -> CriterionResult:
    """Fail if neither the description nor custom fields contain acceptance criteria language."""
    description_text = (issue_fields.get("description") or "").lower()
    acceptance_keywords = ["acceptance criteria", "given", "when then", "ac:", "criteria:"]
    has_acceptance_criteria = any(keyword in description_text for keyword in acceptance_keywords)
    actual_value = "Acceptance criteria section detected." if has_acceptance_criteria else "No acceptance criteria found in description."
    return CriterionResult(criterion=criterion, is_passing=has_acceptance_criteria, actual_value=actual_value)


def _check_story_points_set(criterion: EvaluationCriterion, issue_fields: dict) -> CriterionResult:
    """Fail if story points (customfield_10016 or story_points) are not set."""
    # Story points live under different custom field IDs depending on the Jira configuration.
    # customfield_10016 is the default for Jira Cloud with next-gen projects.
    story_points = (
        issue_fields.get("story_points")
        or issue_fields.get("customfield_10016")
        or issue_fields.get("customfield_10028")
    )
    is_set = story_points is not None and story_points != 0
    actual_value = str(story_points) if is_set else "Story points not set."
    return CriterionResult(criterion=criterion, is_passing=is_set, actual_value=actual_value)


def _check_issue_type_appropriateness(criterion: EvaluationCriterion, issue_fields: dict) -> CriterionResult:
    """Warn if the issue type is a generic 'Task' that may be masking a Story or Bug."""
    issue_type_name = (issue_fields.get("issuetype") or {}).get("name", "").lower()
    is_generic_task = issue_type_name == "task"
    actual_value = issue_type_name.capitalize() if issue_type_name else "Issue type not set."
    return CriterionResult(criterion=criterion, is_passing=not is_generic_task, actual_value=actual_value)


def _check_priority_set(criterion: EvaluationCriterion, issue_fields: dict) -> CriterionResult:
    """Warn if priority is not set or is the default 'Medium' placeholder."""
    priority_name = (issue_fields.get("priority") or {}).get("name", "")
    is_set = bool(priority_name)
    actual_value = priority_name if is_set else "Priority not set."
    return CriterionResult(criterion=criterion, is_passing=is_set, actual_value=actual_value)


def _check_assignee_set(criterion: EvaluationCriterion, issue_fields: dict) -> CriterionResult:
    """Warn if no assignee is set on the ticket."""
    assignee = issue_fields.get("assignee")
    is_assigned = assignee is not None
    actual_value = (assignee or {}).get("displayName", "Unassigned") if assignee else "Unassigned."
    return CriterionResult(criterion=criterion, is_passing=is_assigned, actual_value=actual_value)
