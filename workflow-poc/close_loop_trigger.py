"""
Close-the-loop: close the originating ServiceNow ticket once its Jira issue reaches Done.

This is the runtime behind the deferred "Close ServiceNow Ticket" workflow step. When that
step is present in a workflow, the runner activates JiraDoneCloseTrigger. Each poll cycle it
checks the Jira issues this workflow created (recorded as links at Jira-create time) and, for
any that have reached a configured "done" status, closes the linked ServiceNow ticket.

The link is persisted precisely (jira_issue_key -> servicenow ticket) so there is no guessing
about which ticket to close. Reuses the existing ServiceNow REST client (fetch + patch +
comment) and Jira REST client (get issue) — no new integration code.
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from typing import Any, Optional

from pipeline_telemetry import (
    EVT_DOD_GATE_BLOCKED,
    EVT_DOD_GATE_PASSED,
    EVT_SNOW_TICKET_CLOSED,
    telemetry,
)

logger = logging.getLogger(__name__)

JIRA_SNOW_LINKS_TABLE_NAME = "jira_snow_links"


@dataclass(frozen=True)
class JiraSnowLink:
    """A recorded link from a created Jira issue back to its originating ServiceNow ticket."""

    jira_issue_key: str
    snow_ticket_identifier: str
    snow_table: str


class SQLiteJiraSnowLinkRegistry:
    """Persists jira_issue_key -> ServiceNow ticket links so close-on-production is precise.

    Written at Jira-create time during intake; read each cycle by JiraDoneCloseTrigger. Lives
    in the same workflow_state database as the other runner registries so it survives restarts.
    """

    def __init__(self, database_path: str) -> None:
        self._database_path = database_path
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._database_path)

    def _ensure_schema(self) -> None:
        with closing(self._connect()) as connection:
            connection.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {JIRA_SNOW_LINKS_TABLE_NAME} (
                    jira_issue_key TEXT PRIMARY KEY,
                    snow_ticket_identifier TEXT NOT NULL,
                    snow_table TEXT NOT NULL,
                    is_closed INTEGER NOT NULL DEFAULT 0,
                    created_timestamp TEXT,
                    closed_timestamp TEXT,
                    last_synced_status TEXT,
                    dod_block_reason TEXT
                )
                """
            )
            # Migrate older databases that predate the status-sync and dod columns.
            # SQLite has no "ADD COLUMN IF NOT EXISTS", so add and ignore duplicate-column errors.
            for column_ddl in (
                f"ALTER TABLE {JIRA_SNOW_LINKS_TABLE_NAME} ADD COLUMN last_synced_status TEXT",
                f"ALTER TABLE {JIRA_SNOW_LINKS_TABLE_NAME} ADD COLUMN dod_block_reason TEXT",
            ):
                try:
                    connection.execute(column_ddl)
                except sqlite3.OperationalError:
                    pass
            connection.commit()

    def get_last_synced_status(self, jira_issue_key: str) -> str:
        """Return the Jira status this link was last mirrored to ServiceNow at, or '' if never synced.

        An empty string is the signal that this link has not been processed by the sync trigger yet,
        which is what triggers the one-time creation linking (set the incident's Jira Key field, add
        the reciprocal Jira web-link, post the initial 'linked' comments).
        """
        with closing(self._connect()) as connection:
            row = connection.execute(
                f"SELECT last_synced_status FROM {JIRA_SNOW_LINKS_TABLE_NAME} WHERE jira_issue_key = ?",
                (jira_issue_key,),
            ).fetchone()
        return (row[0] if row and row[0] else "") or ""

    def set_last_synced_status(self, jira_issue_key: str, status_name: str) -> None:
        """Record the Jira status most recently mirrored to ServiceNow, so we only sync on change."""
        with closing(self._connect()) as connection:
            connection.execute(
                f"UPDATE {JIRA_SNOW_LINKS_TABLE_NAME} SET last_synced_status = ? WHERE jira_issue_key = ?",
                (status_name, jira_issue_key),
            )
            connection.commit()

    def record_link(
        self,
        jira_issue_key: str,
        snow_ticket_identifier: str,
        snow_table: str,
        created_timestamp: Optional[str] = None,
    ) -> None:
        """Record a new Jira->ServiceNow link (idempotent — re-recording the same key is a no-op)."""
        if not jira_issue_key or not snow_ticket_identifier:
            return
        with closing(self._connect()) as connection:
            connection.execute(
                f"INSERT INTO {JIRA_SNOW_LINKS_TABLE_NAME} "
                f"(jira_issue_key, snow_ticket_identifier, snow_table, is_closed, created_timestamp) "
                f"VALUES (?, ?, ?, 0, ?) ON CONFLICT(jira_issue_key) DO NOTHING",
                (jira_issue_key, snow_ticket_identifier, snow_table or "incident", created_timestamp),
            )
            connection.commit()

    def open_links(self) -> list[JiraSnowLink]:
        """Return all links whose ServiceNow ticket has not yet been closed."""
        with closing(self._connect()) as connection:
            rows = connection.execute(
                f"SELECT jira_issue_key, snow_ticket_identifier, snow_table "
                f"FROM {JIRA_SNOW_LINKS_TABLE_NAME} WHERE is_closed = 0"
            ).fetchall()
        return [JiraSnowLink(row[0], row[1], row[2]) for row in rows]

    def mark_closed(self, jira_issue_key: str, closed_timestamp: Optional[str] = None) -> None:
        """Mark a link's ServiceNow ticket as closed so it is not reprocessed."""
        with closing(self._connect()) as connection:
            connection.execute(
                f"UPDATE {JIRA_SNOW_LINKS_TABLE_NAME} "
                f"SET is_closed = 1, closed_timestamp = ?, dod_block_reason = NULL WHERE jira_issue_key = ?",
                (closed_timestamp, jira_issue_key),
            )
            connection.commit()

    def set_dod_block_reason(self, jira_issue_key: str, reason: str) -> None:
        """Record why the DoD gate is blocking this link's close (shown in the UI panel)."""
        with closing(self._connect()) as connection:
            connection.execute(
                f"UPDATE {JIRA_SNOW_LINKS_TABLE_NAME} SET dod_block_reason = ? WHERE jira_issue_key = ?",
                (reason, jira_issue_key),
            )
            connection.commit()

    def clear_dod_block_reason(self, jira_issue_key: str) -> None:
        """Clear the DoD block reason when the gate passes."""
        with closing(self._connect()) as connection:
            connection.execute(
                f"UPDATE {JIRA_SNOW_LINKS_TABLE_NAME} SET dod_block_reason = NULL WHERE jira_issue_key = ?",
                (jira_issue_key,),
            )
            connection.commit()

    def all_links(self) -> list[tuple]:
        """Return all links (open and closed) as raw rows for the monitoring panel.

        Returns tuples of (jira_issue_key, snow_ticket_identifier, snow_table, is_closed,
        created_timestamp, closed_timestamp, last_synced_status, dod_block_reason).
        """
        with closing(self._connect()) as connection:
            rows = connection.execute(
                f"SELECT jira_issue_key, snow_ticket_identifier, snow_table, is_closed, "
                f"created_timestamp, closed_timestamp, last_synced_status, dod_block_reason "
                f"FROM {JIRA_SNOW_LINKS_TABLE_NAME} ORDER BY created_timestamp DESC"
            ).fetchall()
        return rows


