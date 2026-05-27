"""
Unit tests for requirements gap analysis logic.

These tests verify question targeting, max-question limits, deduplication, and JSON-array output.
"""

import json
from pathlib import Path
from dataclasses import replace

from admin_console_models import GapQuestionTemplateDefinition, WorkflowRuleSetDefinition
from gap_logic import RequirementsGapQuestionGenerator


def _load_incomplete_ticket_samples() -> dict:
    sample_file_path = Path(__file__).with_name("gap_sample_incomplete_tickets.json")
    return json.loads(sample_file_path.read_text(encoding="utf-8"))


def test_question_generator_limits_output_to_four_questions():
    """GIVEN many missing criteria WHEN generating questions THEN output has max four items."""
    question_generator = RequirementsGapQuestionGenerator()

    clarification_questions = question_generator.generate_questions(
        ticket_title="Payment workflow hardening",
        ticket_description="Need updates in workflow handling for payments and approvals.",
        missing_criteria=[
            "Business Value",
            "User Persona",
            "Acceptance Criteria",
            "System Constraints",
            "Unmapped Criterion",
        ],
    )

    assert len(clarification_questions) == 4


def test_question_generator_avoids_repeating_existing_ticket_information():
    """GIVEN ticket already states business value WHEN criterion listed THEN no duplicate question."""
    question_generator = RequirementsGapQuestionGenerator()

    clarification_questions = question_generator.generate_questions(
        ticket_title="Partner onboarding workflow",
        ticket_description=(
            "Business value: reduce onboarding cycle time by 25% for enterprise partners. "
            "Need better approvals."
        ),
        missing_criteria=["Business Value", "User Persona", "Acceptance Criteria"],
    )

    assert all("business value" not in item.lower() for item in clarification_questions)
    assert len(clarification_questions) == 2


def test_question_generator_targets_required_gap_focus_areas():
    """GIVEN relevant gaps WHEN generating THEN questions cover business, edge, permissions, workflow."""
    question_generator = RequirementsGapQuestionGenerator()

    clarification_questions = question_generator.generate_questions(
        ticket_title="Access change request",
        ticket_description="Please improve access request workflow for shared team inboxes.",
        missing_criteria=["Business Value", "Acceptance Criteria", "System Constraints"],
    )

    combined_question_text = " ".join(clarification_questions).lower()
    assert "business" in combined_question_text
    assert "edge" in combined_question_text
    assert "permission" in combined_question_text
    assert "workflow" in combined_question_text


def test_question_generator_returns_json_array_of_strings():
    """GIVEN generated questions WHEN serialized THEN output is a JSON array of strings."""
    question_generator = RequirementsGapQuestionGenerator()

    clarification_questions = question_generator.generate_questions(
        ticket_title="Catalog update process",
        ticket_description="Need changes for product catalog update approvals.",
        missing_criteria=["User Persona", "Acceptance Criteria"],
    )

    serialized_questions = json.dumps(clarification_questions)
    deserialized_questions = json.loads(serialized_questions)

    assert isinstance(deserialized_questions, list)
    assert all(isinstance(question_text, str) for question_text in deserialized_questions)


def test_question_generator_handles_realistic_incomplete_ticket_samples():
    """GIVEN sample incomplete tickets WHEN generated THEN each has at least one question."""
    sample_payload = _load_incomplete_ticket_samples()
    question_generator = RequirementsGapQuestionGenerator()

    for incomplete_ticket in sample_payload["incomplete_tickets"]:
        clarification_questions = question_generator.generate_questions(
            ticket_title=incomplete_ticket["ticket_title"],
            ticket_description=incomplete_ticket["ticket_description"],
            missing_criteria=incomplete_ticket["missing_criteria"],
        )

        assert len(clarification_questions) >= 1
        assert len(clarification_questions) <= 4


def test_question_generator_loads_workflow_rule_set_configuration():
    """GIVEN admin-console gap rules WHEN loaded THEN generator uses configured templates."""
    workflow_rule_set = replace(
        WorkflowRuleSetDefinition.from_default_poc_behavior(),
        gap_max_questions=1,
        gap_fallback_question="What custom follow-up should the Product Owner provide?",
        gap_question_templates=(
            GapQuestionTemplateDefinition(
                criterion_name="Business Value",
                question_text="What business outcome should this custom workflow achieve?",
                existing_info_keywords=("business outcome",),
            ),
            GapQuestionTemplateDefinition(
                criterion_name="Acceptance Criteria",
                question_text="What acceptance signals prove the custom workflow is ready?",
                existing_info_keywords=("acceptance signals",),
            ),
        ),
    )

    question_generator = RequirementsGapQuestionGenerator(workflow_rule_set=workflow_rule_set)
    clarification_questions = question_generator.generate_questions(
        ticket_title="Custom workflow rollout",
        ticket_description="Need an implementation plan for the workflow change.",
        missing_criteria=["Business Value", "Acceptance Criteria"],
    )

    assert question_generator.max_clarification_questions == 1
    assert question_generator.fallback_question == (
        "What custom follow-up should the Product Owner provide?"
    )
    assert clarification_questions == ["What business outcome should this custom workflow achieve?"]
