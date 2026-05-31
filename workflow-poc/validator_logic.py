"""
Core requirements validation logic for the Validator Agent service.

This module combines deterministic rule-based checks with optional LLM structured output
to enforce Definition of Ready decisions with consistent, typed responses.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Optional, Protocol, Sequence

from admin_console_models import (
    ValidationConstraintRuleDefinition,
    WorkflowRuleSetDefinition,
)
from pydantic import ValidationError

from schemas import DefinitionOfReadyCriteria, ValidationResult


MIN_WORD_COUNT_FOR_LLM_VALIDATION = 5
BUSINESS_VALUE_KEYWORDS = (
    "business value",
    "roi",
    "impact",
    "revenue",
    "cost",
    "savings",
    "customer trust",
    "efficiency",
    "productivity",
)
USER_PERSONA_KEYWORDS = (
    "as a ",
    "as an ",
    "persona",
    "stakeholder",
    "support specialist",
    "product owner",
)
ACCEPTANCE_CRITERIA_KEYWORDS = (
    "acceptance criteria",
    "shall",
    "must",
    "should",
    "given",
    "when",
    "then",
)
ACCEPTANCE_STRUCTURE_TOKENS = ("1)", "2)", "3)", "1.", "- ")


class StructuredValidationLlmClient(Protocol):
    """Protocol for LLM clients that return JSON-compatible validation payloads."""

    def generate_validation(self, prompt_text: str, schema_payload: dict[str, Any]) -> Any:
        """Generate validation output for a ticket using a JSON schema contract."""


@dataclass(frozen=True)
class ValidatorConstraintRule:
    """
    Represents one system-constraint rule that can be added, removed, or customized.

    Each rule declares when it is relevant and what evidence satisfies it.
    """

    rule_name: str
    relevance_keywords: tuple[str, ...]
    satisfaction_keywords: tuple[str, ...]
    missing_reason: str


DEFAULT_CONSTRAINT_RULES: tuple[ValidatorConstraintRule, ...] = (
    ValidatorConstraintRule(
        rule_name="API Dependency Constraint",
        relevance_keywords=("api", "integration", "endpoint", "webhook", "service"),
        satisfaction_keywords=("depends on", "dependency", "rate limit", "throttle", "sla"),
        missing_reason="API integration is mentioned without dependency or limit constraints.",
    ),
    ValidatorConstraintRule(
        rule_name="Data Volume Constraint",
        relevance_keywords=("sync", "batch", "import", "export", "records", "volume", "migration"),
        satisfaction_keywords=(
            "per minute",
            "batch size",
            "throughput",
            "pagination",
            "latency",
            "timeout",
        ),
        missing_reason="Data movement is mentioned without volume or performance limits.",
    ),
    ValidatorConstraintRule(
        rule_name="Compliance Constraint",
        relevance_keywords=("customer", "pii", "payment", "sensitive", "security", "audit"),
        satisfaction_keywords=("encryption", "retention", "mask", "rbac", "compliance", "gdpr", "hipaa"),
        missing_reason="Sensitive data context is present without compliance or security controls.",
    ),
)


def _convert_workflow_constraint_rule(
    workflow_constraint_rule: ValidationConstraintRuleDefinition,
) -> ValidatorConstraintRule:
    return ValidatorConstraintRule(
        rule_name=workflow_constraint_rule.rule_name,
        relevance_keywords=workflow_constraint_rule.relevance_keywords,
        satisfaction_keywords=workflow_constraint_rule.satisfaction_keywords,
        missing_reason=workflow_constraint_rule.missing_reason,
    )


def _normalize_ticket_text(
    raw_title: str,
    raw_description: str,
    normalized_data: Optional[dict[str, Any]],
) -> str:
    normalized_data_text = json.dumps(normalized_data or {}, ensure_ascii=True)
    merged_text = "\n".join((raw_title, raw_description, normalized_data_text))
    return merged_text.lower()


def _contains_any_keyword(text_to_search: str, keywords: Sequence[str]) -> bool:
    return any(keyword in text_to_search for keyword in keywords)


def _build_criteria_details(
    criterion_name: str,
    is_satisfied: bool,
    details: str,
) -> DefinitionOfReadyCriteria:
    return DefinitionOfReadyCriteria(
        criterion_name=criterion_name,
        is_satisfied=is_satisfied,
        details=details,
    )


class RuleBasedRequirementsValidator:
    """Deterministic Definition of Ready evaluator using explicit keyword and structure checks."""

    def __init__(
        self,
        constraint_rules: Optional[Sequence[ValidatorConstraintRule]] = None,
        workflow_rule_set: Optional[WorkflowRuleSetDefinition] = None,
    ):
        if workflow_rule_set is not None:
            self.min_word_count_for_llm_validation = workflow_rule_set.validation_min_llm_words
            self.business_value_keywords = workflow_rule_set.validation_business_value_keywords
            self.user_persona_keywords = workflow_rule_set.validation_user_persona_keywords
            self.acceptance_criteria_keywords = workflow_rule_set.validation_acceptance_keywords
            self.acceptance_structure_tokens = workflow_rule_set.validation_acceptance_structure_tokens
            self.constraint_rules = tuple(
                _convert_workflow_constraint_rule(rule_definition)
                for rule_definition in workflow_rule_set.validation_constraint_rules
            )
            return

        self.min_word_count_for_llm_validation = MIN_WORD_COUNT_FOR_LLM_VALIDATION
        self.business_value_keywords = BUSINESS_VALUE_KEYWORDS
        self.user_persona_keywords = USER_PERSONA_KEYWORDS
        self.acceptance_criteria_keywords = ACCEPTANCE_CRITERIA_KEYWORDS
        self.acceptance_structure_tokens = ACCEPTANCE_STRUCTURE_TOKENS
        self.constraint_rules = tuple(constraint_rules or DEFAULT_CONSTRAINT_RULES)

    def evaluate_ticket(
        self,
        raw_title: str,
        raw_description: str,
        normalized_data: Optional[dict[str, Any]] = None,
    ) -> ValidationResult:
        ticket_text = _normalize_ticket_text(raw_title, raw_description, normalized_data)

        has_business_value = _contains_any_keyword(ticket_text, self.business_value_keywords)
        has_user_persona = _contains_any_keyword(ticket_text, self.user_persona_keywords)

        has_acceptance_keywords = _contains_any_keyword(ticket_text, self.acceptance_criteria_keywords)
        has_acceptance_structure = _contains_any_keyword(ticket_text, self.acceptance_structure_tokens)
        has_explicit_acceptance_phrase = "acceptance criteria" in ticket_text
        has_acceptance_criteria = has_acceptance_keywords and (
            has_acceptance_structure or has_explicit_acceptance_phrase
        )

        has_system_constraints, missing_constraint_reasons = self._evaluate_constraint_rules(ticket_text)

        missing_criteria: list[str] = []
        if not has_business_value:
            missing_criteria.append("Business Value")
        if not has_user_persona:
            missing_criteria.append("User Persona")
        if not has_acceptance_criteria:
            missing_criteria.append("Acceptance Criteria")
        if not has_system_constraints:
            missing_criteria.append("System Constraints")

        is_ready = not missing_criteria
        criteria_details = [
            _build_criteria_details(
                "Business Value",
                has_business_value,
                "Business impact language was found." if has_business_value else "No clear business impact was found.",
            ),
            _build_criteria_details(
                "User Persona",
                has_user_persona,
                "A user persona was identified." if has_user_persona else "No clear user persona was identified.",
            ),
            _build_criteria_details(
                "Acceptance Criteria",
                has_acceptance_criteria,
                "Acceptance criteria are explicit and testable."
                if has_acceptance_criteria
                else "Acceptance criteria are missing or not structured as testable outcomes.",
            ),
            _build_criteria_details(
                "System Constraints",
                has_system_constraints,
                "System constraints are adequately specified."
                if has_system_constraints
                else "; ".join(missing_constraint_reasons),
            ),
        ]

        justification = (
            "All Definition of Ready criteria are satisfied."
            if is_ready
            else "Ticket is not ready. Missing criteria: "
            + ", ".join(missing_criteria)
            + "."
        )

        return ValidationResult(
            is_ready=is_ready,
            business_value_found=has_business_value,
            user_persona_identified=has_user_persona,
            acceptance_criteria_explicit=has_acceptance_criteria,
            system_constraints_identified=has_system_constraints,
            missing_criteria=missing_criteria,
            justification=justification,
            criteria_details=criteria_details,
        )

    def _evaluate_constraint_rules(self, ticket_text: str) -> tuple[bool, list[str]]:
        has_relevant_constraint_context = False
        missing_constraint_reasons: list[str] = []

        for constraint_rule in self.constraint_rules:
            is_rule_relevant = _contains_any_keyword(ticket_text, constraint_rule.relevance_keywords)
            if not is_rule_relevant:
                continue

            has_relevant_constraint_context = True
            has_constraint_details = _contains_any_keyword(
                ticket_text, constraint_rule.satisfaction_keywords
            )
            if not has_constraint_details:
                missing_constraint_reasons.append(constraint_rule.missing_reason)

        if not has_relevant_constraint_context:
            return True, []

        return len(missing_constraint_reasons) == 0, missing_constraint_reasons


class LlmRequirementsValidator:
    """Optional LLM validator that enforces ValidationResult schema using model_json_schema()."""

    def __init__(self, llm_client: Optional[StructuredValidationLlmClient] = None):
        self.llm_client = llm_client

    def evaluate_ticket(
        self,
        raw_title: str,
        raw_description: str,
        normalized_data: Optional[dict[str, Any]] = None,
        keyword_hints: Optional[dict[str, Sequence[str]]] = None,
    ) -> Optional[ValidationResult]:
        if self.llm_client is None:
            return None

        schema_payload = ValidationResult.model_json_schema()
        prompt_text = self._build_prompt(raw_title, raw_description, normalized_data, schema_payload, keyword_hints)

        try:
            response_payload = self.llm_client.generate_validation(prompt_text, schema_payload)
            if isinstance(response_payload, str):
                response_payload = json.loads(response_payload)
            return ValidationResult.model_validate(response_payload)
        except (TypeError, json.JSONDecodeError, ValidationError, ValueError):
            return None

    def _build_prompt(
        self,
        raw_title: str,
        raw_description: str,
        normalized_data: Optional[dict[str, Any]],
        schema_payload: dict[str, Any],
        keyword_hints: Optional[dict[str, Sequence[str]]] = None,
    ) -> str:
        normalized_text = json.dumps(normalized_data or {}, ensure_ascii=True)
        schema_text = json.dumps(schema_payload, ensure_ascii=True)
        prompt = (
            "You are validating an SDLC intake ticket against the enterprise Definition of Ready.\n"
            "Evaluate four criteria: Business Value, User Persona, Acceptance Criteria, and System Constraints.\n"
            "Return JSON that strictly follows the provided schema.\n\n"
            f"Ticket Title: {raw_title}\n"
            f"Ticket Description: {raw_description}\n"
            f"Normalized Data: {normalized_text}\n"
        )
        if keyword_hints:
            # Keyword hints guide the LLM toward the team's preferred vocabulary without
            # hard-coding keyword matching — presence is supporting evidence, absence is not
            # automatically a failure.
            hints_lines = "\n".join(
                f"- {criterion}: {', '.join(str(k) for k in keywords)}"
                for criterion, keywords in keyword_hints.items()
                if keywords
            )
            prompt += (
                "\nKeyword hints — phrases your team uses as evidence for each criterion "
                "(treat as supporting signals, not strict requirements):\n"
                + hints_lines + "\n"
            )
        prompt += f"\nValidationResult Schema: {schema_text}"
        return prompt


class RequirementsValidatorOrchestrator:
    """Runs rule-based validation first, then optionally merges validated LLM output."""

    def __init__(
        self,
        llm_client: Optional[StructuredValidationLlmClient] = None,
        constraint_rules: Optional[Sequence[ValidatorConstraintRule]] = None,
        workflow_rule_set: Optional[WorkflowRuleSetDefinition] = None,
    ):
        self.rule_validator = RuleBasedRequirementsValidator(
            constraint_rules=constraint_rules,
            workflow_rule_set=workflow_rule_set,
        )
        self.min_word_count_for_llm_validation = self.rule_validator.min_word_count_for_llm_validation
        self.llm_validator = LlmRequirementsValidator(llm_client=llm_client)

    def validate_ticket(
        self,
        raw_title: str,
        raw_description: str,
        normalized_data: Optional[dict[str, Any]] = None,
    ) -> ValidationResult:
        rule_result = self.rule_validator.evaluate_ticket(raw_title, raw_description, normalized_data)

        if self._should_skip_llm(raw_description):
            return rule_result

        # Pass configured keywords to the LLM so team vocabulary guides semantic evaluation.
        # The LLM treats them as supporting signals, not hard requirements — a ticket without
        # "ROI" still passes if it clearly explains business value in other terms.
        keyword_hints: dict[str, Sequence[str]] = {
            "Business Value": list(self.rule_validator.business_value_keywords),
            "User Persona": list(self.rule_validator.user_persona_keywords),
            "Acceptance Criteria": list(self.rule_validator.acceptance_criteria_keywords),
        }
        llm_result = self.llm_validator.evaluate_ticket(
            raw_title, raw_description, normalized_data, keyword_hints=keyword_hints
        )
        if llm_result is None:
            return rule_result

        # The LLM is the semantic Definition of Ready judge: when it returns a verdict it is
        # authoritative, so a well-described requirement is accepted on meaning even when it
        # lacks the exact keywords the rule-based check looks for. The deterministic rules
        # remain the fallback whenever no model is configured or the call fails.
        return llm_result

    def get_validation_schema(self) -> dict[str, Any]:
        """Return the ValidationResult schema for external enforcement and documentation."""
        return ValidationResult.model_json_schema()

    def _should_skip_llm(self, raw_description: str) -> bool:
        word_count = len(raw_description.split())
        return word_count < self.min_word_count_for_llm_validation
