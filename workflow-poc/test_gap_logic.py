"""
Unit tests for requirements gap analysis logic.

These tests verify question targeting, max-question limits, deduplication, and JSON-array output.
"""

import json
from pathlib import Path
from dataclasses import replace

from admin_console_models import GapQuestionTemplateDefinition, WorkflowRuleSetDefinition
from gap_logic import (
    LlmGapQuestionGenerator,
    RequirementsGapQuestionGenerator,
    _build_gap_followup_context,
    _parse_numbered_question_list,
)


def _load_incomplete_ticket_samples() -> dict:
    sample_file_path = Path(__file__).with_name("gap_sample_incomplete_tickets.json")
    return json.loads(sample_file_path.read_text(encoding="utf-8"))


class _PromptCapturingLlmClient:
    """Fake text LLM client that records the prompt it was given and returns a fixed answer."""

    def __init__(self, response_text: str):
        self.response_text = response_text
        self.captured_prompt = ""

    def generate_text(self, prompt: str) -> str:
        self.captured_prompt = prompt
        return self.response_text


def test_gap_followup_context_is_empty_on_first_round():
    """GIVEN no prior conversation WHEN building follow-up context THEN it is empty."""
    assert _build_gap_followup_context((), "") == ""


def test_llm_gap_generator_weaves_prior_conversation_into_followup_prompt():
    """GIVEN prior questions and PO answers WHEN generating questions THEN the prompt tells the
    model not to repeat answered questions and includes the prior answer text."""
    fake_client = _PromptCapturingLlmClient("1. What is the exact output format?")
    generator = LlmGapQuestionGenerator(llm_text_client=fake_client)

    questions = generator.generate_questions(
        ticket_title="Hello world app",
        ticket_description="We need a hello world app.",
        missing_criteria=["Acceptance Criteria"],
        prior_questions=["What are the acceptance criteria?"],
        prior_answers="It should print something.",
    )

    assert questions == ["What is the exact output format?"]
    assert "FOLLOW-UP" in fake_client.captured_prompt
    assert "What are the acceptance criteria?" in fake_client.captured_prompt
    assert "It should print something." in fake_client.captured_prompt


def test_llm_gap_generator_first_round_prompt_has_no_followup_section():
    """GIVEN no prior conversation WHEN generating questions THEN the prompt omits the follow-up section."""
    fake_client = _PromptCapturingLlmClient("1. What business outcome is expected?")
    generator = LlmGapQuestionGenerator(llm_text_client=fake_client)

    generator.generate_questions(
        ticket_title="Hello world app",
        ticket_description="We need a hello world app.",
        missing_criteria=["Business Value"],
    )

    assert "FOLLOW-UP" not in fake_client.captured_prompt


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


# ── LlmGapQuestionGenerator ──────────────────────────────────────────────────

class _FakeLlmClient:
    """Mock text LLM client for gap question tests."""

    def __init__(self, response_text: str):
        self.response_text = response_text
        self.calls: list[str] = []

    def generate_text(self, prompt: str) -> str:
        self.calls.append(prompt)
        return self.response_text


def test_llm_gap_generator_returns_ticket_specific_questions():
    """GIVEN an LLM that returns a numbered list WHEN generating THEN those questions are returned."""
    llm_response = (
        "1. What approval limit should trigger a director escalation for this Slack workflow?\n"
        "2. Which Workday expense types should be excluded from the Slack routing path?\n"
        "3. What rejection reason categories must the manager choose from in the Slack card?"
    )
    fake_llm = _FakeLlmClient(llm_response)
    generator = LlmGapQuestionGenerator(llm_text_client=fake_llm, max_questions=4)

    questions = generator.generate_questions(
        ticket_title="Enable Slack approval flow for manager expense sign-off",
        ticket_description="Route Workday expense approvals to Slack DMs for North America managers.",
        missing_criteria=["Acceptance Criteria", "System Constraints", "Business Value"],
    )

    assert len(questions) == 3
    assert "director escalation" in questions[0]
    assert "Workday" in questions[1]
    assert "rejection reason" in questions[2]
    # Verify the LLM received ticket context in the prompt
    assert "Enable Slack approval flow" in fake_llm.calls[0]
    assert "Acceptance Criteria" in fake_llm.calls[0]


