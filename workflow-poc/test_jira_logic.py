"""
Unit tests for Jira story composition logic.

These tests verify markdown structure, required sections, PO-response handling,
and actionable ticket output quality.
"""

import json
from pathlib import Path

from jira_logic import JiraStoryComposer


def _load_jira_samples() -> dict:
    sample_file_path = Path(__file__).with_name("jira_sample_validated_tickets.json")
    return json.loads(sample_file_path.read_text(encoding="utf-8"))


def test_composer_outputs_required_markdown_sections():
    """GIVEN validated requirements WHEN composed THEN markdown includes all required sections."""
    sample_payload = _load_jira_samples()
    ready_ticket_payload = sample_payload["validated_tickets"][0]
    story_composer = JiraStoryComposer()

    jira_content = story_composer.compose_story(
        normalized_ticket=ready_ticket_payload["normalized_data"],
        validation_result=ready_ticket_payload["validation_result"],
        po_responses=ready_ticket_payload.get("po_responses"),
    )

    markdown_body = jira_content["markdown_body"]
    assert "## Business Context & Value" in markdown_body
    assert "## User Story" in markdown_body
    assert "## Technical Scope & Constraints" in markdown_body
    assert "## Acceptance Criteria" in markdown_body
    assert "## Edge Cases & Exclusions" in markdown_body


def test_composer_includes_all_required_structured_fields():
    """GIVEN a validated ticket WHEN composed THEN all JiraContent fields are present and non-empty."""
    sample_payload = _load_jira_samples()
    ready_ticket_payload = sample_payload["validated_tickets"][0]
    story_composer = JiraStoryComposer()

    jira_content = story_composer.compose_story(
        normalized_ticket=ready_ticket_payload["normalized_data"],
        validation_result=ready_ticket_payload["validation_result"],
        po_responses=None,
    )

    required_fields = [
        "summary",
        "business_context",
        "user_story",
        "technical_scope",
        "acceptance_criteria",
        "edge_cases",
        "markdown_body",
    ]
    for required_field_name in required_fields:
        assert required_field_name in jira_content
        assert jira_content[required_field_name]


def test_composer_handles_original_ticket_and_po_responses():
    """GIVEN original ticket and PO feedback WHEN composed THEN output includes both sources."""
    sample_payload = _load_jira_samples()
    ticket_payload = sample_payload["validated_tickets"][1]
    story_composer = JiraStoryComposer()

    jira_content = story_composer.compose_story(
        normalized_ticket=ticket_payload["normalized_data"],
        validation_result=ticket_payload["validation_result"],
        po_responses=ticket_payload["po_responses"],
    )

    combined_output_text = json.dumps(jira_content).lower()
    assert "audit log export" in combined_output_text
    assert "regional compliance" in combined_output_text


def test_composer_produces_actionable_acceptance_criteria():
    """GIVEN validated input WHEN composed THEN acceptance criteria are concrete and testable."""
    sample_payload = _load_jira_samples()
    ready_ticket_payload = sample_payload["validated_tickets"][0]
    story_composer = JiraStoryComposer()

    jira_content = story_composer.compose_story(
        normalized_ticket=ready_ticket_payload["normalized_data"],
        validation_result=ready_ticket_payload["validation_result"],
        po_responses=None,
    )

    acceptance_criteria = jira_content["acceptance_criteria"]
    assert len(acceptance_criteria) >= 3
    assert all(len(criterion_text) > 20 for criterion_text in acceptance_criteria)
