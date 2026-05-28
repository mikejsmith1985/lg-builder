"""
Tests for the admin console control-plane models.
"""

from __future__ import annotations

from admin_console_models import (
    AdminConsoleConfig,
    RunnerConfig,
    RuntimeExperienceConfig,
    WORKFLOW_STEP_INTAKE,
    WORKFLOW_STEP_VALIDATION,
    WorkflowDefinition,
    WorkflowBlueprintConfig,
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


def test_runner_config_treats_legacy_wait_timeout_as_forever():
    """GIVEN a legacy runner payload WHEN restored THEN the new forever-wait default is used."""
    restored_runner_config = RunnerConfig.from_dict(
        {
            "poll_interval_seconds": 15.0,
            "human_wait_timeout_seconds": 300.0,
            "max_auto_resume_attempts": 3,
            "checkpoint_directory": ".hitl_checkpoints",
            "environment_label": "development",
        }
    )

    assert restored_runner_config.human_wait_timeout_seconds == 0.0
    assert restored_runner_config.max_auto_resume_attempts == 0


def test_runtime_experience_config_round_trips_through_dictionary_payload():
    """GIVEN runtime settings WHEN serialized and restored THEN the same values return."""
    runtime_experience_config = RuntimeExperienceConfig(
        is_enabled=True,
        conversation_policy=RuntimeExperienceConfig().conversation_policy,
        ai_runtime=RuntimeExperienceConfig().ai_runtime,
    )

    restored_runtime_experience_config = RuntimeExperienceConfig.from_dict(
        runtime_experience_config.to_dict()
    )

    assert restored_runtime_experience_config == runtime_experience_config


def test_admin_console_config_defaults_runtime_when_missing():
    """GIVEN legacy config payload without runtime WHEN restored THEN runtime defaults are auto-applied."""
    restored_admin_console_config = AdminConsoleConfig.from_dict(
        {
            "config_id": "default",
            "config_name": "Default",
            "is_active": True,
            "runner": {"poll_interval_seconds": 15.0},
            "validation": {"max_gap_questions": 4},
            "notification_channels": [],
        }
    )

    assert restored_admin_console_config.runtime.is_enabled is True
    assert restored_admin_console_config.runtime.conversation_policy.primary_channel_platform == "discord"


def test_workflow_blueprint_default_contains_locked_intake_and_validation_steps():
    """GIVEN default workflow blueprint WHEN created THEN intake and validation are first in locked order."""
    workflow_blueprint = WorkflowBlueprintConfig.default()

    assert workflow_blueprint.pipeline_steps[0] == WORKFLOW_STEP_INTAKE
    assert workflow_blueprint.pipeline_steps[1] == WORKFLOW_STEP_VALIDATION
    assert workflow_blueprint.ready_path_steps == ["jira_create", "servicenow_writeback"]


def test_admin_console_config_from_dict_defaults_workflow_blueprint_when_missing():
    """GIVEN legacy payload without workflow blueprint WHEN restored THEN workflow blueprint defaults are applied."""
    restored_admin_console_config = AdminConsoleConfig.from_dict(
        {
            "config_id": "default",
            "config_name": "Default",
            "is_active": True,
            "runner": {"poll_interval_seconds": 15.0},
            "validation": {"max_gap_questions": 4},
            "notification_channels": [],
        }
    )

    assert restored_admin_console_config.workflow_blueprint == WorkflowBlueprintConfig.default()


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
