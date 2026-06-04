"""
Tests for the SQLite-backed admin console store.
"""

from __future__ import annotations

import os
import tempfile

from admin_console_models import (
    AdminConsoleConfig,
    WorkflowBlueprintConfig,
    WorkflowNotificationRouteDefinition,
    WorkflowResponseAction,
    WorkflowStopEvent,
    WorkflowStopResponse,
    WorkflowWatcherDefinition,
)
from admin_console_store import (
    AdminConsoleStore,
    DEFAULT_SHARED_DATABASE_PATH,
    LEGACY_DEFAULT_DATABASE_PATH,
    resolve_default_database_path,
)


def test_store_seeds_default_configuration_when_empty():
    """GIVEN an empty store WHEN defaults are seeded THEN a workflow definition is created."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_path = f"{temporary_directory}/admin.sqlite3"
        store = AdminConsoleStore(database_path=database_path)

        seeded_definition = store.seed_default_configuration()

        assert seeded_definition.workflow_name == "default"
        assert store.get_workflow_definition() is not None
        assert store.list_workflow_definitions()[0].workflow_name == "default"


def test_store_persists_watchers_routes_and_stop_history():
    """GIVEN configuration data WHEN stored THEN it can be listed and replayed from SQLite."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")

        watcher_definition = WorkflowWatcherDefinition(
            watcher_name="servicenow",
            source_system="ServiceNow",
            trigger_mode="polling",
            trigger_query="active=true",
        )
        route_definition = WorkflowNotificationRouteDefinition(
            route_name="discord",
            channel_type="discord_webhook",
            destination="https://example.invalid/webhook",
        )
        stop_event = WorkflowStopEvent(
            workflow_name="default",
            stop_reason="waiting",
            stop_summary="Paused for review",
        )
        stop_response = WorkflowStopResponse(
            stop_event_id=stop_event.stop_event_id,
            responder_name="operator",
            action=WorkflowResponseAction.MODIFY,
            notes="Please adjust the scope.",
        )

        store.upsert_watcher(watcher_definition)
        store.upsert_notification_route(route_definition)
        store.record_stop_event(stop_event)
        store.record_stop_response(stop_response)

        assert store.list_watchers()[0].watcher_name == "servicenow"
        assert store.list_notification_routes()[0].route_name == "discord"
        assert store.list_pending_stop_events()[0].workflow_name == "default"


def test_purge_resolved_stop_events_keeps_pending_and_recent():
    """GIVEN resolved-old, resolved-recent, and pending stop events WHEN purging past a cutoff
    THEN only the resolved event older than the cutoff is removed; pending is always kept."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")

        resolved_old = WorkflowStopEvent(
            workflow_name="resolved_old", stop_reason="gap", stop_summary="done",
            requires_response=False, created_at="2026-05-01T00:00:00+00:00",
        )
        resolved_recent = WorkflowStopEvent(
            workflow_name="resolved_recent", stop_reason="gap", stop_summary="done",
            requires_response=False, created_at="2026-05-28T00:00:00+00:00",
        )
        pending_old = WorkflowStopEvent(
            workflow_name="pending_old", stop_reason="gap", stop_summary="waiting",
            requires_response=True, created_at="2026-04-01T00:00:00+00:00",
        )
        for stop_event in (resolved_old, resolved_recent, pending_old):
            store.record_stop_event(stop_event)

        purged_count = store.purge_resolved_stop_events_older_than("2026-05-15T00:00:00+00:00")

        assert purged_count == 1
        remaining_ids = {event.stop_event_id for event in store.list_all_stop_events()}
        assert resolved_old.stop_event_id not in remaining_ids
        assert resolved_recent.stop_event_id in remaining_ids
        assert pending_old.stop_event_id in remaining_ids  # pending preserved regardless of age


def test_delete_all_stop_events_clears_events_and_responses():
    """GIVEN stored events + responses WHEN delete_all is called THEN the count is returned and all are gone."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        stop_event = WorkflowStopEvent(workflow_name="x", stop_reason="gap", stop_summary="s")
        store.record_stop_event(stop_event)
        store.record_stop_response(
            WorkflowStopResponse(
                stop_event_id=stop_event.stop_event_id,
                responder_name="op",
                action=WorkflowResponseAction.APPROVE,
                notes="ok",
            )
        )

        deleted_count = store.delete_all_stop_events()

        assert deleted_count == 1
        assert store.list_all_stop_events() == []