def test_llm_gap_generator_includes_ticket_title_and_description_in_prompt():
    """GIVEN a ticket WHEN prompting the LLM THEN both title and description appear in the prompt."""
    fake_llm = _FakeLlmClient("1. What is the business value?")
    generator = LlmGapQuestionGenerator(llm_text_client=fake_llm)

    generator.generate_questions(
        ticket_title="Automate expense approvals",
        ticket_description="Managers log into the portal to approve expenses manually.",
        missing_criteria=["Business Value"],
    )

    assert "Automate expense approvals" in fake_llm.calls[0]
    assert "Managers log into the portal" in fake_llm.calls[0]


def test_llm_gap_generator_falls_back_to_templates_on_llm_failure():
    """GIVEN an LLM that raises an exception WHEN generating THEN template questions are returned."""
    class _FailingLlmClient:
        def generate_text(self, prompt: str) -> str:
            raise RuntimeError("LLM unreachable")

    generator = LlmGapQuestionGenerator(llm_text_client=_FailingLlmClient())
    questions = generator.generate_questions(
        ticket_title="Access control change",
        ticket_description="Need RBAC updates for the finance team inbox.",
        missing_criteria=["Business Value", "User Persona"],
    )

    assert len(questions) >= 1
    # Should still get template questions, not an empty list
    assert all(isinstance(q, str) and q for q in questions)


def test_llm_gap_generator_falls_back_to_templates_on_unparseable_response():
    """GIVEN an LLM that returns prose instead of a numbered list WHEN generating THEN templates are used."""
    fake_llm = _FakeLlmClient("Sure, I would be happy to help you with that request!")
    generator = LlmGapQuestionGenerator(llm_text_client=fake_llm)

    questions = generator.generate_questions(
        ticket_title="Inventory sync",
        ticket_description="Need to sync inventory data from ERP to the warehouse system.",
        missing_criteria=["Acceptance Criteria"],
    )

    assert len(questions) >= 1


def test_llm_gap_generator_returns_empty_list_for_no_missing_criteria():
    """GIVEN no missing criteria WHEN generating THEN empty list is returned without LLM call."""
    fake_llm = _FakeLlmClient("1. This should never be called.")
    generator = LlmGapQuestionGenerator(llm_text_client=fake_llm)

    questions = generator.generate_questions(
        ticket_title="Complete ticket",
        ticket_description="All DoR criteria satisfied.",
        missing_criteria=[],
    )

    assert questions == []
    assert len(fake_llm.calls) == 0


def test_llm_gap_generator_respects_max_questions_limit():
    """GIVEN an LLM that returns five questions WHEN max is three THEN only three are returned."""
    llm_response = (
        "1. First question about the ticket.\n"
        "2. Second question about requirements.\n"
        "3. Third question about constraints.\n"
        "4. Fourth question that exceeds the limit.\n"
        "5. Fifth question that should be dropped."
    )
    fake_llm = _FakeLlmClient(llm_response)
    generator = LlmGapQuestionGenerator(llm_text_client=fake_llm, max_questions=3)

    questions = generator.generate_questions(
        ticket_title="Any ticket",
        ticket_description="Any description.",
        missing_criteria=["Business Value", "User Persona", "Acceptance Criteria"],
    )

    assert len(questions) == 3


def test_parse_numbered_question_list_handles_varied_formats():
    """GIVEN different numbering styles WHEN parsed THEN all are extracted correctly."""
    raw_response = (
        "1. First question with a period.\n"
        "2) Second question with a parenthesis.\n"
        "  3. Third question with leading whitespace.\n"
        "Not a question line.\n"
        "4. Fourth and final question."
    )

    questions = _parse_numbered_question_list(raw_response, max_questions=10)

    assert len(questions) == 4
    assert questions[0] == "First question with a period."
    assert questions[1] == "Second question with a parenthesis."
    assert questions[2] == "Third question with leading whitespace."
    assert questions[3] == "Fourth and final question."
