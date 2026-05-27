"""
Tests for the SQLite-backed admin console store.
"""

from __future__ import annotations

import tempfile

from admin_console_models import (
    WorkflowNotificationRouteDefinition,
    WorkflowResponseAction,
    WorkflowStopEvent,
    WorkflowStopResponse,
    WorkflowWatcherDefinition,
)
from admin_console_store import AdminConsoleStore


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