def test_resolve_default_database_path_prefers_environment_override(monkeypatch):
    """GIVEN ADMIN_CONSOLE_DB_PATH is set WHEN resolving defaults THEN that path is used."""
    configured_database_path = r"C:\temp\custom-admin.sqlite3"
    monkeypatch.setenv("ADMIN_CONSOLE_DB_PATH", configured_database_path)

    resolved_database_path = resolve_default_database_path()

    assert resolved_database_path == configured_database_path


def test_resolve_default_database_path_defaults_to_shared_path_when_no_files_exist(monkeypatch):
    """GIVEN no env override and no existing db files WHEN resolving defaults THEN shared path is selected."""
    monkeypatch.delenv("ADMIN_CONSOLE_DB_PATH", raising=False)
    monkeypatch.setattr(os.path, "exists", lambda candidate_path: False)

    resolved_database_path = resolve_default_database_path()

    assert resolved_database_path == DEFAULT_SHARED_DATABASE_PATH


def test_resolve_default_database_path_uses_legacy_path_when_shared_missing(monkeypatch):
    """GIVEN legacy db exists and shared db missing WHEN resolving defaults THEN legacy path is reused."""
    monkeypatch.delenv("ADMIN_CONSOLE_DB_PATH", raising=False)

    def fake_path_exists(candidate_path: str) -> bool:
        return candidate_path == LEGACY_DEFAULT_DATABASE_PATH

    monkeypatch.setattr(os.path, "exists", fake_path_exists)

    resolved_database_path = resolve_default_database_path()

    assert resolved_database_path == LEGACY_DEFAULT_DATABASE_PATH


