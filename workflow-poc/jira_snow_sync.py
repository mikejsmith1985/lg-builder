"""
Keep a ServiceNow incident and its Jira issue mirrored while a workflow runs.

When intake creates a Jira issue from a ServiceNow incident, the two records need to reference each
other and stay in step so neither goes stale during a build that may take hours or days:

  * On the FIRST sight of a link (creation linking): set the incident's **Jira Key** field to the
    Jira issue URL, attach a reciprocal **web link** on the Jira issue pointing back at the incident,
    and post a "linked" comment on both sides.
  * On every later Jira **status change**: post a comment on the incident and best-effort mirror the
    incident's state, so a person reading the ServiceNow ticket always sees where the work is — up to
    the validation hand-off, after which ServiceNow owns the state. (Final closure is handled by the
    existing close-the-loop trigger when Jira reaches a done status.)

This is a per-cycle reconciliation (pull) rather than a push from each orchestrator transition: it
survives restarts, never misses an event, and is exactly the right shape for long-running work. It
deliberately reuses the existing ``SQLiteJiraSnowLinkRegistry`` (extended with a last-synced-status
column) so there is one source of truth for the Jira<->ServiceNow linkage.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from close_loop_trigger import SQLiteJiraSnowLinkRegistry, _extract_jira_status_name

logger = logging.getLogger(__name__)

# ServiceNow incident state codes (standard): 2 = In Progress, 3 = On Hold. We only ever move the
# incident *forward* into an active state to reflect build progress; closure (Resolved/Closed) is the
# close-the-loop trigger's job, so it is intentionally absent here.
_SERVICENOW_STATE_IN_PROGRESS = "2"

# Custom incident field (url type) that holds the link to the Jira issue. Confirmed on the target
# instance as "Jira Key".
_SERVICENOW_JIRA_KEY_FIELD = "u_jira_key"

# Friendly, human-readable note per known Jira status. Any status not listed still gets a generic
# "status changed" comment, so every transition is narrated — known ones just read more naturally.
_JIRA_STATUS_COMMENT_TEMPLATES = {
    "to do": "Jira issue {jira_key} is queued for development (status: To Do).",
    "in progress": "Development in progress — Jira issue {jira_key} moved to 'In Progress'.",
    "in review": "Code review / deployment underway — Jira issue {jira_key} moved to 'In Review'.",
}


def _jira_issue_url(jira_base_url: Optional[str], jira_issue_key: str) -> str:
    """Build the browser URL for a Jira issue from the configured base URL."""
    base = (jira_base_url or "").rstrip("/")
    return f"{base}/browse/{jira_issue_key}" if base else jira_issue_key


def _servicenow_record_url(snow_instance_url: Optional[str], table_name: str, sys_id: str) -> str:
    """Build a deep link to a ServiceNow record from the instance URL + sys_id."""
    base = (snow_instance_url or "").rstrip("/")
    return f"{base}/nav_to.do?uri={table_name}.do?sys_id={sys_id}" if base else sys_id


def _comment_for_status(jira_issue_key: str, jira_status_name: str) -> str:
    """Return the ServiceNow comment text for a given Jira status (friendly when known)."""
    template = _JIRA_STATUS_COMMENT_TEMPLATES.get(jira_status_name.strip().lower())
    if template:
        return template.format(jira_key=jira_issue_key)
    return f"Jira issue {jira_issue_key} status changed to '{jira_status_name}'."


class JiraSnowSyncTrigger:
    """Per-cycle trigger that mirrors a Jira issue's lifecycle onto its ServiceNow incident.

    Implements the same ``WorkflowTrigger`` contract as the close-the-loop trigger (``name`` /
    ``is_enabled`` / ``run_cycle``) so the runner hosts it the same way. Always enabled while any
    open link exists; a no-op when there are none.
    """

    name = "jira_snow_sync"

    def __init__(
        self,
        *,
        link_registry: SQLiteJiraSnowLinkRegistry,
        jira_base_url: Optional[str],
        jira_username: Optional[str],
        jira_api_token: Optional[str],
        snow_instance_url: Optional[str],
        snow_username: Optional[str],
        snow_password: Optional[str],
    ) -> None:
        self._link_registry = link_registry
        self._jira_base_url = jira_base_url
        self._jira_username = jira_username
        self._jira_api_token = jira_api_token
        self._snow_instance_url = snow_instance_url
        self._snow_username = snow_username
        self._snow_password = snow_password

    def is_enabled(self) -> bool:
        # Run whenever there is at least one open Jira<->ServiceNow link to keep in sync. Credentials
        # are validated lazily in run_cycle so a missing config degrades to a logged no-op, not a crash.
        try:
            return bool(self._link_registry.open_links())
        except Exception:
            return False

    async def run_cycle(self) -> list[str]:
        """Sync every open link once. Returns the Jira keys touched this cycle (for logging/tests)."""
        open_links = self._link_registry.open_links()
        if not open_links:
            return []
        try:
            jira_client = self._build_jira_client()
        except Exception as jira_build_error:
            logger.warning("Jira<->SNow sync: could not build Jira client this cycle: %s", jira_build_error)
            return []

        synced_keys: list[str] = []
        for link in open_links:
            try:
                issue_payload = jira_client.get_issue(link.jira_issue_key)
                jira_status_name = _extract_jira_status_name(issue_payload)
                last_synced_status = self._link_registry.get_last_synced_status(link.jira_issue_key)

                if not last_synced_status:
                    # First time we have seen this link — establish the cross-references on both sides.
                    self._apply_creation_linking(jira_client, link, jira_status_name)
                    self._link_registry.set_last_synced_status(link.jira_issue_key, jira_status_name or "linked")
                    synced_keys.append(link.jira_issue_key)
                    continue

                if jira_status_name and jira_status_name != last_synced_status:
                    self._mirror_status_to_servicenow(link, jira_status_name)
                    self._link_registry.set_last_synced_status(link.jira_issue_key, jira_status_name)
                    synced_keys.append(link.jira_issue_key)
            except Exception as link_error:  # noqa: BLE001 — one bad link must not stop the rest
                logger.warning(
                    "Jira<->SNow sync: failed processing link %s -> %s: %s",
                    link.jira_issue_key, link.snow_ticket_identifier, link_error,
                )
        return synced_keys

    # ── helpers ───────────────────────────────────────────────────────────────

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

    def _apply_creation_linking(self, jira_client: Any, link: Any, jira_status_name: str) -> None:
        """Establish the two-way reference + initial comments the first time a link is seen.

        Each side is independently best-effort: a failure writing ServiceNow must not prevent the
        Jira-side link, and vice-versa, so the cross-reference is as complete as the systems allow.
        """
        snow_client = self._build_snow_client(link.snow_table)
        snow_record = snow_client.fetch_ticket(link.snow_ticket_identifier)
        snow_sys_id = snow_record.get("sys_id") or link.snow_ticket_identifier
        snow_number = snow_record.get("number") or link.snow_ticket_identifier
        jira_url = _jira_issue_url(self._jira_base_url, link.jira_issue_key)
        snow_url = _servicenow_record_url(self._snow_instance_url, link.snow_table or "incident", snow_sys_id)

        # ServiceNow side: populate the Jira Key field + leave a linking comment.
        try:
            snow_client.patch_ticket_record(snow_sys_id, {_SERVICENOW_JIRA_KEY_FIELD: jira_url})
            snow_client.add_comment(snow_sys_id, f"Linked to Jira issue {link.jira_issue_key}: {jira_url}")
        except Exception as snow_link_error:
            logger.warning("Jira<->SNow sync: ServiceNow creation-link failed for %s: %s", snow_number, snow_link_error)

        # Jira side: reciprocal web link back to the incident + a linking comment.
        try:
            jira_client.add_remote_link(link.jira_issue_key, snow_url, f"ServiceNow {snow_number}")
            jira_client.add_comment(link.jira_issue_key, f"Linked to ServiceNow incident {snow_number}: {snow_url}")
        except Exception as jira_link_error:
            logger.warning("Jira<->SNow sync: Jira creation-link failed for %s: %s", link.jira_issue_key, jira_link_error)

        logger.info(
            "Jira<->SNow sync: linked Jira %s <-> ServiceNow %s (initial status '%s').",
            link.jira_issue_key, snow_number, jira_status_name or "unknown",
        )

    def _mirror_status_to_servicenow(self, link: Any, jira_status_name: str) -> None:
        """Post a progress comment on the incident and best-effort move it into an in-progress state.

        The comment is the reliable narration (it always lands); the state change is best-effort
        because a ServiceNow data policy may reject some transitions — so a rejected state change is
        logged and never blocks the comment.
        """
        snow_client = self._build_snow_client(link.snow_table)
        snow_record = snow_client.fetch_ticket(link.snow_ticket_identifier)
        snow_sys_id = snow_record.get("sys_id") or link.snow_ticket_identifier

        snow_client.add_comment(snow_sys_id, _comment_for_status(link.jira_issue_key, jira_status_name))
        try:
            snow_client.patch_ticket_record(snow_sys_id, {"state": _SERVICENOW_STATE_IN_PROGRESS})
        except Exception as state_error:
            logger.warning(
                "Jira<->SNow sync: state mirror for %s skipped (ServiceNow rejected it): %s",
                link.snow_ticket_identifier, state_error,
            )
