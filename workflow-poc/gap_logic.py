"""
Core question generation logic for the Requirements Gap Agent.

This module converts missing Definition of Ready criteria into concise, non-duplicative
clarification questions for Product Owner follow-up.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

from admin_console_models import GapQuestionTemplateDefinition, WorkflowRuleSetDefinition


MAX_CLARIFICATION_QUESTIONS = 4
DEFAULT_GAP_FALLBACK_QUESTION = (
    "What additional business context, edge cases, permissions, or workflow details are needed "
    "to make this request implementation-ready?"
)


@dataclass(frozen=True)
class GapQuestionTemplate:
    """Question template and evidence keywords for one missing criterion."""

    criterion_name: str
    question_text: str
    existing_info_keywords: tuple[str, ...]


QUESTION_TEMPLATE_BY_CRITERION: dict[str, GapQuestionTemplate] = {
    "Business Value": GapQuestionTemplate(
        criterion_name="Business Value",
        question_text=(
            "What specific business impact should this change deliver, and how will success be measured?"
        ),
        existing_info_keywords=("business value", "business impact", "roi", "savings", "revenue"),
    ),
    "User Persona": GapQuestionTemplate(
        criterion_name="User Persona",
        question_text=(
            "Which primary user role owns this workflow, and what permission boundaries apply to that role?"
        ),
        existing_info_keywords=("as a ", "as an ", "user persona", "stakeholder", "role"),
    ),
    "Acceptance Criteria": GapQuestionTemplate(
        criterion_name="Acceptance Criteria",
        question_text=(
            "What testable outcomes are required, including edge cases across the workflow path?"
        ),
        existing_info_keywords=("acceptance criteria", "given", "when", "then", "testable"),
    ),
    "System Constraints": GapQuestionTemplate(
        criterion_name="System Constraints",
        question_text=(
            "What system dependencies, permissions, or integration constraints must be respected?"
        ),
        existing_info_keywords=(
            "dependency",
            "constraint",
            "integration",
            "api",
            "permission",
        ),
    ),
}


def _convert_workflow_gap_template(
    workflow_gap_template: GapQuestionTemplateDefinition,
) -> GapQuestionTemplate:
    return GapQuestionTemplate(
        criterion_name=workflow_gap_template.criterion_name,
        question_text=workflow_gap_template.question_text,
        existing_info_keywords=workflow_gap_template.existing_info_keywords,
    )


def _contains_any_keyword(text_to_search: str, keyword_candidates: Iterable[str]) -> bool:
    return any(keyword_candidate in text_to_search for keyword_candidate in keyword_candidates)


class RequirementsGapQuestionGenerator:
    """Generate high-value clarification questions from missing requirements."""

    def __init__(
        self,
        question_template_by_criterion: dict[str, GapQuestionTemplate] | None = None,
        workflow_rule_set: WorkflowRuleSetDefinition | None = None,
    ):
        if workflow_rule_set is not None:
            self.question_template_by_criterion = {
                template_definition.criterion_name: _convert_workflow_gap_template(template_definition)
                for template_definition in workflow_rule_set.gap_question_templates
            }
            self.max_clarification_questions = workflow_rule_set.gap_max_questions
            self.fallback_question = workflow_rule_set.gap_fallback_question
            return

        self.question_template_by_criterion = (
            question_template_by_criterion or QUESTION_TEMPLATE_BY_CRITERION
        )
        self.max_clarification_questions = MAX_CLARIFICATION_QUESTIONS
        self.fallback_question = DEFAULT_GAP_FALLBACK_QUESTION

    def generate_questions(
        self,
        ticket_title: str,
        ticket_description: str,
        missing_criteria: Sequence[str],
    ) -> list[str]:
        del ticket_title  # Title may inform future ranking but is not required for deterministic prompts.
        normalized_ticket_text = ticket_description.lower()
        clarification_questions: list[str] = []

        for missing_criterion in missing_criteria:
            question_template = self.question_template_by_criterion.get(missing_criterion)
            if question_template is None:
                continue

            has_existing_information = _contains_any_keyword(
                normalized_ticket_text, question_template.existing_info_keywords
            )
            if has_existing_information:
                continue

            clarification_questions.append(question_template.question_text)
            if len(clarification_questions) >= self.max_clarification_questions:
                break

        if clarification_questions:
            return clarification_questions

        if missing_criteria:
            return [self.fallback_question]

        return []
