"""
Core question generation logic for the Requirements Gap Agent.

This module converts missing Definition of Ready criteria into concise, non-duplicative
clarification questions for Product Owner follow-up.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

from admin_console_models import GapQuestionTemplateDefinition, WorkflowRuleSetDefinition

logger = logging.getLogger(__name__)

# LLM prompt for generating ticket-specific clarification questions.
# The model receives the actual ticket content so its questions reference the real
# work being requested rather than repeating generic DoR boilerplate.
_LLM_GAP_QUESTION_PROMPT = (
    "You are a senior business analyst reviewing a software development intake ticket.\n\n"
    "Ticket Title: {title}\n"
    "Ticket Description: {description}\n\n"
    "The Definition of Ready check found these criteria are NOT yet satisfied:\n"
    "{criteria_list}\n\n"
    "Write up to {count} specific clarification questions for the Product Owner.\n"
    "Each question must:\n"
    "- Directly reference details from this specific ticket (not be generic)\n"
    "- Target one of the unsatisfied criteria listed above\n"
    "- Be answerable in 1-3 sentences by the person who requested the work\n"
    "- Give the development team enough information to begin implementation once answered\n\n"
    "Return a numbered list only — no preamble, no explanation, nothing else:\n"
    "1. [question]\n"
    "2. [question]\n"
)


MAX_CLARIFICATION_QUESTIONS = 4
DEFAULT_GAP_FALLBACK_QUESTION = (
    "What additional business context, edge cases, permissions, or workflow details are needed "
    "to make this request implementation-ready?"
)

# Appended to the gap-question prompt on a follow-up round so the model treats the request as a
# CONVERSATION: it sees what was already asked and answered and refines its questions toward the
# details still genuinely missing, rather than re-asking the same questions the PO already addressed.
_LLM_GAP_FOLLOWUP_TEMPLATE = (
    "\nThis is a FOLLOW-UP round in an ongoing clarification conversation.\n"
    "You already asked the Product Owner these questions:\n"
    "{prior_questions}\n\n"
    "The Product Owner responded:\n"
    "{prior_answers}\n\n"
    "Do NOT repeat questions the Product Owner has already answered. Ask ONLY about details that "
    "are STILL genuinely missing or ambiguous after their response. If their response now provides "
    "everything needed, return an empty list.\n"
)


def _build_gap_followup_context(prior_questions: Sequence[str], prior_answers: str) -> str:
    """Render the follow-up conversation context, or '' when this is the first round.

    Returns an empty string when there is no prior conversation so first-round prompts stay
    unchanged; otherwise returns the rendered follow-up instructions for the LLM.
    """
    has_prior_conversation = bool(prior_questions) or bool((prior_answers or "").strip())
    if not has_prior_conversation:
        return ""
    rendered_prior_questions = "\n".join(f"- {question}" for question in prior_questions) or "- (none recorded)"
    return _LLM_GAP_FOLLOWUP_TEMPLATE.format(
        prior_questions=rendered_prior_questions,
        prior_answers=(prior_answers or "").strip() or "(no answer recorded)",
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
            loaded_templates = {
                template_definition.criterion_name: _convert_workflow_gap_template(template_definition)
                for template_definition in workflow_rule_set.gap_question_templates
            }
            # Fall back to the built-in templates when the stored rule set has none — this
            # prevents a stale or empty DB config from silently collapsing all questions
            # to the single catch-all fallback.
            self.question_template_by_criterion = loaded_templates or QUESTION_TEMPLATE_BY_CRITERION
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
        prior_questions: Sequence[str] = (),
        prior_answers: str = "",
    ) -> list[str]:
        # The deterministic template generator keys purely off the still-missing criteria, so the
        # follow-up conversation context is accepted (for signature parity with the LLM generator)
        # but not used here — the criteria already shrink as the description gains PO answers.
        del ticket_title, prior_questions, prior_answers
        # Title may inform future ranking but is not required for deterministic prompts.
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


def _parse_numbered_question_list(raw_text: str, max_questions: int) -> list[str]:
    """Extract numbered items from an LLM response into a clean question list."""
    questions: list[str] = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        # Match lines that start with a number followed by . or ) e.g. "1." "2)"
        match = re.match(r"^\d+[.)]\s+(.+)$", stripped)
        if match:
            question_text = match.group(1).strip()
            if question_text:
                questions.append(question_text)
        if len(questions) >= max_questions:
            break
    return questions


class LlmGapQuestionGenerator:
    """Generate ticket-specific clarification questions by reasoning over the actual content.

    Unlike the template-based generator, this class asks an LLM to read the ticket title
    and description and produce questions that name the real work being requested rather
    than repeating generic DoR boilerplate. Falls back to template-based generation when
    the LLM call fails or the response cannot be parsed.
    """

    def __init__(
        self,
        llm_text_client: Any,
        max_questions: int = MAX_CLARIFICATION_QUESTIONS,
        template_fallback: RequirementsGapQuestionGenerator | None = None,
        question_prompt_template: str | None = None,
    ):
        self.llm_text_client = llm_text_client
        self.max_clarification_questions = max_questions
        self._template_fallback = template_fallback or RequirementsGapQuestionGenerator()
        self._question_prompt_template = question_prompt_template or _LLM_GAP_QUESTION_PROMPT

    def generate_questions(
        self,
        ticket_title: str,
        ticket_description: str,
        missing_criteria: Sequence[str],
        prior_questions: Sequence[str] = (),
        prior_answers: str = "",
    ) -> list[str]:
        """Return LLM-generated questions tailored to this ticket, or template fallback.

        On a follow-up round, prior_questions / prior_answers are woven into the prompt so the
        model refines its questions toward what is still missing instead of re-asking answered ones.
        """
        if not missing_criteria:
            return []

        criteria_list = "\n".join(f"- {criterion}" for criterion in missing_criteria)
        prompt = self._question_prompt_template.format(
            title=ticket_title,
            description=ticket_description,
            criteria_list=criteria_list,
            count=self.max_clarification_questions,
        )
        followup_context = _build_gap_followup_context(prior_questions, prior_answers)
        if followup_context:
            prompt = f"{prompt}{followup_context}"
        try:
            raw_response = self.llm_text_client.generate_text(prompt)
            questions = _parse_numbered_question_list(raw_response, self.max_clarification_questions)
            if questions:
                logger.info(
                    "LLM generated %d gap question(s) for ticket '%s'.",
                    len(questions),
                    ticket_title,
                )
                return questions
            logger.warning(
                "LLM gap response could not be parsed for ticket '%s'; falling back to templates.",
                ticket_title,
            )
        except Exception as llm_error:
            logger.warning(
                "LLM gap question generation failed for ticket '%s' (%s); falling back to templates.",
                ticket_title,
                llm_error,
            )

        return self._template_fallback.generate_questions(
            ticket_title, ticket_description, missing_criteria, prior_questions, prior_answers
        )
