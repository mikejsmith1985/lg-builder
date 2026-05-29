"""
Unit tests for the requirements validator logic.

These tests cover rule-based checks, LLM schema enforcement, and deterministic behavior.
"""

import json
from pathlib import Path
from dataclasses import replace

from admin_console_models import (
    ValidationConstraintRuleDefinition,
    WorkflowRuleSetDefinition,
)
from validator_logic import (
    RuleBasedRequirementsValidator,
    RequirementsValidatorOrchestrator,
    ValidatorConstraintRule,
)


class MockStructuredLlmClient:
    """Simple mock client that returns a fixed payload for validator testing."""

    def __init__(self, response_payload: dict):
        self.response_payload = response_payload

    def generate_validation(self, prompt_text: str, schema_payload: dict) -> dict:
        assert "Definition of Ready" in prompt_text
        assert "properties" in schema_payload
        return self.response_payload


def _load_sample_tickets() -> dict:
    fixture_path = Path(__file__).with_name("validator_sample_tickets.json")
    fixture_text = fixture_path.read_text(encoding="utf-8")
    return json.loads(fixture_text)


def test_rule_based_validator_marks_ready_ticket_as_ready():
    """GIVEN a complete intake ticket WHEN validated THEN it is marked ready."""
    sample_tickets = _load_sample_tickets()
    ready_ticket_payload = sample_tickets["ready_tickets"][0]

    validator = RuleBasedRequirementsValidator()
    validation_result = validator.evaluate_ticket(
        raw_title=ready_ticket_payload["raw_title"],
        raw_description=ready_ticket_payload["raw_description"],
    )

    assert validation_result.is_ready is True
    assert validation_result.business_value_found is True
    assert validation_result.user_persona_identified is True
    assert validation_result.acceptance_criteria_explicit is True
    assert validation_result.system_constraints_identified is True
    assert validation_result.missing_criteria == []


def test_rule_based_validator_marks_missing_criteria_for_not_ready_ticket():
    """GIVEN an incomplete ticket WHEN validated THEN missing criteria are listed."""
    sample_tickets = _load_sample_tickets()
    not_ready_ticket_payload = sample_tickets["not_ready_tickets"][0]

    validator = RuleBasedRequirementsValidator()
    validation_result = validator.evaluate_ticket(
        raw_title=not_ready_ticket_payload["raw_title"],
        raw_description=not_ready_ticket_payload["raw_description"],
    )

    assert validation_result.is_ready is False
    assert "Business Value" in validation_result.missing_criteria
    assert "User Persona" in validation_result.missing_criteria
    assert "Acceptance Criteria" in validation_result.missing_criteria
    assert "System Constraints" in validation_result.missing_criteria


def test_orchestrator_is_deterministic_for_incomplete_requests():
    """GIVEN the same incomplete ticket WHEN validated repeatedly THEN output is identical."""
    validator_orchestrator = RequirementsValidatorOrchestrator()

    first_result = validator_orchestrator.validate_ticket(
        raw_title="Fix login bug",
        raw_description="Need this fixed quickly.",
    )
    second_result = validator_orchestrator.validate_ticket(
        raw_title="Fix login bug",
        raw_description="Need this fixed quickly.",
    )

    assert first_result.model_dump() == second_result.model_dump()


def test_orchestrator_treats_llm_verdict_as_authoritative_when_available():
    """GIVEN an LLM verdict WHEN validating THEN the LLM's semantic judgment decides readiness,
    even rescuing a requirement the keyword-only rules would have marked not-ready."""
    llm_response_payload = {
        "is_ready": True,
        "business_value_found": True,
        "user_persona_identified": True,
        "acceptance_criteria_explicit": True,
        "system_constraints_identified": True,
        "missing_criteria": [],
        "justification": "All criteria are clearly satisfied in plain language.",
        "criteria_details": [],
    }
    llm_client = MockStructuredLlmClient(llm_response_payload)
    validator_orchestrator = RequirementsValidatorOrchestrator(llm_client=llm_client)

    # Description is long enough to trigger the LLM path but phrased without rule keywords
    # like "acceptance criteria" — the rules alone would mark this not-ready.
    validation_result = validator_orchestrator.validate_ticket(
        raw_title="Customer profile sync to CRM",
        raw_description=(
            "Account managers lose time because customer profile changes are not reflected "
            "in the CRM, so this work lets them rely on up to date records when they call clients. "
            "When a profile changes it should appear in the CRM within five minutes, and any "
            "failure should be visible to the operations team within the same window."
        ),
    )

    # The LLM's verdict is authoritative — readiness reflects semantic judgment, not keywords.
    assert validation_result.is_ready is True
    assert validation_result.missing_criteria == []


def test_orchestrator_falls_back_to_rules_when_no_llm_configured():
    """GIVEN no LLM client WHEN validating a keyword-free incomplete ticket THEN deterministic
    rules still apply and the ticket is not ready."""
    validator_orchestrator = RequirementsValidatorOrchestrator()

    validation_result = validator_orchestrator.validate_ticket(
        raw_title="Fix login bug",
        raw_description="Please fix the login problem soon because it is annoying our users a lot.",
    )

    assert validation_result.is_ready is False
    assert validation_result.missing_criteria


def test_constraint_rules_are_extensible():
    """GIVEN custom rules WHEN validator is initialized THEN custom rule is used."""
    custom_constraint_rule = ValidatorConstraintRule(
        rule_name="Latency Requirement",
        relevance_keywords=("real-time", "streaming"),
        satisfaction_keywords=("latency", "milliseconds"),
        missing_reason="Latency target is missing.",
    )

    validator = RuleBasedRequirementsValidator(
        constraint_rules=[custom_constraint_rule]
    )
    validation_result = validator.evaluate_ticket(
        raw_title="Realtime fraud detection alerting",
        raw_description=(
            "As a fraud analyst, I need real-time streaming alerts to reduce losses. "
            "Acceptance criteria: generate alerts for suspicious activity."
        ),
    )

    assert validation_result.system_constraints_identified is False
    assert "System Constraints" in validation_result.missing_criteria


def test_rule_based_validator_loads_workflow_rule_set_configuration():
    """GIVEN admin-console rules WHEN loaded THEN validator uses the configured thresholds."""
    workflow_rule_set = replace(
        WorkflowRuleSetDefinition.from_default_poc_behavior(),
        validation_min_llm_words=5,
        validation_business_value_keywords=("business outcome",),
        validation_user_persona_keywords=("role owner",),
        validation_acceptance_keywords=("accept this",),
        validation_acceptance_structure_tokens=("a)",),
        validation_constraint_rules=(
            ValidationConstraintRuleDefinition(
                rule_name="Custom Integration Constraint",
                relevance_keywords=("integration",),
                satisfaction_keywords=("must coordinate",),
                missing_reason="Integration constraints are missing.",
            ),
        ),
    )

    validator = RuleBasedRequirementsValidator(workflow_rule_set=workflow_rule_set)
    validation_result = validator.evaluate_ticket(
        raw_title="Integration rollout",
        raw_description=(
            "Business outcome: reduce manual effort. "
            "As a role owner, I need this workflow. "
            "Accept this: a) keep the rollout simple. "
            "Integration must coordinate with existing systems."
        ),
    )

    assert validator.min_word_count_for_llm_validation == 5
    assert validator.business_value_keywords == ("business outcome",)
    assert validation_result.is_ready is True
    assert validation_result.missing_criteria == []