def test_full_config_round_trip_persists_workflow_blueprint():
    """GIVEN full config with workflow blueprint WHEN saved and loaded THEN blueprint values are preserved."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        workflow_blueprint = WorkflowBlueprintConfig(
            pipeline_steps=[
                "intake",
                "validation",
                "jira_create",
                "servicenow_writeback",
                "gap_analysis",
                "hitl_pause",
            ],
            is_not_ready_path_enabled=True,
            ready_path_steps=["jira_create", "servicenow_writeback"],
            not_ready_path_steps=["gap_analysis", "hitl_pause", "jira_create", "servicenow_writeback"],
        )
        config = AdminConsoleConfig(
            config_id="default",
            config_name="Default Workflow Configuration",
            workflow_blueprint=workflow_blueprint,
        )

        store.upsert_full_config(config)
        restored_config = store.get_active_config()

        assert restored_config is not None
        assert restored_config.workflow_blueprint == workflow_blueprint


def test_full_config_round_trip_persists_composed_action_steps():
    """GIVEN a blueprint with composed action steps (two creates) WHEN saved and loaded THEN they
    survive — action steps ride workflow_blueprint_json, so this guards the store-gotcha for them."""
    from admin_console_models import ActionStep

    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        workflow_blueprint = WorkflowBlueprintConfig(
            pipeline_steps=["intake", "validation", "jira_create", "servicenow_writeback"],
            is_not_ready_path_enabled=False,
            ready_path_steps=["jira_create", "servicenow_writeback"],
            not_ready_path_steps=[],
            action_steps=[
                ActionStep("g1", "create", "github", {"repo": "acme/widgets"}),
                ActionStep("c1", "create", "jira", {}),
                ActionStep("w1", "writeback", "servicenow", {}),
            ],
        )
        config = AdminConsoleConfig(
            config_id="default",
            config_name="cfg",
            workflow_blueprint=workflow_blueprint,
        )

        store.upsert_full_config(config)
        restored_config = store.get_active_config()

        assert restored_config is not None
        assert restored_config.workflow_blueprint.action_steps == workflow_blueprint.action_steps
        assert restored_config.workflow_blueprint.action_steps[0].config == {"repo": "acme/widgets"}


def test_full_config_round_trip_persists_github_connection():
    """GIVEN a GitHub write-connector config WHEN saved and loaded THEN it survives — guards the
    store-gotcha for the new github_json column."""
    from admin_console_models import GitHubConnectionConfig

    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        config = AdminConsoleConfig(
            config_id="default",
            config_name="cfg",
            github=GitHubConnectionConfig(
                repo="acme/widgets",
                app_id="123456",
                private_key="-----BEGIN PRIVATE KEY-----\nkey\n-----END PRIVATE KEY-----",
                installation_id="789",
                default_labels=["intake"],
            ),
        )

        store.upsert_full_config(config)
        restored_config = store.get_active_config()

        assert restored_config is not None
        assert restored_config.github == config.github


def test_full_config_round_trip_persists_langfuse_connection():
    """GIVEN Langfuse observability credentials WHEN saved and loaded THEN they survive — guards the
    store-gotcha where the missing langfuse_json column made Observability always read back
    'not configured' even though the keys were saved."""
    from admin_console_models import LangfuseConfig

    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        config = AdminConsoleConfig(
            config_id="default",
            config_name="cfg",
            langfuse=LangfuseConfig(
                is_enabled=True,
                public_key="pk-lf-123",
                secret_key="sk-lf-456",
                host="https://cloud.langfuse.com",
            ),
        )

        store.upsert_full_config(config)
        restored_config = store.get_active_config()

        assert restored_config is not None
        assert restored_config.langfuse == config.langfuse


def test_full_config_round_trip_persists_custom_templates_and_close_settings():
    """GIVEN custom templates and close-on-production settings WHEN saved and loaded THEN both
    survive — guards the bug where these sections were silently dropped by the store."""
    from admin_console_models import ServiceNowCloseConfig

    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        config = AdminConsoleConfig(
            config_id="default",
            config_name="cfg",
            custom_templates=[
                {"id": "cust_abc", "name": "My Template", "description": "d", "icon": "🧪",
                 "category": "Custom", "config_snapshot": {"runner": {}}},
            ],
            servicenow_close=ServiceNowCloseConfig(
                jira_done_statuses=["Released", "Done"],
                snow_close_state="6",
                snow_close_code="Resolved by request",
                close_comment="done in prod",
            ),
        )

        store.upsert_full_config(config)
        restored = store.get_active_config()

        assert restored is not None
        assert len(restored.custom_templates) == 1
        assert restored.custom_templates[0]["name"] == "My Template"
        assert restored.servicenow_close.jira_done_statuses == ["Released", "Done"]
        assert restored.servicenow_close.snow_close_state == "6"
        assert restored.servicenow_close.snow_close_code == "Resolved by request"
        assert restored.servicenow_close.close_comment == "done in prod"


# ── Field mapping config store methods ────────────────────────────────────────

from admin_console_models import (  # noqa: E402
    FieldMappingConfig,
    JiraFieldMappingEntry,
    SnowReadFieldEntry,
    SnowWriteBackFieldEntry,
)


def _store_with_active_config(db_path: str) -> "AdminConsoleStore":
    """Create a store pre-seeded with an active full_config row.

    upsert_field_mapping_config is UPDATE-only on the active full_config row, so
    a config row must exist before field-mapping tests can exercise persistence.
    """
    from admin_console_models import AdminConsoleConfig
    store = AdminConsoleStore(database_path=db_path)
    store.upsert_full_config(AdminConsoleConfig(config_id="default", config_name="test-config"))
    return store


def test_get_field_mapping_config_returns_default_when_nothing_stored():
    """GIVEN a fresh store with no field mapping saved WHEN get_field_mapping_config is called
    THEN the built-in default (summary, description fields) is returned."""
    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")
        config = store.get_field_mapping_config()
        expected = FieldMappingConfig.default()
        assert config.jira_fields == expected.jira_fields
        assert config.snow_read_fields == expected.snow_read_fields


def test_upsert_field_mapping_config_persists_and_is_retrievable():
    """GIVEN a custom field mapping and an existing full_config row WHEN upserted
    THEN get_field_mapping_config returns the custom config."""
    with tempfile.TemporaryDirectory() as tmp:
        store = _store_with_active_config(f"{tmp}/admin.sqlite3")
        custom = FieldMappingConfig(
            jira_fields=(JiraFieldMappingEntry("customfield_99999", "po_responses", "PO Notes", True),),
            snow_read_fields=(SnowReadFieldEntry("u_business_value", "custom", "Business Value", True),),
            snow_write_fields=(SnowWriteBackFieldEntry("u_jira_key", "jira_issue_id", "Jira Key", True),),
        )
        store.upsert_field_mapping_config(custom)
        restored = store.get_field_mapping_config()

        assert len(restored.jira_fields) == 1
        assert restored.jira_fields[0].jira_field_key == "customfield_99999"
        assert restored.snow_read_fields[0].snow_field_name == "u_business_value"
        assert restored.snow_write_fields[0].snow_field_name == "u_jira_key"


def test_upsert_field_mapping_config_is_idempotent():
    """GIVEN two successive upserts WHEN retrieving THEN the latest config wins."""
    with tempfile.TemporaryDirectory() as tmp:
        store = _store_with_active_config(f"{tmp}/admin.sqlite3")
        first = FieldMappingConfig(
            jira_fields=(JiraFieldMappingEntry("summary", "ticket_title", "Summary", True),),
        )
        second = FieldMappingConfig(
            jira_fields=(
                JiraFieldMappingEntry("summary", "ticket_title", "Summary", True),
                JiraFieldMappingEntry("description", "ticket_description", "Desc", True),
            ),
        )
        store.upsert_field_mapping_config(first)
        store.upsert_field_mapping_config(second)
        restored = store.get_field_mapping_config()

        assert len(restored.jira_fields) == 2


def test_field_mapping_config_survives_store_restart():
    """GIVEN a config saved to SQLite WHEN a new store instance opens the same DB THEN config persists."""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = f"{tmp}/admin.sqlite3"
        _store_with_active_config(db_path).upsert_field_mapping_config(
            FieldMappingConfig(
                snow_write_fields=(SnowWriteBackFieldEntry("u_jira_key", "jira_issue_id", "Jira Key", True),),
            )
        )
        restored = AdminConsoleStore(database_path=db_path).get_field_mapping_config()
        assert restored.snow_write_fields[0].snow_field_name == "u_jira_key"


# ── Workflow template gallery ──────────────────────────────────────────────────


def test_store_seeds_four_builtin_templates_on_init():
    """GIVEN a fresh store WHEN it initializes THEN the four built-in templates are present."""
    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")

        templates = store.list_workflow_templates()

        template_ids = {template.template_id for template in templates}
        assert template_ids == {
            "sdlc_feature_delivery",
            "itsm_incident_response",
            "bpa_approval",
            "customer_request",
        }
        assert all(template.is_builtin for template in templates)


def test_seed_builtin_templates_is_idempotent_and_refreshes():
    """GIVEN built-in templates already seeded WHEN re-seeded THEN the count stays four (no duplicates)."""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = f"{tmp}/admin.sqlite3"
        store = AdminConsoleStore(database_path=db_path)

        store.seed_builtin_templates()
        store.seed_builtin_templates()

        assert len(store.list_workflow_templates()) == 4
        # A second store opening the same DB (simulating a redeploy) also stays at four.
        assert len(AdminConsoleStore(database_path=db_path).list_workflow_templates()) == 4


def test_get_workflow_template_returns_named_template_and_none_for_unknown():
    """GIVEN seeded templates WHEN fetched by ID THEN the right template returns; unknown IDs return None."""
    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")

        sdlc = store.get_workflow_template("sdlc_feature_delivery")
        assert sdlc is not None
        assert sdlc.name == "Software Feature Delivery"
        assert "workflow_blueprint" in sdlc.config

        assert store.get_workflow_template("does_not_exist") is None


def test_apply_workflow_template_writes_all_sections_and_preserves_credentials():
    """GIVEN an active config holding operator credentials WHEN a template is applied
    THEN the structural sections are overwritten but the ServiceNow/Jira credentials survive."""
    from admin_console_models import (
        AdminConsoleConfig,
        JiraConnectionConfig,
        ServiceNowConnectionConfig,
    )

    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")
        store.upsert_full_config(
            AdminConsoleConfig(
                config_id="default",
                config_name="operator-config",
                servicenow=ServiceNowConnectionConfig(
                    instance_url="https://acme.service-now.com",
                    username="svc_account",
                    password="super-secret",
                ),
                jira=JiraConnectionConfig(
                    base_url="https://acme.atlassian.net",
                    username="bot@acme.com",
                    api_token="jira-secret-token",
                ),
            )
        )

        applied_config = store.apply_workflow_template("bpa_approval")

        # Structural section came from the BPA template (straight-through, no HITL path).
        assert applied_config.workflow_blueprint.is_not_ready_path_enabled is False
        # Operator credentials are preserved, never wiped by the template.
        assert applied_config.servicenow is not None
        assert applied_config.servicenow.password == "super-secret"
        assert applied_config.jira is not None
        assert applied_config.jira.api_token == "jira-secret-token"
        # Build and production configs were written from the template.
        assert store.get_build_workflow_config().ai_planning_enabled is False
        assert store.get_production_workflow_config().monitoring_enabled is False
        # The active-config identity is preserved (same row updated in place).
        assert store.get_active_config().config_id == "default"


def test_apply_workflow_template_preserves_existing_github_token():
    """GIVEN a stored GitHub token WHEN a template is applied THEN the secret token is preserved."""
    from admin_console_models import AdminConsoleConfig, BuildWorkflowConfig

    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")
        store.upsert_full_config(AdminConsoleConfig(config_id="default", config_name="cfg"))
        store.save_build_workflow_config(
            BuildWorkflowConfig(github_api_token="ghp_secret", github_repo_url="https://github.com/acme/app")
        )

        store.apply_workflow_template("sdlc_feature_delivery")

        build_config = store.get_build_workflow_config()
        assert build_config.github_api_token == "ghp_secret"
        assert build_config.github_repo_url == "https://github.com/acme/app"
        # Template structural fields still applied on top of the preserved secret.
        assert build_config.ai_planning_enabled is True


def test_apply_unknown_workflow_template_raises_key_error():
    """GIVEN no matching template WHEN apply is called THEN a KeyError is raised."""
    import pytest

    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")
        with pytest.raises(KeyError):
            store.apply_workflow_template("nonexistent_template")


# ── Configurator chat sessions ─────────────────────────────────────────────────


def test_get_chat_session_returns_empty_list_when_absent():
    """GIVEN no stored chat WHEN loaded THEN an empty history is returned."""
    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")
        assert store.get_chat_session("chat_unknown") == []


def test_chat_session_round_trips_messages_including_tool_blocks():
    """GIVEN a history with tool blocks WHEN saved and reloaded THEN it round-trips unchanged."""
    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")
        messages = [
            {"role": "user", "content": "set up SDLC"},
            {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "Applying it"},
                    {"type": "tool_use", "id": "toolu_1", "name": "apply_workflow_template", "input": {"template_id": "sdlc_feature_delivery"}},
                ],
            },
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "{\"saved\": true}"}]},
        ]
        store.save_chat_session("chat_abc", messages)

        assert store.get_chat_session("chat_abc") == messages
        # A second store opening the same DB sees the persisted history.
        assert AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3").get_chat_session("chat_abc") == messages


def test_save_chat_session_is_idempotent_update():
    """GIVEN an existing chat WHEN saved again THEN the row is updated, not duplicated."""
    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")
        store.save_chat_session("chat_x", [{"role": "user", "content": "first"}])
        store.save_chat_session("chat_x", [{"role": "user", "content": "second"}])
        assert store.get_chat_session("chat_x") == [{"role": "user", "content": "second"}]


# ── U4: pending-approvals counter excludes response-stamped events ──────────────


def test_count_pending_stop_events_excludes_responded_events():
    """GIVEN an event that has a recorded response but was never resolved THEN it is not counted."""
    with tempfile.TemporaryDirectory() as tmp:
        store = AdminConsoleStore(database_path=f"{tmp}/admin.sqlite3")
        responded = WorkflowStopEvent(workflow_name="INC1", stop_reason="gap", stop_summary="s")
        genuinely_pending = WorkflowStopEvent(workflow_name="INC2", stop_reason="gap", stop_summary="s")
        store.record_stop_event(responded)
        store.record_stop_event(genuinely_pending)
        # A response was recorded for the first event, but requires_response was left at 1
        # (the stale path that kept the dashboard badge stuck). It must not be counted.
        store.record_stop_response(
            WorkflowStopResponse(
                stop_event_id=responded.stop_event_id,
                responder_name="op",
                action=WorkflowResponseAction.APPROVE,
                notes="ok",
            )
        )

        # list_pending still returns both (it only checks the flag), but the count excludes
        # the response-stamped one — so the dashboard badge reflects only real pending work.
        assert len(store.list_pending_stop_events()) == 2
        assert store.count_pending_stop_events() == 1


# ── U1: legacy build_waiting_* stop-event names migrate to ticket IDs ────────────


def test_legacy_build_waiting_stop_event_name_migrates_to_ticket_id():
    """GIVEN an old build_waiting_* stop event WHEN the store reopens THEN its name shows the ticket."""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = f"{tmp}/admin.sqlite3"
        store = AdminConsoleStore(database_path=db_path)
        store.record_stop_event(
            WorkflowStopEvent(
                workflow_name="build_waiting_pr_review",
                stop_reason="pr_review",
                stop_summary="Waiting for PR review",
                payload={"ticket_id": "INC0010099", "raw_title": "Fix invoice rounding"},
            )
        )

        # Reopening the store runs the idempotent migration.
        reopened = AdminConsoleStore(database_path=db_path)
        migrated = reopened.list_all_stop_events()[0]
        assert migrated.workflow_name == "INC0010099 — Fix invoice rounding"
        # Idempotent: a third open leaves it unchanged (no rows match build_waiting_% anymore).
        assert AdminConsoleStore(database_path=db_path).list_all_stop_events()[0].workflow_name == (
            "INC0010099 — Fix invoice rounding"
        )
