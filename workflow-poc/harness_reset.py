"""Deterministic reset for the live SimHITL end-to-end harness.

Brings the environment back to a known-clean baseline between drives so a run never inherits
stale state from a previous one:

- clears the local admin DB run state (build runs, production runs, stop events) and removes
  pending HITL checkpoint files, so a previous drive's WAITING_DEV/DEPLOYING runs are not
  re-driven;
- closes the ServiceNow incidents THIS harness created (tagged with the SIM_HITL_E2E correlation
  id) so they drop out of the runner's scoped poll instead of being picked up again.

ServiceNow HTTP access is injected (http_get/http_patch) so the logic is unit-tested without any
network or real credentials. Only incidents carrying the harness correlation tag are ever
touched — foreign/real incidents are never modified.
"""

from __future__ import annotations

import base64
import json
import logging
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from sim_hitl_e2e import SIM_HITL_E2E_CORRELATION_ID

logger = logging.getLogger(__name__)

# ServiceNow incident_state value used to retire a test incident. 8 = "Canceled" by default —
# a non-active state, so a closed test incident leaves the active=true poll.
DEFAULT_CLOSED_INCIDENT_STATE = "8"


# ── Local DB / checkpoint reset ────────────────────────────────────────────────


def remove_checkpoint_files(checkpoint_directory: str) -> int:
    """Delete every *.json HITL checkpoint file in the directory. Returns the count removed."""
    directory_path = Path(checkpoint_directory)
    if not directory_path.is_dir():
        return 0
    removed_count = 0
    for checkpoint_file in directory_path.glob("*.json"):
        try:
            checkpoint_file.unlink()
            removed_count += 1
        except OSError as removal_error:  # pragma: no cover - filesystem edge case
            logger.warning("Could not remove checkpoint file %s: %s", checkpoint_file, removal_error)
    return removed_count


def clear_local_run_state(store: Any, checkpoint_directory: str) -> dict[str, int]:
    """Clear all build runs, production runs, stop events, and checkpoint files.

    Returns a summary dict of how many of each were removed so the caller can report it.
    """
    summary = {
        "build_runs_deleted": store.delete_all_build_runs(),
        "production_runs_deleted": store.delete_all_production_runs(),
        "stop_events_deleted": store.delete_all_stop_events(),
        "checkpoint_files_removed": remove_checkpoint_files(checkpoint_directory),
    }
    return summary


# ── ServiceNow credential resolution ───────────────────────────────────────────


def resolve_servicenow_credentials(servicenow_config: Any, environment: dict[str, str]) -> tuple[str, str, str]:
    """Resolve (instance_url, username, password) for ServiceNow, preferring the stored config.

    The active admin-config ServiceNow credentials are the ones the API uses successfully to
    create incidents, so they are tried first; raw environment variables are only a fallback.
    This fixes the reset's 401s, which came from using env creds that did not authenticate.
    Returns empty strings when nothing usable is found.
    """
    if servicenow_config is not None:
        stored_url = (getattr(servicenow_config, "instance_url", "") or "").strip()
        stored_username = (getattr(servicenow_config, "username", "") or "").strip()
        stored_password = (getattr(servicenow_config, "password", "") or "").strip()
        if stored_url and stored_username and stored_password:
            return stored_url, stored_username, stored_password

    fallback_url = (environment.get("SERVICE_NOW_INSTANCE_URL") or environment.get("SNOW_DEV_ADMIN_URL") or "").strip()
    fallback_username = (environment.get("SERVICE_NOW_USERNAME") or environment.get("SNOW_DEV_ADMIN_USERNAME") or "").strip()
    fallback_password = (environment.get("SERVICE_NOW_PASSWORD") or environment.get("SNOW_DEV_ADMIN_PASSWORD") or "").strip()
    return fallback_url, fallback_username, fallback_password


# ── ServiceNow incident reset ──────────────────────────────────────────────────


def _basic_auth_header(username: str, password: str) -> str:
    """Build an HTTP Basic auth header value for the ServiceNow REST API."""
    raw_credentials = f"{username}:{password}".encode("utf-8")
    return "Basic " + base64.b64encode(raw_credentials).decode("ascii")


def _default_http_get(url: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    """GET a ServiceNow table query and return the result list."""
    request = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 - configured SNow URL
        payload = json.loads(response.read().decode("utf-8"))
    result = payload.get("result") if isinstance(payload, dict) else None
    return result if isinstance(result, list) else []


def _default_http_patch(url: str, headers: dict[str, str], body: dict[str, str]) -> None:
    """PATCH a ServiceNow incident record with the given field updates."""
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), headers=headers, method="PATCH"
    )
    with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 - configured SNow URL
        response.read()


def close_tagged_servicenow_incidents(
    instance_url: str,
    username: str,
    password: str,
    *,
    table_name: str = "incident",
    correlation_id: str = SIM_HITL_E2E_CORRELATION_ID,
    closed_state: str = DEFAULT_CLOSED_INCIDENT_STATE,
    http_get: Callable[[str, dict[str, str]], list[dict[str, Any]]] = _default_http_get,
    http_patch: Callable[[str, dict[str, str], dict[str, str]], None] = _default_http_patch,
) -> dict[str, Any]:
    """Close every ACTIVE ServiceNow incident this harness created (by correlation tag).

    Only incidents whose correlation_id starts with the harness marker are touched — real/foreign
    incidents are never modified. Each matching incident is PATCHed to a non-active state so it
    drops out of the runner's poll. Returns a summary with the closed incident numbers.
    """
    normalized_base_url = instance_url.rstrip("/")
    if not normalized_base_url.lower().startswith("http"):
        normalized_base_url = f"https://{normalized_base_url}"
    auth_headers = {
        "Authorization": _basic_auth_header(username, password),
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    # Query only our own still-active test incidents.
    encoded_query = urllib.parse.quote(f"active=true^correlation_idSTARTSWITH{correlation_id}")
    query_url = (
        f"{normalized_base_url}/api/now/table/{urllib.parse.quote(table_name)}"
        f"?sysparm_query={encoded_query}&sysparm_fields=sys_id,number&sysparm_limit=100"
    )
    matching_incidents = http_get(query_url, auth_headers)

    closed_incident_numbers: list[str] = []
    failed_incident_numbers: list[str] = []
    for incident_record in matching_incidents:
        incident_sys_id = str(incident_record.get("sys_id") or "").strip()
        incident_number = str(incident_record.get("number") or incident_sys_id).strip()
        if not incident_sys_id:
            continue
        patch_url = f"{normalized_base_url}/api/now/table/{urllib.parse.quote(table_name)}/{incident_sys_id}"
        try:
            http_patch(patch_url, auth_headers, {"incident_state": closed_state, "active": "false"})
            closed_incident_numbers.append(incident_number)
        except Exception as patch_error:
            logger.warning("Could not close incident %s: %s", incident_number, patch_error)
            failed_incident_numbers.append(incident_number)

    return {
        "matched": len(matching_incidents),
        "closed": closed_incident_numbers,
        "failed": failed_incident_numbers,
    }
