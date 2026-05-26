"""
Evaluation reporter — formats DoR and DoD evaluation results into a structured
Jira comment and optionally posts it back to the issue via JiraClient.
"""

from datetime import datetime, timezone
from typing import Optional

from .criteria import CriterionSeverity
from .dor_evaluator import DoREvaluationResult
from .dod_evaluator import DoDEvaluationResult
from .jira_client import JiraClient


PASSING_ICON = "✅"
FAILING_REQUIRED_ICON = "❌"
FAILING_RECOMMENDED_ICON = "⚠️"
AGENT_SIGNATURE = "_Evaluated by the Jira DoR/DoD Agent — [ai-transformation-vision](https://github.com/danbridgellc/ai-transformation-vision)_"


def format_dor_comment(evaluation_result: DoREvaluationResult) -> str:
    """
    Format a Definition of Ready evaluation result as a Jira-compatible
    markdown comment string. Ready to be posted directly to an issue.
    """
    overall_status = f"{PASSING_ICON} **READY FOR SPRINT**" if evaluation_result.is_ready else f"{FAILING_REQUIRED_ICON} **NOT READY — Action Required**"
    score_summary = f"{evaluation_result.count_passing()}/{len(evaluation_result.criterion_results)} criteria passing"
    evaluation_timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    header_lines = [
        "## 📋 Definition of Ready Evaluation",
        f"**Issue:** {evaluation_result.issue_key} — _{evaluation_result.issue_summary}_",
        f"**Result:** {overall_status}",
        f"**Score:** {score_summary}",
        f"**Evaluated:** {evaluation_timestamp}",
        "",
        "---",
        "",
        "### Criteria Results",
        "",
    ]

    criteria_lines = []
    for criterion_result in evaluation_result.criterion_results:
        row_icon = _select_result_icon(criterion_result.is_passing, criterion_result.criterion.severity)
        severity_label = "_(required)_" if criterion_result.criterion.severity == CriterionSeverity.REQUIRED else "_(recommended)_"
        criteria_lines.append(f"{row_icon} **{criterion_result.criterion.description}** {severity_label}")
        criteria_lines.append(f"   → {criterion_result.actual_value}")
        if not criterion_result.is_passing:
            criteria_lines.append(f"   💡 _{criterion_result.criterion.guidance}_")
        criteria_lines.append("")

    footer_lines = ["---", "", AGENT_SIGNATURE]
    return "\n".join(header_lines + criteria_lines + footer_lines)


def format_dod_comment(evaluation_result: DoDEvaluationResult) -> str:
    """
    Format a Definition of Done evaluation result as a Jira-compatible
    markdown comment string.
    """
    overall_status = f"{PASSING_ICON} **DONE — All required criteria met**" if evaluation_result.is_done else f"{FAILING_REQUIRED_ICON} **NOT DONE — Required criteria missing**"
    score_summary = f"{evaluation_result.count_passing()}/{len(evaluation_result.criterion_results)} criteria passing"
    evaluation_timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    header_lines = [
        "## ✔️ Definition of Done Evaluation",
        f"**Issue:** {evaluation_result.issue_key} — _{evaluation_result.issue_summary}_",
        f"**Result:** {overall_status}",
        f"**Score:** {score_summary}",
        f"**Evaluated:** {evaluation_timestamp}",
        "",
        "---",
        "",
        "### Criteria Results",
        "",
    ]

    criteria_lines = []
    for criterion_result in evaluation_result.criterion_results:
        row_icon = _select_result_icon(criterion_result.is_passing, criterion_result.criterion.severity)
        severity_label = "_(required)_" if criterion_result.criterion.severity == CriterionSeverity.REQUIRED else "_(recommended)_"
        criteria_lines.append(f"{row_icon} **{criterion_result.criterion.description}** {severity_label}")
        criteria_lines.append(f"   → {criterion_result.actual_value}")
        if not criterion_result.is_passing:
            criteria_lines.append(f"   💡 _{criterion_result.criterion.guidance}_")
        criteria_lines.append("")

    footer_lines = ["---", "", AGENT_SIGNATURE]
    return "\n".join(header_lines + criteria_lines + footer_lines)


def post_dor_evaluation(
    evaluation_result: DoREvaluationResult,
    jira_client: JiraClient,
    should_post_comment: bool = True,
) -> Optional[dict]:
    """
    Format and optionally post a DoR evaluation comment to the Jira issue.
    Returns the Jira comment object if posted, or None if dry-run mode.
    """
    formatted_comment = format_dor_comment(evaluation_result)
    if not should_post_comment:
        return None
    return jira_client.post_evaluation_comment(evaluation_result.issue_key, formatted_comment)


def post_dod_evaluation(
    evaluation_result: DoDEvaluationResult,
    jira_client: JiraClient,
    should_post_comment: bool = True,
) -> Optional[dict]:
    """
    Format and optionally post a DoD evaluation comment to the Jira issue.
    Returns the Jira comment object if posted, or None if dry-run mode.
    """
    formatted_comment = format_dod_comment(evaluation_result)
    if not should_post_comment:
        return None
    return jira_client.post_evaluation_comment(evaluation_result.issue_key, formatted_comment)


# ── Private Helpers ──

def _select_result_icon(is_passing: bool, criterion_severity: CriterionSeverity) -> str:
    """Return the appropriate status icon based on pass/fail and severity."""
    if is_passing:
        return PASSING_ICON
    if criterion_severity == CriterionSeverity.REQUIRED:
        return FAILING_REQUIRED_ICON
    return FAILING_RECOMMENDED_ICON
