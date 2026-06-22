"""
SQLite-backed storage for the workflow admin console.

The store keeps workflow definitions, watchers, notification routes, stop events, and
human responses in one place so the control plane can survive process restarts.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import asdict, replace
from datetime import datetime, timezone
import json
import os
import sqlite3
from typing import Any

from repo_run import RepoRunTarget, TestRunResult

from admin_console_models import (
    AdminConsoleConfig,
    BuildWorkflowConfig,
    DEFAULT_STORAGE_FILE_NAME,
    DodConfig,
    FieldMappingConfig,
    GitHubConnectionConfig,
    JiraConnectionConfig,
    LangfuseConfig,
    NotificationChannelConfig,
    PipelineErrorConfig,
    ProductionWorkflowConfig,
    RuntimeExperienceConfig,
    RunnerConfig,
    ServiceNowCloseConfig,
    ServiceNowConnectionConfig,
    ValidationKeywordConfig,
    WorkflowBlueprintConfig,
    WorkflowDefinition,
    WorkflowExecutionLogEntry,
    WorkflowNotificationRouteDefinition,
    WorkflowResponseAction,
    WorkflowRuleSetDefinition,
    WorkflowStopEvent,
    WorkflowStopResponse,
    WorkflowTemplate,
    WorkflowWatcherDefinition,
)
from schemas import BuildState, ProductionState
from workflow_template_catalog import build_builtin_templates
from agent_registry import AgentRecord, build_builtin_agents
from workflow_registry import Workflow, build_builtin_workflows


DEFAULT_ADMIN_CONSOLE_STORAGE_DIRECTORY = ".workflow_admin"
DEFAULT_STORAGE_ENVIRONMENT_VARIABLE_NAME = "ADMIN_CONSOLE_DB_PATH"
DEFAULT_SHARED_DATABASE_FILE_NAME = "admin.sqlite3"
MODULE_DIRECTORY_PATH = os.path.dirname(os.path.abspath(__file__))
DEFAULT_SHARED_DATABASE_PATH = os.path.join(MODULE_DIRECTORY_PATH, DEFAULT_SHARED_DATABASE_FILE_NAME)
LEGACY_DEFAULT_DATABASE_PATH = os.path.join(DEFAULT_ADMIN_CONSOLE_STORAGE_DIRECTORY, DEFAULT_STORAGE_FILE_NAME)


def resolve_default_database_path() -> str:
    """Resolve the default SQLite path shared across API and runner processes."""
    configured_database_path = os.environ.get(DEFAULT_STORAGE_ENVIRONMENT_VARIABLE_NAME)
    if configured_database_path:
        return configured_database_path
    if os.path.exists(DEFAULT_SHARED_DATABASE_PATH):
        return DEFAULT_SHARED_DATABASE_PATH
    if os.path.exists(LEGACY_DEFAULT_DATABASE_PATH):
        return LEGACY_DEFAULT_DATABASE_PATH
    return DEFAULT_SHARED_DATABASE_PATH


class AdminConsoleStore:
    """Persist admin-console configuration and workflow stop history in SQLite."""

    def __init__(self, database_path: str | None = None):
        self.database_path = database_path or resolve_default_database_path()
        database_directory = os.path.dirname(self.database_path)
        if database_directory:
            os.makedirs(database_directory, exist_ok=True)
        self._initialize_database()
        # Seed (and refresh) the built-in gallery templates on every cold start so a
        # redeploy always carries the latest template definitions. This is idempotent.
        self.seed_builtin_templates()
        # Likewise seed the built-in agent registry (the existing code agents as records) so the
        # supervisor always has the current workforce to route over. Idempotent across restarts.
        self.seed_builtin_agents()
        # Seed the built-in workflow library (Workflow #1 = the live SDLC flow) so the viewer and the
        # supervisor share one registered catalog of flows. Idempotent across restarts.
        self.seed_builtin_workflows()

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
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS full_config (
                    config_id TEXT PRIMARY KEY,
                    config_name TEXT NOT NULL,
                    is_active INTEGER NOT NULL,
                    servicenow_json TEXT,
                    jira_json TEXT,
                    github_json TEXT,
                    runner_json TEXT NOT NULL,
                    validation_json TEXT NOT NULL,
                    runtime_json TEXT,
                    workflow_blueprint_json TEXT,
                    channels_json TEXT NOT NULL,
                    custom_templates_json TEXT,
                    servicenow_close_json TEXT,
                    langfuse_json TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_execution_log (
                    log_id TEXT PRIMARY KEY,
                    ticket_id TEXT NOT NULL,
                    checkpoint_id TEXT,
                    level TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    message TEXT NOT NULL,
                    detail_json TEXT NOT NULL DEFAULT '{}',
                    actor TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_exec_log_ticket ON workflow_execution_log(ticket_id)"
            )
            database_connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_exec_log_created ON workflow_execution_log(created_at)"
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS build_workflow_runs (
                    build_run_id TEXT PRIMARY KEY,
                    intake_ticket_id TEXT NOT NULL,
                    jira_issue_id TEXT NOT NULL,
                    workflow_status TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_build_runs_jira ON build_workflow_runs(jira_issue_id)"
            )
            database_connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_build_runs_status ON build_workflow_runs(workflow_status)"
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS production_workflow_runs (
                    production_run_id TEXT PRIMARY KEY,
                    build_run_id TEXT NOT NULL,
                    jira_issue_id TEXT NOT NULL,
                    workflow_status TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_prod_runs_build ON production_workflow_runs(build_run_id)"
            )
            database_connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_prod_runs_status ON production_workflow_runs(workflow_status)"
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS build_workflow_config (
                    config_id TEXT PRIMARY KEY,
                    config_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS production_workflow_config (
                    config_id TEXT PRIMARY KEY,
                    config_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflow_templates (
                    template_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    description TEXT NOT NULL,
                    icon TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    is_builtin INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                )
                """
            )
            # The agent registry — one row per agent record. The full record (including the
            # system prompt, model, connectors, io_contract, and rails) lives in record_json; the
            # promoted name/kind/is_builtin columns exist only for ordering and kind filtering.
            # Using a single JSON blob (rather than a column per field) means new record fields are
            # a pure data change — no ALTER TABLE — so older databases never silently drop a field.
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_records (
                    agent_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    description TEXT NOT NULL,
                    record_json TEXT NOT NULL,
                    is_builtin INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                )
                """
            )
            # The workflow library — one row per workflow. The full record (trigger, description,
            # graph_ref, and the renderable graph_spec) lives in record_json; the promoted name/
            # source/is_builtin columns exist only for ordering and filtering. Same single-JSON-blob
            # approach as agent_records, so new workflow fields never need an ALTER TABLE.
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflows (
                    playbook_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    source TEXT NOT NULL,
                    record_json TEXT NOT NULL,
                    is_builtin INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                )
                """
            )
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS chat_sessions (
                    session_id TEXT PRIMARY KEY,
                    messages_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            # Per-agent config overrides — operator/assistant edits to a built-in or custom
            # agent's behavior-driving config, stored APART from the agent record so cold-start
            # re-seeding (seed_builtin_agents) can never wipe them. Sparse: values_json holds only
            # the overridden field keys; the effective config = shipped default → global → override.
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS agent_config_overrides (
                    agent_id TEXT PRIMARY KEY,
                    values_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            # Per-run repository target — which repo a member pointed a run at, plus the salted
            # owner_key derived from their token (the token itself is NEVER stored). Keyed 1:1 to a
            # build run, mirroring build_workflow_runs; full target in target_json (single blob, so
            # new fields never need an ALTER TABLE). owner_key is promoted for "my runs" filtering.
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS build_run_repo_targets (
                    build_run_id TEXT PRIMARY KEY,
                    owner_key TEXT NOT NULL,
                    target_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            # Single-use callback grant — authorizes exactly one job execution to post results for
            # exactly one run, so a hostile repo's code can't post fake results for another run.
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS build_run_callbacks (
                    build_run_id TEXT PRIMARY KEY,
                    callback_token TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    is_used INTEGER NOT NULL DEFAULT 0,
                    is_started INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            # is_started distinguishes a queued run (job not yet started) from a running one, so the
            # in-flight concurrency count is accurate. Older DBs predate the column.
            callback_columns = {
                row[1] for row in database_connection.execute("PRAGMA table_info(build_run_callbacks)").fetchall()
            }
            if "is_started" not in callback_columns:
                database_connection.execute(
                    "ALTER TABLE build_run_callbacks ADD COLUMN is_started INTEGER NOT NULL DEFAULT 0"
                )
            # The definitive test outcome a job posts back for a run (one row per run).
            database_connection.execute(
                """
                CREATE TABLE IF NOT EXISTS build_run_test_results (
                    build_run_id TEXT PRIMARY KEY,
                    result_json TEXT NOT NULL
                )
                """
            )
            configured_columns = {
                selected_row[1]
                for selected_row in database_connection.execute("PRAGMA table_info(full_config)").fetchall()
            }
            if "runtime_json" not in configured_columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN runtime_json TEXT")
            if "workflow_blueprint_json" not in configured_columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN workflow_blueprint_json TEXT")
            if "field_mappings_json" not in configured_columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN field_mappings_json TEXT")
            # Custom saved templates and close-on-production settings were added later; older
            # DBs lack these columns and would silently drop those sections on save.
            if "custom_templates_json" not in configured_columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN custom_templates_json TEXT")
            if "servicenow_close_json" not in configured_columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN servicenow_close_json TEXT")
            # GitHub write-connector settings (Phase 2 of composable actions); older DBs lack this
            # column and would silently drop the section on save without this migration.
            if "github_json" not in configured_columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN github_json TEXT")
            # Langfuse observability credentials; older DBs lack this column and would silently drop
            # the section on save — so the Observability page always read back "not configured".
            if "langfuse_json" not in configured_columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN langfuse_json TEXT")
            if "dod_json" not in configured_columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN dod_json TEXT")
            if "pipeline_error_json" not in configured_columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN pipeline_error_json TEXT")
            if "workflow_blueprints_json" not in configured_columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN workflow_blueprints_json TEXT")
            # Migrate build/production run tables to add resume_pending columns (Phase 5).
            # Uses PRAGMA rather than try/except so the migration is idempotent on all SQLite versions.
            for migration_column in ("resume_pending_context", "resume_pending_response"):
                build_run_columns = {
                    selected_row[1]
                    for selected_row in database_connection.execute(
                        "PRAGMA table_info(build_workflow_runs)"
                    ).fetchall()
                }
                if migration_column not in build_run_columns:
                    database_connection.execute(
                        f"ALTER TABLE build_workflow_runs ADD COLUMN {migration_column} TEXT"
                    )
                production_run_columns = {
                    selected_row[1]
                    for selected_row in database_connection.execute(
                        "PRAGMA table_info(production_workflow_runs)"
                    ).fetchall()
                }
                if migration_column not in production_run_columns:
                    database_connection.execute(
                        f"ALTER TABLE production_workflow_runs ADD COLUMN {migration_column} TEXT"
                    )
            # One-time backfill: older build HITL stop events stored an internal stage name
            # (build_waiting_pr_review / build_waiting_dev) as their workflow_name, so the
            # Review Queue showed the stage instead of the ticket. Rewrite those to the
            # ticket-ID form hitl_coordinator now uses, sourcing the ticket id from the event
            # payload. Idempotent: once rewritten no rows match the build_waiting_% prefix.
            legacy_stage_rows = database_connection.execute(
                "SELECT stop_event_id, payload_json FROM workflow_stop_events "
                "WHERE workflow_name LIKE 'build_waiting_%'"
            ).fetchall()
            for legacy_stop_event_id, legacy_payload_json in legacy_stage_rows:
                try:
                    legacy_payload = json.loads(legacy_payload_json)
                except (TypeError, ValueError):
                    continue
                inner_payload = legacy_payload.get("payload") or {}
                ticket_id = str(inner_payload.get("ticket_id") or "").strip()
                if not ticket_id:
                    continue
                ticket_title = str(
                    inner_payload.get("raw_title") or inner_payload.get("ticket_title") or ""
                ).strip()
                rewritten_workflow_name = f"{ticket_id} — {ticket_title}" if ticket_title else ticket_id
                legacy_payload["workflow_name"] = rewritten_workflow_name
                database_connection.execute(
                    "UPDATE workflow_stop_events SET workflow_name = ?, payload_json = ? "
                    "WHERE stop_event_id = ?",
                    (
                        rewritten_workflow_name,
                        json.dumps(legacy_payload, indent=2, sort_keys=True),
                        legacy_stop_event_id,
                    ),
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

    def count_pending_stop_events(self) -> int:
        """Count stop events that still genuinely await a human response.

        Excludes events that already have a recorded response: an event that has been
        responded to is no longer pending even if a resolution step failed to flip its
        requires_response flag (e.g. a runner-side resolution that recorded a response but
        did not resolve the admin event). That stale-but-stamped case is what left the
        Dashboard "Pending Approvals" badge stuck above zero after everything was handled.
        """
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            (pending_count,) = database_connection.execute(
                """
                SELECT COUNT(*)
                FROM workflow_stop_events event
                WHERE event.requires_response = 1
                  AND NOT EXISTS (
                      SELECT 1 FROM workflow_stop_responses response
                      WHERE response.stop_event_id = event.stop_event_id
                  )
                """
            ).fetchone()
        return int(pending_count)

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

    def delete_stop_event(self, stop_event_id: str) -> bool:
        """Remove one stop event and its responses by ID. Returns True if an event was deleted."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                "DELETE FROM workflow_stop_responses WHERE stop_event_id = ?",
                (stop_event_id,),
            )
            cursor = database_connection.execute(
                "DELETE FROM workflow_stop_events WHERE stop_event_id = ?",
                (stop_event_id,),
            )
            database_connection.commit()
        return cursor.rowcount > 0

    def delete_all_stop_events(self) -> int:
        """Remove every stop event and response. Returns the number of events deleted.

        Used by the test-reset endpoint to give a clean slate without manual SQL.
        """
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute("DELETE FROM workflow_stop_responses")
            cursor = database_connection.execute("DELETE FROM workflow_stop_events")
            database_connection.commit()
        return cursor.rowcount

    def delete_all_build_runs(self) -> int:
        """Remove every build workflow run. Returns the number of runs deleted.

        Used by the harness reset to give the build phase a clean slate between drives so
        stale WAITING_DEV/DEPLOYING runs from a previous drive are not re-driven.
        """
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            cursor = database_connection.execute("DELETE FROM build_workflow_runs")
            database_connection.commit()
        return cursor.rowcount

    def delete_all_production_runs(self) -> int:
        """Remove every production workflow run. Returns the number of runs deleted.

        Used by the harness reset so the production phase starts each drive with no leftover
        runs from a previous chain.
        """
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            cursor = database_connection.execute("DELETE FROM production_workflow_runs")
            database_connection.commit()
        return cursor.rowcount

    def purge_resolved_stop_events_older_than(self, cutoff_timestamp_iso: str) -> int:
        """Delete resolved (no-longer-pending) stop events created before the cutoff.

        Only events with requires_response = 0 are eligible, so pending human reviews are
        never removed. Their responses are deleted first to keep the tables consistent.
        Returns the number of stop events purged.
        """
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                DELETE FROM workflow_stop_responses
                WHERE stop_event_id IN (
                    SELECT stop_event_id FROM workflow_stop_events
                    WHERE requires_response = 0 AND created_at < ?
                )
                """,
                (cutoff_timestamp_iso,),
            )
            cursor = database_connection.execute(
                "DELETE FROM workflow_stop_events WHERE requires_response = 0 AND created_at < ?",
                (cutoff_timestamp_iso,),
            )
            database_connection.commit()
        return cursor.rowcount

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

    def reopen_stop_event(self, stop_event_id: str) -> bool:
        """
        Mark a resolved stop event as pending again so it can re-enter manual review.

        This flips requires_response back to true in both indexed columns and the
        serialized payload so API readers and list filters stay consistent.
        """
        existing_stop_event = self.get_stop_event(stop_event_id)
        if existing_stop_event is None:
            return False
        now_iso = datetime.now(timezone.utc).isoformat()
        reopened_payload = existing_stop_event.to_dict()
        reopened_payload["requires_response"] = True
        serialized_payload = json.dumps(reopened_payload, indent=2, sort_keys=True)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            cursor = database_connection.execute(
                """
                UPDATE workflow_stop_events
                SET requires_response = 1, payload_json = ?, updated_at = ?
                WHERE stop_event_id = ?
                """,
                (serialized_payload, now_iso, stop_event_id),
            )
            database_connection.commit()
        return cursor.rowcount > 0

    def mark_stop_event_escalated(self, checkpoint_id: str) -> bool:
        """Mark the pending stop event for a checkpoint as escalated (payload.escalation_state).

        The SLA escalation sweep stamps the checkpoint FILE; this mirrors that onto the admin-console
        stop event (DB) that the Pipeline / Review Queue read, so an escalated checkpoint surfaces as
        'Escalated — senior review' in the UI instead of plain pending. Idempotent. Returns True when
        a matching pending stop event was updated.
        """
        if not checkpoint_id:
            return False
        for stop_event in self.list_pending_stop_events():
            if stop_event.checkpoint_id != checkpoint_id:
                continue
            updated_payload = dict(stop_event.payload)
            if updated_payload.get("escalation_state") == "escalated":
                return True  # already escalated — idempotent
            updated_payload["escalation_state"] = "escalated"
            full_record = stop_event.to_dict()
            full_record["payload"] = updated_payload
            serialized_payload = json.dumps(full_record, indent=2, sort_keys=True)
            now_iso = datetime.now(timezone.utc).isoformat()
            with closing(sqlite3.connect(self.database_path)) as database_connection:
                cursor = database_connection.execute(
                    "UPDATE workflow_stop_events SET payload_json = ?, updated_at = ? WHERE stop_event_id = ?",
                    (serialized_payload, now_iso, stop_event.stop_event_id),
                )
                database_connection.commit()
            return cursor.rowcount > 0
        return False

    # ── Execution log methods ─────────────────────────────────────────────────

    def record_execution_log_entry(self, entry: WorkflowExecutionLogEntry) -> None:
        """Append one event to the workflow execution log (never raises)."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT OR IGNORE INTO workflow_execution_log
                    (log_id, ticket_id, checkpoint_id, level, event_type,
                     message, detail_json, actor, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.log_id,
                    entry.ticket_id,
                    entry.checkpoint_id,
                    entry.level,
                    entry.event_type,
                    entry.message,
                    json.dumps(entry.detail, default=str),
                    entry.actor,
                    entry.created_at,
                ),
            )
            database_connection.commit()

    def list_execution_log_entries(
        self,
        ticket_id: str | None = None,
        checkpoint_id: str | None = None,
        limit: int = 500,
    ) -> list[WorkflowExecutionLogEntry]:
        """Return execution log entries, newest-first, with optional filters."""
        where_clauses: list[str] = []
        params: list[str | int] = []
        if ticket_id is not None:
            where_clauses.append("ticket_id = ?")
            params.append(ticket_id)
        if checkpoint_id is not None:
            where_clauses.append("checkpoint_id = ?")
            params.append(checkpoint_id)
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        params.append(limit)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            rows = database_connection.execute(
                f"""
                SELECT log_id, ticket_id, checkpoint_id, level, event_type,
                       message, detail_json, actor, created_at
                FROM workflow_execution_log
                {where_sql}
                ORDER BY created_at DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [
            WorkflowExecutionLogEntry(
                log_id=row[0],
                ticket_id=row[1],
                checkpoint_id=row[2],
                level=row[3],
                event_type=row[4],
                message=row[5],
                detail=json.loads(row[6]) if row[6] else {},
                actor=row[7],
                created_at=row[8],
            )
            for row in rows
        ]

    def delete_execution_log_entries_older_than(self, cutoff_timestamp_iso: str) -> int:
        """Purge log entries older than the cutoff to prevent unbounded growth."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            cursor = database_connection.execute(
                "DELETE FROM workflow_execution_log WHERE created_at < ?",
                (cutoff_timestamp_iso,),
            )
            database_connection.commit()
        return cursor.rowcount

    # ── Full configuration bundle methods ─────────────────────────────────────

    def upsert_full_config(self, config: AdminConsoleConfig) -> None:
        """
        Store or replace a full workflow configuration bundle.

        Serialises each sub-config section to its own JSON column so individual sections
        can be updated without touching unrelated data.  The created_at timestamp is
        preserved on conflict to maintain a reliable audit trail.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        servicenow_json = json.dumps(asdict(config.servicenow)) if config.servicenow else None
        jira_json = json.dumps(asdict(config.jira)) if config.jira else None
        github_json = json.dumps(asdict(config.github)) if config.github else None
        runner_json = json.dumps(asdict(config.runner))
        validation_json = json.dumps(asdict(config.validation))
        runtime_json = json.dumps(asdict(config.runtime))
        workflow_blueprint_json = json.dumps(asdict(config.workflow_blueprint))
        channels_json = json.dumps([asdict(channel) for channel in config.notification_channels])
        custom_templates_json = json.dumps(list(config.custom_templates))
        servicenow_close_json = json.dumps(asdict(config.servicenow_close)) if config.servicenow_close else None
        langfuse_json = json.dumps(asdict(config.langfuse)) if config.langfuse else None
        dod_json = json.dumps(asdict(config.dod)) if config.dod else None
        pipeline_error_json = json.dumps(asdict(config.pipeline_error)) if config.pipeline_error else None
        workflow_blueprints_json = (
            json.dumps([nb.to_dict() for nb in config.workflow_blueprints])
            if config.workflow_blueprints
            else None
        )
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO full_config (
                    config_id, config_name, is_active,
                    servicenow_json, jira_json, github_json, runner_json,
                    validation_json, runtime_json, workflow_blueprint_json, channels_json,
                    custom_templates_json, servicenow_close_json, langfuse_json,
                    dod_json, pipeline_error_json, workflow_blueprints_json,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(config_id) DO UPDATE SET
                    config_name = excluded.config_name,
                    is_active = excluded.is_active,
                    servicenow_json = excluded.servicenow_json,
                    jira_json = excluded.jira_json,
                    github_json = excluded.github_json,
                    runner_json = excluded.runner_json,
                    validation_json = excluded.validation_json,
                    runtime_json = excluded.runtime_json,
                    workflow_blueprint_json = excluded.workflow_blueprint_json,
                    channels_json = excluded.channels_json,
                    custom_templates_json = excluded.custom_templates_json,
                    servicenow_close_json = excluded.servicenow_close_json,
                    langfuse_json = excluded.langfuse_json,
                    dod_json = excluded.dod_json,
                    pipeline_error_json = excluded.pipeline_error_json,
                    workflow_blueprints_json = excluded.workflow_blueprints_json,
                    updated_at = excluded.updated_at
                """,
                (
                    config.config_id,
                    config.config_name,
                    int(config.is_active),
                    servicenow_json,
                    jira_json,
                    github_json,
                    runner_json,
                    validation_json,
                    runtime_json,
                    workflow_blueprint_json,
                    channels_json,
                    custom_templates_json,
                    servicenow_close_json,
                    langfuse_json,
                    dod_json,
                    pipeline_error_json,
                    workflow_blueprints_json,
                    now_iso,
                    now_iso,
                ),
            )
            database_connection.commit()

    def get_active_config(self) -> AdminConsoleConfig | None:
        """Load the currently active full workflow configuration, newest-updated first."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                """
                SELECT config_id, config_name, is_active,
                       servicenow_json, jira_json, github_json, runner_json,
                       validation_json, runtime_json, workflow_blueprint_json, channels_json,
                       custom_templates_json, servicenow_close_json, langfuse_json,
                       dod_json, pipeline_error_json, workflow_blueprints_json
                FROM full_config
                WHERE is_active = 1
                ORDER BY updated_at DESC
                LIMIT 1
                """
            ).fetchone()
        if selected_row is None:
            return None
        return self._deserialize_full_config_row(selected_row)

    def list_configs(self) -> list[AdminConsoleConfig]:
        """Return all full workflow configuration bundles, newest-updated first."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                """
                SELECT config_id, config_name, is_active,
                       servicenow_json, jira_json, github_json, runner_json,
                       validation_json, runtime_json, workflow_blueprint_json, channels_json,
                       custom_templates_json, servicenow_close_json, langfuse_json,
                       dod_json, pipeline_error_json, workflow_blueprints_json
                FROM full_config
                ORDER BY updated_at DESC
                """
            ).fetchall()
        return [self._deserialize_full_config_row(row) for row in selected_rows]

    def _deserialize_full_config_row(self, row: tuple) -> AdminConsoleConfig:
        """Convert a full_config database row into an AdminConsoleConfig domain object."""
        (
            config_id,
            config_name,
            is_active_int,
            servicenow_json,
            jira_json,
            github_json,
            runner_json,
            validation_json,
            runtime_json,
            workflow_blueprint_json,
            channels_json,
            custom_templates_json,
            servicenow_close_json,
            langfuse_json,
            dod_json,
            pipeline_error_json,
            workflow_blueprints_json,
        ) = row
        servicenow = (
            ServiceNowConnectionConfig.from_dict(json.loads(servicenow_json)) if servicenow_json else None
        )
        jira = JiraConnectionConfig.from_dict(json.loads(jira_json)) if jira_json else None
        github = GitHubConnectionConfig.from_dict(json.loads(github_json)) if github_json else None
        runner = RunnerConfig.from_dict(json.loads(runner_json))
        validation = ValidationKeywordConfig.from_dict(json.loads(validation_json))
        runtime = RuntimeExperienceConfig.from_dict(json.loads(runtime_json)) if runtime_json else RuntimeExperienceConfig()
        workflow_blueprint = (
            WorkflowBlueprintConfig.from_dict(json.loads(workflow_blueprint_json))
            if workflow_blueprint_json
            else WorkflowBlueprintConfig.default()
        )
        channels = [
            NotificationChannelConfig.from_dict(channel_payload)
            for channel_payload in json.loads(channels_json)
        ]
        custom_templates = list(json.loads(custom_templates_json)) if custom_templates_json else []
        servicenow_close = (
            ServiceNowCloseConfig.from_dict(json.loads(servicenow_close_json))
            if servicenow_close_json
            else ServiceNowCloseConfig()
        )
        langfuse = LangfuseConfig.from_dict(json.loads(langfuse_json)) if langfuse_json else None
        dod = DodConfig.from_dict(json.loads(dod_json)) if dod_json else DodConfig()
        pipeline_error = (
            PipelineErrorConfig.from_dict(json.loads(pipeline_error_json))
            if pipeline_error_json
            else PipelineErrorConfig()
        )
        from admin_console_models import NamedWorkflowBlueprint as _NamedWorkflowBlueprint
        workflow_blueprints = (
            [_NamedWorkflowBlueprint.from_dict(nb) for nb in json.loads(workflow_blueprints_json)]
            if workflow_blueprints_json
            else []
        )
        return AdminConsoleConfig(
            config_id=config_id,
            config_name=config_name,
            is_active=bool(is_active_int),
            servicenow=servicenow,
            jira=jira,
            github=github,
            runner=runner,
            validation=validation,
            runtime=runtime,
            workflow_blueprint=workflow_blueprint,
            notification_channels=channels,
            custom_templates=custom_templates,
            servicenow_close=servicenow_close,
            langfuse=langfuse,
            dod=dod,
            pipeline_error=pipeline_error,
            workflow_blueprints=workflow_blueprints,
        )

    # ── Field mapping configuration methods ───────────────────────────────────

    def get_field_mapping_config(self) -> FieldMappingConfig:
        """Load the field mapping configuration, falling back to the default when none is stored."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            # Check column exists (migration guard)
            columns = {
                row[1]
                for row in database_connection.execute("PRAGMA table_info(full_config)").fetchall()
            }
            if "field_mappings_json" not in columns:
                return FieldMappingConfig.default()
            row = database_connection.execute(
                """
                SELECT field_mappings_json
                FROM full_config
                WHERE is_active = 1
                ORDER BY updated_at DESC
                LIMIT 1
                """
            ).fetchone()
        if row is None or not row[0]:
            return FieldMappingConfig.default()
        try:
            return FieldMappingConfig.from_dict(json.loads(row[0]))
        except Exception:
            return FieldMappingConfig.default()

    def upsert_field_mapping_config(self, config: FieldMappingConfig) -> None:
        """Persist the field mapping configuration into the active full_config row.

        Creates a default full_config row if none exists so the column is never orphaned.
        """
        field_mappings_json = json.dumps(config.to_dict(), indent=2, sort_keys=True)
        now_iso = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            # Ensure the column exists (migration guard).
            columns = {
                row[1]
                for row in database_connection.execute("PRAGMA table_info(full_config)").fetchall()
            }
            if "field_mappings_json" not in columns:
                database_connection.execute("ALTER TABLE full_config ADD COLUMN field_mappings_json TEXT")
            # Update the active row if one exists, otherwise this is a no-op (caller must
            # have created a config row first via upsert_full_config).
            database_connection.execute(
                """
                UPDATE full_config
                SET field_mappings_json = ?, updated_at = ?
                WHERE is_active = 1
                """,
                (field_mappings_json, now_iso),
            )
            database_connection.commit()

    # ── Build workflow run CRUD ───────────────────────────────────────────────

    def upsert_build_run(self, state: BuildState) -> None:
        """Store or update a build workflow run, replacing the full state JSON blob."""
        now_iso = datetime.now(timezone.utc).isoformat()
        state_json = state.model_dump_json()
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO build_workflow_runs
                    (build_run_id, intake_ticket_id, jira_issue_id, workflow_status,
                     state_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(build_run_id) DO UPDATE SET
                    jira_issue_id = excluded.jira_issue_id,
                    workflow_status = excluded.workflow_status,
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (
                    state.build_run_id,
                    state.intake_ticket_id,
                    state.jira_issue_id,
                    str(state.workflow_status),
                    state_json,
                    state.created_timestamp,
                    now_iso,
                ),
            )
            database_connection.commit()

    def get_build_run(self, build_run_id: str) -> BuildState | None:
        """Load one build workflow run by ID. Returns None if not found."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            row = database_connection.execute(
                "SELECT state_json FROM build_workflow_runs WHERE build_run_id = ?",
                (build_run_id,),
            ).fetchone()
        if row is None:
            return None
        return BuildState.model_validate_json(row[0])

    def list_build_runs(self, status_filter: str | None = None) -> list[BuildState]:
        """Return build workflow runs, optionally filtered by workflow_status."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            if status_filter is not None:
                rows = database_connection.execute(
                    "SELECT state_json FROM build_workflow_runs WHERE workflow_status = ? ORDER BY created_at DESC",
                    (status_filter,),
                ).fetchall()
            else:
                rows = database_connection.execute(
                    "SELECT state_json FROM build_workflow_runs ORDER BY created_at DESC"
                ).fetchall()
        return [BuildState.model_validate_json(row[0]) for row in rows]

    # ── Production workflow run CRUD ──────────────────────────────────────────

    def upsert_production_run(self, state: ProductionState) -> None:
        """Store or update a production workflow run, replacing the full state JSON blob."""
        now_iso = datetime.now(timezone.utc).isoformat()
        state_json = state.model_dump_json()
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO production_workflow_runs
                    (production_run_id, build_run_id, jira_issue_id, workflow_status,
                     state_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(production_run_id) DO UPDATE SET
                    jira_issue_id = excluded.jira_issue_id,
                    workflow_status = excluded.workflow_status,
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (
                    state.production_run_id,
                    state.build_run_id,
                    state.jira_issue_id,
                    str(state.workflow_status),
                    state_json,
                    state.created_timestamp,
                    now_iso,
                ),
            )
            database_connection.commit()

    def get_production_run(self, production_run_id: str) -> ProductionState | None:
        """Load one production workflow run by ID. Returns None if not found."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            row = database_connection.execute(
                "SELECT state_json FROM production_workflow_runs WHERE production_run_id = ?",
                (production_run_id,),
            ).fetchone()
        if row is None:
            return None
        return ProductionState.model_validate_json(row[0])

    def list_production_runs(self, status_filter: str | None = None) -> list[ProductionState]:
        """Return production workflow runs, optionally filtered by workflow_status."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            if status_filter is not None:
                rows = database_connection.execute(
                    "SELECT state_json FROM production_workflow_runs WHERE workflow_status = ? ORDER BY created_at DESC",
                    (status_filter,),
                ).fetchall()
            else:
                rows = database_connection.execute(
                    "SELECT state_json FROM production_workflow_runs ORDER BY created_at DESC"
                ).fetchall()
        return [ProductionState.model_validate_json(row[0]) for row in rows]

    # ── Resume-pending CRUD (Phase 5) ─────────────────────────────────────────

    def set_build_resume_pending(
        self, build_run_id: str, resume_context: str, resume_response: str
    ) -> None:
        """Mark a build run as having a pending HITL resume so the runner can pick it up."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                "UPDATE build_workflow_runs SET resume_pending_context = ?, resume_pending_response = ? WHERE build_run_id = ?",
                (resume_context, resume_response, build_run_id),
            )
            database_connection.commit()

    def clear_build_resume_pending(self, build_run_id: str) -> None:
        """Clear the pending resume flag after the runner processes it."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                "UPDATE build_workflow_runs SET resume_pending_context = NULL, resume_pending_response = NULL WHERE build_run_id = ?",
                (build_run_id,),
            )
            database_connection.commit()

    def get_build_resume_pending(self, build_run_id: str) -> tuple[str, str] | None:
        """Return (resume_context, resume_response) if a resume is pending for this run, else None."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            row = database_connection.execute(
                "SELECT resume_pending_context, resume_pending_response FROM build_workflow_runs WHERE build_run_id = ?",
                (build_run_id,),
            ).fetchone()
        if row is None or row[0] is None:
            return None
        return (row[0], row[1] or "")

    def set_production_resume_pending(
        self, production_run_id: str, resume_context: str, resume_response: str
    ) -> None:
        """Mark a production run as having a pending HITL resume so the runner can pick it up."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                "UPDATE production_workflow_runs SET resume_pending_context = ?, resume_pending_response = ? WHERE production_run_id = ?",
                (resume_context, resume_response, production_run_id),
            )
            database_connection.commit()

    def clear_production_resume_pending(self, production_run_id: str) -> None:
        """Clear the pending resume flag after the runner processes it."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                "UPDATE production_workflow_runs SET resume_pending_context = NULL, resume_pending_response = NULL WHERE production_run_id = ?",
                (production_run_id,),
            )
            database_connection.commit()

    def get_production_resume_pending(self, production_run_id: str) -> tuple[str, str] | None:
        """Return (resume_context, resume_response) if a resume is pending for this run, else None."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            row = database_connection.execute(
                "SELECT resume_pending_context, resume_pending_response FROM production_workflow_runs WHERE production_run_id = ?",
                (production_run_id,),
            ).fetchone()
        if row is None or row[0] is None:
            return None
        return (row[0], row[1] or "")

    # ── Build workflow config CRUD ────────────────────────────────────────────

    def get_build_workflow_config(self) -> BuildWorkflowConfig:
        """Load the build workflow config, returning defaults when none is stored."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            row = database_connection.execute(
                "SELECT config_json FROM build_workflow_config WHERE config_id = 'default'"
            ).fetchone()
        if row is None:
            return BuildWorkflowConfig()
        return BuildWorkflowConfig.from_dict(json.loads(row[0]))

    def save_build_workflow_config(self, config: BuildWorkflowConfig) -> None:
        """Persist the build workflow config, creating or replacing the singleton row."""
        now_iso = datetime.now(timezone.utc).isoformat()
        config_json = json.dumps(config.to_dict(), indent=2, sort_keys=True)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO build_workflow_config (config_id, config_json, updated_at)
                VALUES ('default', ?, ?)
                ON CONFLICT(config_id) DO UPDATE SET
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (config_json, now_iso),
            )
            database_connection.commit()

    # ── Production workflow config CRUD ──────────────────────────────────────

    def get_production_workflow_config(self) -> ProductionWorkflowConfig:
        """Load the production workflow config, returning defaults when none is stored."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            row = database_connection.execute(
                "SELECT config_json FROM production_workflow_config WHERE config_id = 'default'"
            ).fetchone()
        if row is None:
            return ProductionWorkflowConfig()
        return ProductionWorkflowConfig.from_dict(json.loads(row[0]))

    def save_production_workflow_config(self, config: ProductionWorkflowConfig) -> None:
        """Persist the production workflow config, creating or replacing the singleton row."""
        now_iso = datetime.now(timezone.utc).isoformat()
        config_json = json.dumps(config.to_dict(), indent=2, sort_keys=True)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO production_workflow_config (config_id, config_json, updated_at)
                VALUES ('default', ?, ?)
                ON CONFLICT(config_id) DO UPDATE SET
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (config_json, now_iso),
            )
            database_connection.commit()

    # ── Workflow template gallery CRUD ───────────────────────────────────────

    def upsert_workflow_template(self, template: WorkflowTemplate) -> None:
        """Store or replace a workflow template, keyed by template_id.

        Built-in templates are re-seeded on every cold start, so an upsert (rather than
        insert-or-ignore) keeps their definitions in sync with the latest catalog.
        """
        config_json = json.dumps(template.config, sort_keys=True)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO workflow_templates (
                    template_id, name, category, description, icon,
                    config_json, is_builtin, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(template_id) DO UPDATE SET
                    name = excluded.name,
                    category = excluded.category,
                    description = excluded.description,
                    icon = excluded.icon,
                    config_json = excluded.config_json,
                    is_builtin = excluded.is_builtin
                """,
                (
                    template.template_id,
                    template.name,
                    template.category,
                    template.description,
                    template.icon,
                    config_json,
                    int(template.is_builtin),
                    template.created_at,
                ),
            )
            database_connection.commit()

    def list_workflow_templates(self) -> list[WorkflowTemplate]:
        """Return all workflow templates, built-in templates first then alphabetical by name."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                """
                SELECT template_id, name, category, description, icon,
                       config_json, is_builtin, created_at
                FROM workflow_templates
                ORDER BY is_builtin DESC, name ASC
                """
            ).fetchall()
        return [self._deserialize_template_row(row) for row in selected_rows]

    def get_workflow_template(self, template_id: str) -> WorkflowTemplate | None:
        """Return a single workflow template by ID, or None when no such template exists."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                """
                SELECT template_id, name, category, description, icon,
                       config_json, is_builtin, created_at
                FROM workflow_templates
                WHERE template_id = ?
                """,
                (template_id,),
            ).fetchone()
        if selected_row is None:
            return None
        return self._deserialize_template_row(selected_row)

    def _deserialize_template_row(self, row: tuple) -> WorkflowTemplate:
        """Convert a workflow_templates database row into a WorkflowTemplate domain object."""
        (template_id, name, category, description, icon, config_json, is_builtin_int, created_at) = row
        return WorkflowTemplate(
            template_id=template_id,
            name=name,
            category=category,
            description=description,
            icon=icon,
            config=json.loads(config_json),
            is_builtin=bool(is_builtin_int),
            created_at=created_at,
        )

    def seed_builtin_templates(self) -> None:
        """Seed (and refresh) the built-in template catalog. Idempotent across restarts."""
        for builtin_template in build_builtin_templates():
            self.upsert_workflow_template(builtin_template)

    # ── Agent registry ──────────────────────────────────────────────────────────

    def upsert_agent_record(self, record: AgentRecord) -> None:
        """Store or replace an agent record, keyed by agent_id.

        Built-in records are re-seeded on every cold start, so an upsert (rather than
        insert-or-ignore) keeps their definitions in sync with the latest catalog.
        """
        record_json = json.dumps(record.to_dict(), sort_keys=True)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO agent_records (
                    agent_id, name, kind, description, record_json, is_builtin, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_id) DO UPDATE SET
                    name = excluded.name,
                    kind = excluded.kind,
                    description = excluded.description,
                    record_json = excluded.record_json,
                    is_builtin = excluded.is_builtin
                """,
                (
                    record.agent_id,
                    record.name,
                    record.kind,
                    record.description,
                    record_json,
                    int(record.is_builtin),
                    record.created_at,
                ),
            )
            database_connection.commit()

    def list_agent_records(self) -> list[AgentRecord]:
        """Return all agent records, built-in records first, then by kind and name."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                """
                SELECT record_json FROM agent_records
                ORDER BY is_builtin DESC, kind ASC, name ASC
                """
            ).fetchall()
        return [self._deserialize_agent_record_row(row) for row in selected_rows]

    def list_agent_records_by_kind(self, kind: str) -> list[AgentRecord]:
        """Return the agent records of a single kind ('watcher' or 'worker'), name-ordered."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                """
                SELECT record_json FROM agent_records
                WHERE kind = ?
                ORDER BY is_builtin DESC, name ASC
                """,
                (kind,),
            ).fetchall()
        return [self._deserialize_agent_record_row(row) for row in selected_rows]

    def get_agent_record(self, agent_id: str) -> AgentRecord | None:
        """Return a single agent record by id, or None when no such record exists."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT record_json FROM agent_records WHERE agent_id = ?",
                (agent_id,),
            ).fetchone()
        if selected_row is None:
            return None
        return self._deserialize_agent_record_row(selected_row)

    def delete_agent_record(self, agent_id: str) -> bool:
        """Remove an agent record by id. Returns True when a row was actually deleted."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            deletion_cursor = database_connection.execute(
                "DELETE FROM agent_records WHERE agent_id = ?",
                (agent_id,),
            )
            database_connection.commit()
        return deletion_cursor.rowcount > 0

    def _deserialize_agent_record_row(self, row: tuple) -> AgentRecord:
        """Rehydrate an AgentRecord from its stored record_json blob (the source of truth)."""
        (record_json,) = row
        return AgentRecord.from_dict(json.loads(record_json))

    def seed_builtin_agents(self) -> None:
        """Seed (and refresh) the built-in agent registry. Idempotent across restarts."""
        for builtin_agent in build_builtin_agents():
            self.upsert_agent_record(builtin_agent)

    # ── Per-agent config overrides ────────────────────────────────────────────────
    # These survive cold-start re-seeding (seed_builtin_agents never touches this table),
    # so an operator/assistant edit to a built-in agent is not wiped on the next restart.

    def get_agent_config_override(self, agent_id: str) -> dict[str, Any]:
        """Return the sparse override map for an agent (field key → value), or {} when none."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT values_json FROM agent_config_overrides WHERE agent_id = ?",
                (agent_id,),
            ).fetchone()
        if selected_row is None:
            return {}
        return dict(json.loads(selected_row[0]))

    def upsert_agent_config_override(self, agent_id: str, values: dict[str, Any]) -> dict[str, Any]:
        """Merge the given field values into the agent's sparse override and return the merged map.

        Only the supplied keys are written; existing overridden keys are preserved. Passing an
        empty mapping is a no-op that returns the current override unchanged.
        """
        merged = self.get_agent_config_override(agent_id)
        merged.update(values)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO agent_config_overrides (agent_id, values_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(agent_id) DO UPDATE SET
                    values_json = excluded.values_json,
                    updated_at = excluded.updated_at
                """,
                (agent_id, json.dumps(merged, sort_keys=True), datetime.now(timezone.utc).isoformat()),
            )
            database_connection.commit()
        return merged

    def delete_agent_config_override_keys(self, agent_id: str, field_keys: list[str] | None) -> dict[str, Any]:
        """Remove specific override keys (or all, when field_keys is None/empty) and return what remains.

        Used by the reset-to-default flow: deleting a key makes the field fall back to the global /
        shipped default on the next resolve.
        """
        if not field_keys:
            with closing(sqlite3.connect(self.database_path)) as database_connection:
                database_connection.execute(
                    "DELETE FROM agent_config_overrides WHERE agent_id = ?",
                    (agent_id,),
                )
                database_connection.commit()
            return {}
        remaining = self.get_agent_config_override(agent_id)
        for field_key in field_keys:
            remaining.pop(field_key, None)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            if remaining:
                database_connection.execute(
                    """
                    INSERT INTO agent_config_overrides (agent_id, values_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(agent_id) DO UPDATE SET
                        values_json = excluded.values_json,
                        updated_at = excluded.updated_at
                    """,
                    (agent_id, json.dumps(remaining, sort_keys=True), datetime.now(timezone.utc).isoformat()),
                )
            else:
                database_connection.execute(
                    "DELETE FROM agent_config_overrides WHERE agent_id = ?",
                    (agent_id,),
                )
            database_connection.commit()
        return remaining

    # ── Per-run repository targets ────────────────────────────────────────────────
    # Which repository each member-triggered run points at. The raw access token is never stored —
    # only the salted owner_key derived from it.

    def upsert_build_run_repo_target(self, target: RepoRunTarget) -> None:
        """Store or replace the repository target for a run, keyed by build_run_id."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO build_run_repo_targets (build_run_id, owner_key, target_json, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(build_run_id) DO UPDATE SET
                    owner_key = excluded.owner_key,
                    target_json = excluded.target_json
                """,
                (
                    target.build_run_id,
                    target.owner_key,
                    json.dumps(target.to_dict(), sort_keys=True),
                    target.created_at or datetime.now(timezone.utc).isoformat(),
                ),
            )
            database_connection.commit()

    def get_build_run_repo_target(self, build_run_id: str) -> RepoRunTarget | None:
        """Return a run's repository target, or None when the run has no per-run target."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT target_json FROM build_run_repo_targets WHERE build_run_id = ?",
                (build_run_id,),
            ).fetchone()
        if selected_row is None:
            return None
        return RepoRunTarget.from_dict(json.loads(selected_row[0]))

    def list_build_run_targets_by_owner_key(self, owner_key: str) -> list[RepoRunTarget]:
        """Return all repository targets owned by one member (same supplied token) — 'my runs'."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                """
                SELECT target_json FROM build_run_repo_targets
                WHERE owner_key = ?
                ORDER BY created_at DESC
                """,
                (owner_key,),
            ).fetchall()
        return [RepoRunTarget.from_dict(json.loads(row[0])) for row in selected_rows]

    # ── Single-use result callback grants ─────────────────────────────────────────

    def mint_callback_grant(self, build_run_id: str, callback_token: str, expires_at: str) -> None:
        """Create (or replace) the single-use grant authorizing a job to post results for a run."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO build_run_callbacks (build_run_id, callback_token, expires_at, is_used)
                VALUES (?, ?, ?, 0)
                ON CONFLICT(build_run_id) DO UPDATE SET
                    callback_token = excluded.callback_token,
                    expires_at = excluded.expires_at,
                    is_used = 0,
                    is_started = 0
                """,
                (build_run_id, callback_token, expires_at),
            )
            database_connection.commit()

    def mark_callback_started(self, build_run_id: str) -> None:
        """Mark a run's job as started, so it counts against the in-flight concurrency cap."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                "UPDATE build_run_callbacks SET is_started = 1 WHERE build_run_id = ?",
                (build_run_id,),
            )
            database_connection.commit()

    def count_in_flight_repo_runs(self) -> int:
        """How many member-test runs are started but not yet finished (and not expired).

        DB-backed so the concurrency cap is correct across the separate API and runner processes.
        Excludes queued-not-started runs (is_started=0) and finished/expired ones (is_used=1).
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            (count,) = database_connection.execute(
                "SELECT COUNT(*) FROM build_run_callbacks WHERE is_started = 1 AND is_used = 0 AND expires_at > ?",
                (now_iso,),
            ).fetchone()
        return int(count)

    def consume_callback_grant(self, build_run_id: str, callback_token: str) -> bool:
        """Validate-and-consume a callback grant. Returns True only on the first valid, unexpired use.

        Returns False if the run is unknown, the token mismatches, the grant is already used, or it
        has expired — so a hostile repo can neither reuse a grant nor post for another run.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT callback_token, expires_at, is_used FROM build_run_callbacks WHERE build_run_id = ?",
                (build_run_id,),
            ).fetchone()
            if selected_row is None:
                return False
            stored_token, expires_at, is_used = selected_row
            if is_used or stored_token != callback_token or expires_at <= now_iso:
                return False
            database_connection.execute(
                "UPDATE build_run_callbacks SET is_used = 1 WHERE build_run_id = ?",
                (build_run_id,),
            )
            database_connection.commit()
        return True

    def get_callback_state(self, build_run_id: str) -> tuple[bool, bool] | None:
        """Return (is_started, is_used) for a run's callback grant, or None when there is no grant.

        Lets the API derive a run's live status (queued vs running) without exposing the token.
        """
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT is_started, is_used FROM build_run_callbacks WHERE build_run_id = ?",
                (build_run_id,),
            ).fetchone()
        if selected_row is None:
            return None
        return (bool(selected_row[0]), bool(selected_row[1]))

    def upsert_build_run_test_result(self, build_run_id: str, result: TestRunResult) -> None:
        """Record (or replace) the definitive test outcome a job posted for a run."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO build_run_test_results (build_run_id, result_json)
                VALUES (?, ?)
                ON CONFLICT(build_run_id) DO UPDATE SET result_json = excluded.result_json
                """,
                (build_run_id, json.dumps(result.to_dict(), sort_keys=True)),
            )
            database_connection.commit()

    def get_build_run_test_result(self, build_run_id: str) -> TestRunResult | None:
        """Return a run's recorded test result, or None when none has been posted."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT result_json FROM build_run_test_results WHERE build_run_id = ?",
                (build_run_id,),
            ).fetchone()
        if selected_row is None:
            return None
        return TestRunResult.from_dict(json.loads(selected_row[0]))

    def sweep_expired_repo_test_runs(self) -> list[str]:
        """Resolve hung member-test runs to 'aborted' so no run hangs forever (SC-006).

        Finds runs whose single-use callback grant has expired UNUSED (the job never reported) and
        that have a repo target but no recorded result, records an aborted outcome, and marks the
        grant used. Token-free — safe to run in the (separate) runner process. Returns the run ids
        it aborted.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        aborted: list[str] = []
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            candidate_rows = database_connection.execute(
                """
                SELECT c.build_run_id, t.target_json
                FROM build_run_callbacks AS c
                JOIN build_run_repo_targets AS t ON t.build_run_id = c.build_run_id
                LEFT JOIN build_run_test_results AS r ON r.build_run_id = c.build_run_id
                WHERE c.is_used = 0 AND c.expires_at <= ? AND r.build_run_id IS NULL
                """,
                (now_iso,),
            ).fetchall()
            for build_run_id, target_json in candidate_rows:
                target = RepoRunTarget.from_dict(json.loads(target_json))
                result = TestRunResult(
                    outcome="aborted",
                    summary="No result was reported before the run's time bound elapsed.",
                    repo_ref=target.repo_ref,
                )
                database_connection.execute(
                    """
                    INSERT INTO build_run_test_results (build_run_id, result_json)
                    VALUES (?, ?)
                    ON CONFLICT(build_run_id) DO UPDATE SET result_json = excluded.result_json
                    """,
                    (build_run_id, json.dumps(result.to_dict(), sort_keys=True)),
                )
                database_connection.execute(
                    "UPDATE build_run_callbacks SET is_used = 1 WHERE build_run_id = ?",
                    (build_run_id,),
                )
                aborted.append(build_run_id)
            database_connection.commit()
        return aborted

    # ── Workflow library ─────────────────────────────────────────────────────────

    def upsert_workflow(self, workflow: Workflow) -> None:
        """Store or replace a workflow, keyed by playbook_id.

        Built-in workflows are re-seeded on every cold start, so an upsert keeps Workflow #1 in
        sync with the latest derived graph.
        """
        record_json = json.dumps(workflow.to_dict(), sort_keys=True)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO workflows (playbook_id, name, source, record_json, is_builtin, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(playbook_id) DO UPDATE SET
                    name = excluded.name,
                    source = excluded.source,
                    record_json = excluded.record_json,
                    is_builtin = excluded.is_builtin
                """,
                (
                    workflow.playbook_id,
                    workflow.name,
                    workflow.source,
                    record_json,
                    int(workflow.is_builtin),
                    workflow.created_at,
                ),
            )
            database_connection.commit()

    def list_workflows(self) -> list[Workflow]:
        """Return all workflows, built-in workflows first, then alphabetical by name."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                "SELECT record_json FROM workflows ORDER BY is_builtin DESC, name ASC"
            ).fetchall()
        return [self._deserialize_workflow_row(row) for row in selected_rows]

    def get_workflow(self, playbook_id: str) -> Workflow | None:
        """Return a single workflow by id, or None when no such workflow exists."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT record_json FROM workflows WHERE playbook_id = ?",
                (playbook_id,),
            ).fetchone()
        if selected_row is None:
            return None
        return self._deserialize_workflow_row(selected_row)

    def delete_workflow(self, playbook_id: str) -> bool:
        """Remove a workflow by id. Returns True when a row was actually deleted."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            deletion_cursor = database_connection.execute(
                "DELETE FROM workflows WHERE playbook_id = ?",
                (playbook_id,),
            )
            database_connection.commit()
        return deletion_cursor.rowcount > 0

    def _deserialize_workflow_row(self, row: tuple) -> Workflow:
        """Rehydrate a Workflow from its stored record_json blob (the source of truth)."""
        (record_json,) = row
        return Workflow.from_dict(json.loads(record_json))

    def seed_builtin_workflows(self) -> None:
        """Seed (and refresh) the built-in workflow library. Idempotent across restarts."""
        for builtin_playbook in build_builtin_workflows():
            self.upsert_workflow(builtin_playbook)

    def apply_workflow_template(self, template_id: str) -> AdminConsoleConfig:
        """Apply a template to the active configuration and return the merged result.

        Full-fidelity apply: the template's structural sections (blueprint, validation,
        runner, runtime, build pipeline, production monitoring) are written across the
        full_config, build_workflow_config, and production_workflow_config tables. The
        operator's connection credentials (ServiceNow, Jira, GitHub token) are always
        PRESERVED — templates never carry secrets, so applying one combines the chosen
        structure with the credentials the operator already entered.

        Raises KeyError when no template matches template_id.
        """
        template = self.get_workflow_template(template_id)
        if template is None:
            raise KeyError(f"No workflow template found with id '{template_id}'.")
        config_bundle = template.config

        # ── Overlay full-config structural sections onto the active config ──────
        # Start from the active config so credentials, identity, and notification
        # channels carry through untouched; fall back to a fresh default if none exists.
        active_config = self.get_active_config()
        if active_config is None:
            active_config = AdminConsoleConfig(config_id="default", config_name="default")

        merged_config = replace(
            active_config,
            workflow_blueprint=(
                WorkflowBlueprintConfig.from_dict(config_bundle["workflow_blueprint"])
                if "workflow_blueprint" in config_bundle
                else active_config.workflow_blueprint
            ),
            validation=(
                ValidationKeywordConfig.from_dict(config_bundle["validation"])
                if "validation" in config_bundle
                else active_config.validation
            ),
            runner=(
                RunnerConfig.from_dict(config_bundle["runner"])
                if "runner" in config_bundle
                else active_config.runner
            ),
            runtime=(
                RuntimeExperienceConfig.from_dict(config_bundle["runtime"])
                if "runtime" in config_bundle
                else active_config.runtime
            ),
        )
        self.upsert_full_config(merged_config)

        # ── Write the build pipeline config, preserving the GitHub secret/repo ──
        if "build_workflow_config" in config_bundle:
            existing_build_config = self.get_build_workflow_config()
            template_build_config = BuildWorkflowConfig.from_dict(
                config_bundle["build_workflow_config"]
            )
            self.save_build_workflow_config(
                replace(
                    template_build_config,
                    github_api_token=existing_build_config.github_api_token
                    or template_build_config.github_api_token,
                    github_repo_url=existing_build_config.github_repo_url
                    or template_build_config.github_repo_url,
                )
            )

        # ── Write the production monitoring config, preserving the App ID ───────
        if "production_workflow_config" in config_bundle:
            existing_production_config = self.get_production_workflow_config()
            template_production_config = ProductionWorkflowConfig.from_dict(
                config_bundle["production_workflow_config"]
            )
            self.save_production_workflow_config(
                replace(
                    template_production_config,
                    azure_app_insights_app_id=existing_production_config.azure_app_insights_app_id
                    or template_production_config.azure_app_insights_app_id,
                )
            )

        return merged_config

    # ── Conversational configurator chat sessions ────────────────────────────

    def get_chat_session(self, session_id: str) -> list[dict[str, Any]]:
        """Load a chat session's message history, returning an empty list when none exists."""
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                "SELECT messages_json FROM chat_sessions WHERE session_id = ?",
                (session_id,),
            ).fetchone()
        if selected_row is None:
            return []
        return json.loads(selected_row[0])

    def save_chat_session(self, session_id: str, messages: list[dict[str, Any]]) -> None:
        """Persist a chat session's full message history, creating or replacing the row.

        Messages may contain tool_use / tool_result blocks (content can be a string or a
        list of blocks); they round-trip through JSON unchanged so multi-turn context is
        preserved across requests.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        messages_json = json.dumps(messages)
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                """
                INSERT INTO chat_sessions (session_id, messages_json, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    messages_json = excluded.messages_json,
                    updated_at = excluded.updated_at
                """,
                (session_id, messages_json, now_iso, now_iso),
            )
            database_connection.commit()
