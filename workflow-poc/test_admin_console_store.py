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
