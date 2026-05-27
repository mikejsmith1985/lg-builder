"""
SQLite-backed storage for the workflow admin console.

The store keeps workflow definitions, watchers, notification routes, stop events, and
human responses in one place so the control plane can survive process restarts.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
import os
import sqlite3
from typing import Any

from admin_console_models import (
    DEFAULT_STORAGE_FILE_NAME,
    WorkflowDefinition,
    WorkflowNotificationRouteDefinition,
    WorkflowResponseAction,
    WorkflowRuleSetDefinition,
    WorkflowStopEvent,
    WorkflowStopResponse,
    WorkflowWatcherDefinition,
)


DEFAULT_ADMIN_CONSOLE_STORAGE_DIRECTORY = ".workflow_admin"


class AdminConsoleStore:
    """Persist admin-console configuration and workflow stop history in SQLite."""

    def __init__(self, database_path: str | None = None):
        self.database_path = database_path or os.path.join(
            DEFAULT_ADMIN_CONSOLE_STORAGE_DIRECTORY,
            DEFAULT_STORAGE_FILE_NAME,
        )
        database_directory = os.path.dirname(self.database_path)
        if database_directory:
            os.makedirs(database_directory, exist_ok=True)
        self._initialize_database()

    def _initialize_database(self) -> None:
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_definitions (
                    workflow_name TEXT PRIMARY KEY,
                    description TEXT NOT NULL,
                    is_active INTEGER NOT NULL,
                    version INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS watchers (
                    watcher_name TEXT PRIMARY KEY,
                    is_enabled INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS notification_routes (
                    route_name TEXT PRIMARY KEY,
                    is_enabled INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_stop_events (
                    stop_event_id TEXT PRIMARY KEY,
                    workflow_name TEXT NOT NULL,
                    requires_response INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_stop_responses (
                    response_id TEXT PRIMARY KEY,
                    stop_event_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            database_connection.commit()

    def seed_default_configuration(self) -> WorkflowDefinition:
        """Create the default workflow definition if the store is empty."""
        existing_definition = self.get_workflow_definition()
        if existing_definition is not None:
            return existing_definition
        default_definition = WorkflowDefinition.create_default()
        self.upsert_workflow_definition(default_definition)
        return default_definition

    def upsert_workflow_definition(self, workflow_definition: WorkflowDefinition) -> None:
        """Store or replace a workflow definition."""
        serialized_payload = json.dumps(workflow_definition.to_dict(), indent=2, sort_keys=True)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO workflow_definitions (
                    workflow_name,
                    description,
                    is_active,
                    version,
                    payload_json,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workflow_name) DO UPDATE SET
                    description = excluded.description,
                    is_active = excluded.is_active,
                    version = excluded.version,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    workflow_definition.workflow_name,
                    workflow_definition.description,
                    int(workflow_definition.is_active),
                    workflow_definition.version,
                    serialized_payload,
                    workflow_definition.created_at,
                    workflow_definition.updated_at,
                ),
            )
            database_connection.commit()

    def list_workflow_definitions(self) -> list[WorkflowDefinition]:
        """Return all workflow definitions sorted by workflow name."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                "SELECT payload_json FROM workflow_definitions ORDER BY workflow_name"
            ).fetchall()
        return [WorkflowDefinition.from_dict(json.loads(selected_row[0])) for selected_row in selected_rows]

    def get_workflow_definition(self, workflow_name: str = "default") -> WorkflowDefinition | None:
        """Load one workflow definition by name."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT payload_json FROM workflow_definitions WHERE workflow_name = ?",
                (workflow_name,),
            ).fetchone()
        if selected_row is None:
            return None
        return WorkflowDefinition.from_dict(json.loads(selected_row[0]))

    def upsert_watcher(self, watcher_definition: WorkflowWatcherDefinition) -> None:
        """Store or replace a watcher definition."""
        self._upsert_named_record(
            table_name="watchers",
            record_name=watcher_definition.watcher_name,
            is_enabled=watcher_definition.is_enabled,
            payload=watcher_definition.to_dict(),
        )

    def list_watchers(self) -> list[WorkflowWatcherDefinition]:
        """Return all configured watchers."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                "SELECT payload_json FROM watchers ORDER BY watcher_name"
            ).fetchall()
        return [
            WorkflowWatcherDefinition(
                watcher_name=watcher_payload["watcher_name"],
                source_system=watcher_payload["source_system"],
                trigger_mode=watcher_payload["trigger_mode"],
                trigger_query=watcher_payload["trigger_query"],
                is_enabled=bool(watcher_payload.get("is_enabled", True)),
                poll_interval_seconds=float(watcher_payload.get("poll_interval_seconds", 15.0)),
                metadata=dict(watcher_payload.get("metadata", {})),
            )
            for watcher_payload in (json.loads(selected_row[0]) for selected_row in selected_rows)
        ]

    def upsert_notification_route(self, route_definition: WorkflowNotificationRouteDefinition) -> None:
        """Store or replace a notification route."""
        self._upsert_named_record(
            table_name="notification_routes",
            record_name=route_definition.route_name,
            is_enabled=route_definition.is_enabled,
            payload=route_definition.to_dict(),
        )

    def list_notification_routes(self) -> list[WorkflowNotificationRouteDefinition]:
        """Return all configured notification routes."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                "SELECT payload_json FROM notification_routes ORDER BY route_name"
            ).fetchall()
        return [
            WorkflowNotificationRouteDefinition(
                route_name=route_payload["route_name"],
                channel_type=route_payload["channel_type"],
                destination=route_payload["destination"],
                is_enabled=bool(route_payload.get("is_enabled", True)),
                metadata=dict(route_payload.get("metadata", {})),
            )
            for route_payload in (json.loads(selected_row[0]) for selected_row in selected_rows)
        ]

    def record_stop_event(self, stop_event: WorkflowStopEvent) -> None:
        """Persist a workflow stop event so responders can review it later."""
        serialized_payload = json.dumps(stop_event.to_dict(), indent=2, sort_keys=True)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO workflow_stop_events (
                    stop_event_id,
                    workflow_name,
                    requires_response,
                    payload_json,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(stop_event_id) DO UPDATE SET
                    workflow_name = excluded.workflow_name,
                    requires_response = excluded.requires_response,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    stop_event.stop_event_id,
                    stop_event.workflow_name,
                    int(stop_event.requires_response),
                    serialized_payload,
                    stop_event.created_at,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            database_connection.commit()

    def record_stop_response(self, stop_response: WorkflowStopResponse) -> None:
        """Persist a workflow stop response and update the matching event payload."""
        serialized_payload = json.dumps(stop_response.to_dict(), indent=2, sort_keys=True)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO workflow_stop_responses (
                    response_id,
                    stop_event_id,
                    action,
                    payload_json,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    stop_response.response_id,
                    stop_response.stop_event_id,
                    stop_response.action.value,
                    serialized_payload,
                    stop_response.created_at,
                ),
            )
            database_connection.commit()

    def list_pending_stop_events(self) -> list[WorkflowStopEvent]:
        """Return all stop events that still require a human response."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                """
                SELECT payload_json
                FROM workflow_stop_events
                WHERE requires_response = 1
                ORDER BY created_at DESC
                """
            ).fetchall()
        return [WorkflowStopEvent(**json.loads(selected_row[0])) for selected_row in selected_rows]

    def _upsert_named_record(
        self,
        table_name: str,
        record_name: str,
        is_enabled: bool,
        payload: dict[str, Any],
    ) -> None:
        serialized_payload = json.dumps(payload, indent=2, sort_keys=True)
        created_at = payload.get("created_at") or datetime.now(timezone.utc).isoformat()
        updated_at = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                f"""
                INSERT INTO {table_name} (
                    {self._record_name_column(table_name)},
                    is_enabled,
                    payload_json,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT({self._record_name_column(table_name)}) DO UPDATE SET
                    is_enabled = excluded.is_enabled,
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    record_name,
                    int(is_enabled),
                    serialized_payload,
                    created_at,
                    updated_at,
                ),
            )
            database_connection.commit()

    def _record_name_column(self, table_name: str) -> str:
        if table_name == "watchers":
            return "watcher_name"
        if table_name == "notification_routes":
            return "route_name"
        raise ValueError(f"Unsupported table for named record storage: {table_name}")

    # ── Delete helpers ────────────────────────────────────────────────────────

    def delete_workflow_definition(self, workflow_name: str) -> bool:
        """Remove a workflow definition by name. Returns True if a row was deleted."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            cursor = database_connection.execute(
                "DELETE FROM workflow_definitions WHERE workflow_name = ?",
                (workflow_name,),
            )
            database_connection.commit()
        return cursor.rowcount > 0

    def delete_watcher(self, watcher_name: str) -> bool:
        """Remove a watcher by name. Returns True if a row was deleted."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            cursor = database_connection.execute(
                "DELETE FROM watchers WHERE watcher_name = ?",
                (watcher_name,),
            )
            database_connection.commit()
        return cursor.rowcount > 0

    def delete_notification_route(self, route_name: str) -> bool:
        """Remove a notification route by name. Returns True if a row was deleted."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            cursor = database_connection.execute(
                "DELETE FROM notification_routes WHERE route_name = ?",
                (route_name,),
            )
            database_connection.commit()
        return cursor.rowcount > 0

    # ── Stop event query helpers ──────────────────────────────────────────────

    def get_stop_event(self, stop_event_id: str) -> WorkflowStopEvent | None:
        """Load one stop event by ID. Returns None if not found."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT payload_json FROM workflow_stop_events WHERE stop_event_id = ?",
                (stop_event_id,),
            ).fetchone()
        if selected_row is None:
            return None
        return WorkflowStopEvent(**json.loads(selected_row[0]))

    def list_all_stop_events(self) -> list[WorkflowStopEvent]:
        """Return all stop events regardless of resolution status, newest first."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                "SELECT payload_json FROM workflow_stop_events ORDER BY created_at DESC"
            ).fetchall()
        return [WorkflowStopEvent(**json.loads(selected_row[0])) for selected_row in selected_rows]

    def list_resolved_stop_events(self) -> list[WorkflowStopEvent]:
        """Return stop events that have already been approved or rejected, newest first."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                """
                SELECT payload_json
                FROM workflow_stop_events
                WHERE requires_response = 0
                ORDER BY created_at DESC
                """
            ).fetchall()
        return [WorkflowStopEvent(**json.loads(selected_row[0])) for selected_row in selected_rows]

    def resolve_stop_event(self, stop_event_id: str) -> bool:
        """
        Mark a stop event as resolved so the workflow runner knows a decision was made.

        Updates both the requires_response column (used for fast filtering) and the
        payload_json blob (used when loading the full object) so they stay in sync.
        Returns True if a row was updated.
        """
        existing_stop_event = self.get_stop_event(stop_event_id)
        if existing_stop_event is None:
            return False
        now_iso = datetime.now(timezone.utc).isoformat()
        resolved_payload = existing_stop_event.to_dict()
        resolved_payload["requires_response"] = False
        serialized_payload = json.dumps(resolved_payload, indent=2, sort_keys=True)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            cursor = database_connection.execute(
                """
                UPDATE workflow_stop_events
                SET requires_response = 0, payload_json = ?, updated_at = ?
                WHERE stop_event_id = ?
                """,
                (serialized_payload, now_iso, stop_event_id),
            )
            database_connection.commit()
        return cursor.rowcount > 0