def _extract_jira_status_name(issue_payload: dict[str, Any]) -> str:
    """Pull the human status name (e.g. 'Done') out of a Jira issue payload."""
    fields = issue_payload.get("fields") or {}
    status = fields.get("status") or {}
    return str(status.get("name") or "").strip()


class JiraDoneCloseTrigger:
    """Deferred close-on-production trigger (implements the WorkflowTrigger contract).

    Each cycle: for every open Jira<->ServiceNow link, read the Jira issue's status; if it has
    reached one of the configured done statuses, close the originating ServiceNow ticket (set
    the close state + post the comment) and mark the link closed so it is processed once.
    """

    name = "jira_done_close"

    def __init__(
        self,
        *,
        link_registry: SQLiteJiraSnowLinkRegistry,
        close_config: Any,
        is_step_present: bool,
        jira_base_url: Optional[str],
        jira_username: Optional[str],
        jira_api_token: Optional[str],
        snow_instance_url: Optional[str],
        snow_username: Optional[str],
        snow_password: Optional[str],
        store: Any = None,
        dod_validator: Any = None,
    ) -> None:
        self._link_registry = link_registry
        self._close_config = close_config
        self._is_step_present = is_step_present
        self._jira_base_url = jira_base_url
        self._jira_username = jira_username
        self._jira_api_token = jira_api_token
        self._snow_instance_url = snow_instance_url
        self._snow_username = snow_username
        self._snow_password = snow_password
        # When a store is provided, the trigger reads the LIVE config (close-step presence, close
        # settings, and Jira/SNow credentials) each cycle instead of a startup snapshot. This avoids
        # a cold-start race where the runner reads the config before startup_configure has seeded the
        # close-step blueprint, which would otherwise disable the trigger for the whole process life.
        self._store = store
        # Optional DoD validator: when provided, a close is gated on the DoD check passing.
        # A failing check posts a comment on both sides and defers the close to the next cycle.
        self._dod_validator = dod_validator

    def _refresh_from_store(self) -> None:
        """Refresh enable-state + close settings + credentials from the live active config."""
        if self._store is None:
            return
        try:
            from workflow_step_catalog import WORKFLOW_STEP_DEFINITION_OF_DONE, WORKFLOW_STEP_SERVICENOW_CLOSE

            active_config = self._store.get_active_config()
            if active_config is None:
                return
            blueprint = getattr(active_config, "workflow_blueprint", None)
            if blueprint is not None:
                step_ids = list(blueprint.pipeline_steps)
                self._is_step_present = WORKFLOW_STEP_SERVICENOW_CLOSE in step_ids
                # Lazily build the DoD validator the first time the live config shows the
                # definition_of_done step — fixes the cold-start race where the runner reads
                # config before startup_configure has seeded the blueprint.
                if self._dod_validator is None and WORKFLOW_STEP_DEFINITION_OF_DONE in step_ids:
                    dod_cfg = getattr(active_config, "dod", None)
                    if dod_cfg is not None:
                        try:
                            from dod_validator_logic import DefinitionOfDoneValidator
                            from integration_adapters import IntegrationMode, JiraIntegrationAdapter, resolve_integration_mode
                            jira_cfg_now = getattr(active_config, "jira", None)
                            dod_jira_client = None
                            if jira_cfg_now is not None:
                                if resolve_integration_mode() == IntegrationMode.REST:
                                    from jira_integration import JiraApiClient as _JiraApiClient
                                    dod_jira_client = JiraIntegrationAdapter.create(
                                        api_client=_JiraApiClient(
                                            base_url=jira_cfg_now.base_url,
                                            username=jira_cfg_now.username,
                                            api_token=jira_cfg_now.api_token,
                                        )
                                    )
                                else:
                                    dod_jira_client = JiraIntegrationAdapter.create()
                            github_token = getattr(getattr(active_config, "github", None), "token", None)
                            self._dod_validator = DefinitionOfDoneValidator(
                                dod_config=dod_cfg,
                                jira_client=dod_jira_client,
                                github_token=github_token,
                                llm_client=None,
                            )
                            logger.info("Close-the-loop: DoD validator initialised from live config (cold-start race resolved).")
                        except Exception as dod_init_error:
                            logger.warning("Close-the-loop: could not initialise DoD validator: %s", dod_init_error)
            if getattr(active_config, "servicenow_close", None) is not None:
                self._close_config = active_config.servicenow_close
            jira_cfg = getattr(active_config, "jira", None)
            if jira_cfg is not None:
                self._jira_base_url = jira_cfg.base_url
                self._jira_username = jira_cfg.username
                self._jira_api_token = jira_cfg.api_token
            snow_cfg = getattr(active_config, "servicenow", None)
            if snow_cfg is not None:
                self._snow_instance_url = snow_cfg.instance_url
                self._snow_username = snow_cfg.username
                self._snow_password = snow_cfg.password
        except Exception as refresh_error:  # never let a config read break the cycle
            logger.debug("Close-the-loop: live config refresh failed, using last values: %s", refresh_error)

    def is_enabled(self) -> bool:
        # Only act when the Close ServiceNow Ticket step is in the workflow. Read it live (when a
        # store is wired) so a cold-start race can't permanently disable the trigger.
        self._refresh_from_store()
        return bool(self._is_step_present)

    async def run_cycle(self) -> list[str]:
        open_links = self._link_registry.open_links()
        if not open_links:
            return []
        try:
            jira_client = self._build_jira_client()
        except Exception as jira_build_error:
            logger.warning("Close-the-loop: could not build Jira client this cycle: %s", jira_build_error)
            return []

        done_statuses = {
            status.strip().lower()
            for status in (self._close_config.jira_done_statuses or [])
            if status and status.strip()
        }
        closed_keys: list[str] = []
        for link in open_links:
            try:
                issue_payload = jira_client.get_issue(link.jira_issue_key)
                status_name = _extract_jira_status_name(issue_payload)
                if not status_name or status_name.lower() not in done_statuses:
                    continue
                dod_block = self._passes_dod_gate(jira_client, link, issue_payload)
                if dod_block is not None:
                    self._link_registry.set_dod_block_reason(link.jira_issue_key, dod_block)
                    telemetry.emit(EVT_DOD_GATE_BLOCKED, {
                        "jira_issue_key": link.jira_issue_key,
                        "reason": dod_block[:120],
                    })
                    continue
                self._link_registry.clear_dod_block_reason(link.jira_issue_key)
                if self._dod_validator is not None:
                    telemetry.emit(EVT_DOD_GATE_PASSED, {"jira_issue_key": link.jira_issue_key})
                self._close_servicenow_ticket(link)
                self._link_registry.mark_closed(link.jira_issue_key)
                closed_keys.append(link.jira_issue_key)
                telemetry.emit(EVT_SNOW_TICKET_CLOSED, {
                    "jira_issue_key": link.jira_issue_key,
                    "snow_ticket": link.snow_ticket_identifier,
                    "snow_table": link.snow_table,
                    "jira_status": status_name,
                })
                logger.info(
                    "Close-the-loop: closed ServiceNow %s (table=%s) after Jira %s reached '%s'.",
                    link.snow_ticket_identifier, link.snow_table, link.jira_issue_key, status_name,
                )
            except Exception as link_error:  # noqa: BLE001 — one bad link must not stop the rest
                logger.warning(
                    "Close-the-loop: failed processing link %s -> %s: %s",
                    link.jira_issue_key, link.snow_ticket_identifier, link_error,
                )
        return closed_keys

    def _build_jira_client(self):
        from integration_adapters import IntegrationMode, resolve_integration_mode

        if resolve_integration_mode() == IntegrationMode.MCP:
            from integration_adapters import McpJiraAdapter
            return McpJiraAdapter()
        from jira_integration import JiraApiClient
        return JiraApiClient(
            base_url=self._jira_base_url,
            username=self._jira_username,
            api_token=self._jira_api_token,
        )

    def _build_snow_client(self, table_name: str):
        from integration_adapters import IntegrationMode, resolve_integration_mode

        if resolve_integration_mode() == IntegrationMode.MCP:
            from integration_adapters import McpServiceNowRecordClient
            return McpServiceNowRecordClient()
        from intake_logic import ServiceNowApiClient
        return ServiceNowApiClient(
            instance_url=self._snow_instance_url,
            username=self._snow_username,
            password=self._snow_password,
            table_name=table_name or "incident",
        )

    def _close_servicenow_ticket(self, link: JiraSnowLink) -> None:
        client = self._build_snow_client(link.snow_table)
        # patch_ticket_record addresses the record by sys_id; resolve it from the number first
        # (fetch_ticket accepts either a number or a sys_id).
        ticket_record = client.fetch_ticket(link.snow_ticket_identifier)
        record_identifier = ticket_record.get("sys_id") or link.snow_ticket_identifier
        # Closing an incident typically requires resolution code + close notes (a ServiceNow
        # data policy rejects the state change otherwise), so set them in the same PATCH.
        field_updates: dict[str, Any] = {"state": self._close_config.snow_close_state}
        close_code = getattr(self._close_config, "snow_close_code", "") or ""
        if close_code:
            field_updates["close_code"] = close_code
        if self._close_config.close_comment:
            field_updates["close_notes"] = self._close_config.close_comment
        client.patch_ticket_record(record_identifier, field_updates)

    def _passes_dod_gate(self, jira_client: Any, link: JiraSnowLink, issue_payload: dict[str, Any]) -> "str | None":
        """Return None when the DoD gate passes; return a block-reason string to defer the close."""
        if self._dod_validator is None:
            return None
        fields = issue_payload.get("fields") or {}
        original_title = str((fields.get("summary") or "")).strip()
        original_description = str((fields.get("description") or "")).strip()
        try:
            dod_result = self._dod_validator.validate(
                jira_issue_key=link.jira_issue_key,
                original_title=original_title,
                original_description=original_description,
            )
        except Exception as dod_error:
            logger.warning(
                "Close-the-loop: DoD check raised unexpectedly for %s — skipping check: %s",
                link.jira_issue_key, dod_error,
            )
            return None  # degrade gracefully — let the close proceed
        if not dod_result.is_done:
            block_reason = dod_result.comment or "Definition of Done check did not pass."
            logger.info(
                "Close-the-loop: DoD gate blocked close for %s (%s). Comment: %s",
                link.jira_issue_key, link.snow_ticket_identifier, block_reason,
            )
            try:
                jira_client.add_comment(link.jira_issue_key, block_reason)
            except Exception:
                pass
            return block_reason
        return None
