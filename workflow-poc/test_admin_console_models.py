"""
Tests for the admin console control-plane models.
"""

from __future__ import annotations

from admin_console_models import (
    WorkflowDefinition,
    WorkflowResponseAction,
    WorkflowRuleSetDefinition,
    WorkflowStopEvent,
    WorkflowStopResponse,
)


def test_default_workflow_definition_mirrors_poc_rules():
    """GIVEN no custom config WHEN defaults are created THEN the current POC rules are preserved."""
    workflow_definition = WorkflowDefinition.create_default()

    assert workflow_definition.workflow_name == "default"
    assert workflow_definition.rule_set.validation_min_llm_words == 20
    assert "business value" in workflow_definition.rule_set.validation_business_value_keywords
    assert workflow_definition.rule_set.gap_max_questions == 4
    assert workflow_definition.notification_routes[0].channel_type == "discord_webhook"


def test_workflow_rule_set_round_trips_through_dictionary_payload():
    """GIVEN a workflow rule set WHEN serialized and restored THEN the same configuration returns."""
    rule_set = WorkflowRuleSetDefinition.from_default_poc_behavior()

    restored_rule_set = WorkflowRuleSetDefinition.from_dict(rule_set.to_dict())

    assert restored_rule_set == rule_set


def test_workflow_stop_event_and_response_produce_json_ready_payloads():
    """GIVEN stop event data WHEN models are serialized THEN they expose JSON-friendly shapes."""
    stop_event = WorkflowStopEvent(
        workflow_name="default",
        stop_reason="waiting_for_product_owner",
        stop_summary="Workflow paused for review.",
        checkpoint_id="checkpoint_123",
        payload={"route": "not_ready_path"},
    )
    stop_response = WorkflowStopResponse(
        stop_event_id=stop_event.stop_event_id,
        responder_name="mike",
        action=WorkflowResponseAction.APPROVE,
        notes="Proceed with the change.",
    )

    assert stop_event.to_dict()["checkpoint_id"] == "checkpoint_123"
    assert stop_response.to_dict()["action"] == "approve"
