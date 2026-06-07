"""
Tests for the admin console control-plane models.
"""

from __future__ import annotations

from admin_console_models import (
    AdminConsoleConfig,
    ConversationPolicyConfig,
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


def test_conversation_policy_persona_flags_round_trip():
    """Per-persona SimHITL flags persist through to_dict/from_dict (default TestBot on, BossBot off).

    Turning sim_hitl_testbot_responds off keeps the SimHITL TestBot silent so the response SLA fires
    and the escalation channel takes over — the path the Runtime per-bot toggles expose for testing.
    """
    default = ConversationPolicyConfig()
    assert default.sim_hitl_testbot_responds is True
    assert default.sim_hitl_bossbot_responds is False

    restored = ConversationPolicyConfig.from_dict(
        {"sim_hitl_testbot_responds": False, "sim_hitl_bossbot_responds": True}
    )
    assert restored.sim_hitl_testbot_responds is False
    assert restored.sim_hitl_bossbot_responds is True
    round_tripped = restored.to_dict()
    assert round_tripped["sim_hitl_testbot_responds"] is False
    assert round_tripped["sim_hitl_bossbot_responds"] is True


def test_conversation_policy_legacy_sim_hitl_mode_backcompat():
    """A config persisted with the old sim_hitl_mode enum still maps to the right persona flags."""
    escalation = ConversationPolicyConfig.from_dict({"sim_hitl_mode": "escalation"})
    assert (escalation.sim_hitl_testbot_responds, escalation.sim_hitl_bossbot_responds) == (False, True)
    all_mode = ConversationPolicyConfig.from_dict({"sim_hitl_mode": "all"})
    assert (all_mode.sim_hitl_testbot_responds, all_mode.sim_hitl_bossbot_responds) == (True, True)


def test_default_workflow_definition_mirrors_poc_rules():
    """GIVEN no custom config WHEN defaults are created THEN the current POC rules are preserved."""
    workflow_definition = WorkflowDefinition.create_default()

    assert workflow_definition.workflow_name == "default"
    assert workflow_definition.rule_set.validation_min_llm_words == 5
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


def test_workflow_blueprint_default_activates_close_the_loop():
    """The default blueprint carries the deferred Close step so the loop actually closes — a
    deployed ticket's originating ServiceNow incident is resolved when its Jira reaches Done."""
    from workflow_step_catalog import WORKFLOW_STEP_SERVICENOW_CLOSE

    workflow_blueprint = WorkflowBlueprintConfig.default()
    assert WORKFLOW_STEP_SERVICENOW_CLOSE in workflow_blueprint.pipeline_steps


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


# ── Composable action steps ───────────────────────────────────────────────────

from admin_console_models import ActionStep  # noqa: E402


def test_action_step_round_trips_through_dict():
    """GIVEN an action step WHEN serialized and restored THEN every field survives unchanged."""
    action_step = ActionStep(
        instance_id="create-github-1",
        action_kind="create",
        connector="github",
        config={"repo": "acme/widgets", "labels": ["intake"]},
    )

    restored = ActionStep.from_dict(action_step.to_dict())

    assert restored == action_step
    assert restored.config["repo"] == "acme/widgets"


def test_blueprint_default_exposes_migrated_action_steps():
    """GIVEN the default blueprint THEN its ready path is expressed as Jira-create then SNow-writeback."""
    workflow_blueprint = WorkflowBlueprintConfig.default()

    pairs = [(step.action_kind, step.connector) for step in workflow_blueprint.action_steps]
    assert pairs == [("create", "jira"), ("writeback", "servicenow")]


def test_blueprint_from_dict_migrates_legacy_ready_path_when_no_action_steps_present():
    """GIVEN a pre-composable saved blueprint WHEN loaded THEN action steps are derived from ready_path_steps."""
    legacy_payload = {
        "pipeline_steps": ["intake", "validation", "jira_create", "servicenow_writeback"],
        "is_not_ready_path_enabled": False,
        "ready_path_steps": ["jira_create", "servicenow_writeback"],
        "not_ready_path_steps": [],
    }

    workflow_blueprint = WorkflowBlueprintConfig.from_dict(legacy_payload)

    pairs = [(step.action_kind, step.connector) for step in workflow_blueprint.action_steps]
    assert pairs == [("create", "jira"), ("writeback", "servicenow")]


def test_blueprint_from_dict_preserves_explicit_repeated_and_reordered_action_steps():
    """GIVEN a composable blueprint with two creates WHEN loaded THEN order and repetition are kept."""
    composable_payload = {
        "pipeline_steps": ["intake", "validation", "jira_create", "servicenow_writeback"],
        "is_not_ready_path_enabled": False,
        "ready_path_steps": ["jira_create", "servicenow_writeback"],
        "not_ready_path_steps": [],
        "action_steps": [
            {"instance_id": "c1", "action_kind": "create", "connector": "github", "config": {}},
            {"instance_id": "c2", "action_kind": "create", "connector": "jira", "config": {}},
            {"instance_id": "w1", "action_kind": "writeback", "connector": "servicenow", "config": {}},
        ],
    }

    workflow_blueprint = WorkflowBlueprintConfig.from_dict(composable_payload)

    pairs = [(step.action_kind, step.connector) for step in workflow_blueprint.action_steps]
    assert pairs == [("create", "github"), ("create", "jira"), ("writeback", "servicenow")]


def test_blueprint_post_init_derives_action_steps_on_direct_construction():
    """GIVEN a blueprint built via constructor without action_steps THEN they derive from ready_path_steps."""
    workflow_blueprint = WorkflowBlueprintConfig(
        pipeline_steps=["intake", "validation", "jira_create"],
        is_not_ready_path_enabled=False,
        ready_path_steps=["jira_create"],
        not_ready_path_steps=[],
    )

    assert [(s.action_kind, s.connector) for s in workflow_blueprint.action_steps] == [("create", "jira")]


def test_blueprint_to_dict_round_trips_with_action_steps():
    """GIVEN a composable blueprint WHEN serialized via to_dict and reloaded THEN it is identical."""
    original = WorkflowBlueprintConfig.from_dict(
        {
            "pipeline_steps": ["intake", "validation", "jira_create", "servicenow_writeback"],
            "is_not_ready_path_enabled": True,
            "ready_path_steps": ["jira_create", "servicenow_writeback"],
            "not_ready_path_steps": ["gap_analysis", "hitl_pause"],
            "action_steps": [
                {"instance_id": "c1", "action_kind": "create", "connector": "jira", "config": {"k": "v"}},
                {"instance_id": "c2", "action_kind": "create", "connector": "github", "config": {}},
            ],
        }
    )

    restored = WorkflowBlueprintConfig.from_dict(original.to_dict())

    assert restored == original


# ── GitHub connection config ──────────────────────────────────────────────────

from admin_console_models import GitHubConnectionConfig  # noqa: E402


def test_github_connection_config_round_trips_through_dict():
    """GIVEN GitHub App settings WHEN serialized and restored THEN every field survives."""
    github_config = GitHubConnectionConfig(
        repo="acme/widgets",
        app_id="123456",
        private_key="-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----",
        installation_id="789",
        default_labels=["intake", "automated"],
    )

    restored = GitHubConnectionConfig.from_dict(github_config.to_dict())

    assert restored == github_config


def test_github_connection_config_is_configured_only_when_all_credentials_present():
    """GIVEN partial GitHub settings THEN is_configured is False until repo+app+key+installation set."""
    assert GitHubConnectionConfig().is_configured() is False
    assert GitHubConnectionConfig(repo="a/b", app_id="1", private_key="k").is_configured() is False
    assert GitHubConnectionConfig(repo="a/b", app_id="1", private_key="k", installation_id="2").is_configured() is True


def test_admin_console_config_from_dict_rehydrates_github_section():
    """GIVEN a config payload with a github section WHEN restored THEN the GitHub config is present."""
    restored = AdminConsoleConfig.from_dict(
        {
            "config_id": "default",
            "config_name": "Default",
            "github": {"repo": "acme/widgets", "app_id": "1", "private_key": "k", "installation_id": "2"},
        }
    )

    assert restored.github is not None
    assert restored.github.repo == "acme/widgets"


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


# ── FieldMappingConfig dataclasses ────────────────────────────────────────────

from admin_console_models import (  # noqa: E402
    FieldMappingConfig,
    JiraFieldMappingEntry,
    SnowReadFieldEntry,
    SnowWriteBackFieldEntry,
)


def test_field_mapping_config_default_has_expected_jira_fields():
    """GIVEN the default field mapping config THEN core Jira fields (summary, description) are present."""
    config = FieldMappingConfig.default()
    keys = {e.jira_field_key for e in config.jira_fields}
    assert "summary" in keys
    assert "description" in keys


def test_field_mapping_config_default_has_snow_read_fields():
    """GIVEN the default field mapping config THEN SNow short_description is mapped."""
    config = FieldMappingConfig.default()
    names = {e.snow_field_name for e in config.snow_read_fields}
    assert "short_description" in names


def test_field_mapping_config_roundtrips_through_dict():
    """GIVEN a FieldMappingConfig WHEN serialized to dict and back THEN it is identical."""
    original = FieldMappingConfig(
        jira_fields=(JiraFieldMappingEntry("summary", "ticket_title", "Summary", True),),
        snow_read_fields=(SnowReadFieldEntry("description", "ticket_description", "Desc", True),),
        snow_write_fields=(SnowWriteBackFieldEntry("u_jira_key", "jira_issue_id", "Jira Key", True),),
    )
    restored = FieldMappingConfig.from_dict(original.to_dict())
    assert restored.jira_fields[0].jira_field_key == "summary"
    assert restored.snow_read_fields[0].snow_field_name == "description"
    assert restored.snow_write_fields[0].snow_field_name == "u_jira_key"


def test_field_mapping_config_from_dict_with_empty_input_returns_empty_config():
    """GIVEN an empty dict WHEN calling from_dict THEN a config with no entries is returned."""
    config = FieldMappingConfig.from_dict({})
    assert config.jira_fields == ()
    assert config.snow_read_fields == ()
    assert config.snow_write_fields == ()


def test_jira_field_mapping_entry_defaults():
    """GIVEN a JiraFieldMappingEntry with minimal args THEN defaults are set correctly."""
    entry = JiraFieldMappingEntry(jira_field_key="summary", source="ticket_title")
    assert entry.label == ""
    assert entry.enabled is True


def test_snow_write_back_field_entry_stores_all_fields():
    """GIVEN a SnowWriteBackFieldEntry THEN all constructor values are accessible."""
    entry = SnowWriteBackFieldEntry("u_jira_key", "jira_issue_id", "Jira Key", True)
    assert entry.snow_field_name == "u_jira_key"
    assert entry.value_source == "jira_issue_id"
    assert entry.label == "Jira Key"
