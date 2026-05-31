"""
Runtime environment bootstrap for live ServiceNow and Jira integrations.

This module only reads local vault metadata to infer base URLs. It never reads,
prints, or stores secret values. It also validates integration mode selection
to prevent silent REST fallback when MCP mode is configured.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional
from urllib import error, request

from integration_adapters import IntegrationMode, resolve_integration_mode


DEFAULT_VAULT_PORT_CANDIDATES = (3005, 3000, 4000)
DEFAULT_VAULT_ENTRIES_PATH = "/api/vault/entries"
DEFAULT_VAULT_REQUEST_TIMEOUT_SECONDS = 2
DEFAULT_JIRA_PROJECT_KEY = "SBRO"
JIRA_KEYWORDS = ("jira", "atlassian")
SERVICE_NOW_KEYWORDS = ("service now", "servicenow", "snow")
JIRA_URL_ENVIRONMENT_NAME = "JIRA_BASE_URL"
SERVICE_NOW_URL_ENVIRONMENT_NAME = "SERVICE_NOW_INSTANCE_URL"
JIRA_PROJECT_KEY_ENVIRONMENT_NAME = "JIRA_PROJECT_KEY"
SERVICE_NOW_USERNAME_ENVIRONMENT_NAME = "SERVICE_NOW_USERNAME"
SERVICE_NOW_PASSWORD_ENVIRONMENT_NAME = "SERVICE_NOW_PASSWORD"
SERVICE_NOW_DEV_ADMIN_URL_ENVIRONMENT_NAME = "SNOW_DEV_ADMIN_URL"
SERVICE_NOW_DEV_ADMIN_USERNAME_ENVIRONMENT_NAME = "SNOW_DEV_ADMIN_USERNAME"
SERVICE_NOW_DEV_ADMIN_PASSWORD_ENVIRONMENT_NAME = "SNOW_DEV_ADMIN_PASSWORD"
REQUIRED_RUNTIME_ENVIRONMENT_CANDIDATES = {
    "JIRA_BASE_URL": (JIRA_URL_ENVIRONMENT_NAME, "JIRA_URL"),
    "JIRA_USERNAME": ("JIRA_USERNAME", "ATLASSIAN_USERNAME"),
    "JIRA_API_TOKEN": ("JIRA_API_TOKEN", "JIRA_PASSWORD", "ATLASSIAN_API_TOKEN"),
    "SERVICE_NOW_INSTANCE_URL": (
        SERVICE_NOW_DEV_ADMIN_URL_ENVIRONMENT_NAME,
        SERVICE_NOW_URL_ENVIRONMENT_NAME,
        "SERVICENOW_DEV_URL",
    ),
    "SERVICE_NOW_USERNAME": (
        SERVICE_NOW_DEV_ADMIN_USERNAME_ENVIRONMENT_NAME,
        SERVICE_NOW_USERNAME_ENVIRONMENT_NAME,
        "SERVICENOW_DEV_USERNAME",
    ),
    "SERVICE_NOW_PASSWORD": (
        SERVICE_NOW_DEV_ADMIN_PASSWORD_ENVIRONMENT_NAME,
        SERVICE_NOW_PASSWORD_ENVIRONMENT_NAME,
        "SERVICENOW_DEV_PASSWORD",
    ),
    "JIRA_PROJECT_KEY": (JIRA_PROJECT_KEY_ENVIRONMENT_NAME, "JIRA_DEFAULT_PROJECT_KEY"),
}


def _request_vault_entries_from_port(port_number: int) -> Optional[list[dict[str, Any]]]:
    """Fetch vault entry metadata from a local Forge API port, returning None when unavailable."""
    vault_entries_url = f"http://localhost:{port_number}{DEFAULT_VAULT_ENTRIES_PATH}"
    http_request = request.Request(vault_entries_url, method="GET")
    try:
        with request.urlopen(http_request, timeout=DEFAULT_VAULT_REQUEST_TIMEOUT_SECONDS) as response:
            response_payload = response.read().decode("utf-8")
    except (error.HTTPError, error.URLError, TimeoutError, ValueError, OSError):
        return None

    try:
        parsed_payload = json.loads(response_payload)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed_payload, list):
        return [entry for entry in parsed_payload if isinstance(entry, dict)]
    return None


def _load_vault_entries_metadata(port_candidates: tuple[int, ...]) -> tuple[list[dict[str, Any]], Optional[int]]:
    """Try known Forge ports and return the first available vault metadata payload."""
    for port_number in port_candidates:
        vault_entries = _request_vault_entries_from_port(port_number)
        if vault_entries is not None:
            return vault_entries, port_number
    return [], None


def _matches_keywords(candidate_text: str, keywords: tuple[str, ...]) -> bool:
    """Determine whether metadata text hints at Jira or ServiceNow ownership."""
    normalized_text = candidate_text.lower()
    return any(keyword in normalized_text for keyword in keywords)


def _extract_associated_url(vault_entry: dict[str, Any]) -> Optional[str]:
    """Extract a usable associated URL from vault metadata fields."""
    direct_url_candidates = (
        vault_entry.get("associatedUrl"),
        vault_entry.get("associated_url"),
        vault_entry.get("url"),
    )
    for direct_candidate in direct_url_candidates:
        if isinstance(direct_candidate, str) and direct_candidate.strip():
            return direct_candidate.strip()

    collection_candidates = (
        vault_entry.get("associatedUrls"),
        vault_entry.get("associated_urls"),
        vault_entry.get("urls"),
    )
    for candidate_collection in collection_candidates:
        if isinstance(candidate_collection, list):
            for candidate_value in candidate_collection:
                if isinstance(candidate_value, str) and candidate_value.strip():
                    return candidate_value.strip()
    return None


def _infer_associated_url(vault_entries: list[dict[str, Any]], keywords: tuple[str, ...]) -> Optional[str]:
    """Infer a service base URL from matching vault metadata entry text."""
    for vault_entry in vault_entries:
        metadata_fragments = [
            str(vault_entry.get("secretName") or ""),
            str(vault_entry.get("envVarName") or ""),
            str(vault_entry.get("description") or ""),
        ]
        metadata_text = " ".join(metadata_fragments)
        if not _matches_keywords(metadata_text, keywords):
            continue
        associated_url = _extract_associated_url(vault_entry)
        if associated_url:
            return associated_url
    return None


def _has_any_environment_value(environment_names: tuple[str, ...]) -> bool:
    """Check whether at least one candidate environment variable has a value."""
    return any(bool(os.getenv(environment_name)) for environment_name in environment_names)


def _collect_missing_runtime_items() -> list[str]:
    """List live integration requirements still missing after bootstrap."""
    missing_runtime_items: list[str] = []
    for runtime_item_name, candidate_environment_names in REQUIRED_RUNTIME_ENVIRONMENT_CANDIDATES.items():
        if not _has_any_environment_value(candidate_environment_names):
            missing_runtime_items.append(runtime_item_name)
    return missing_runtime_items


def _apply_service_now_dev_admin_environment_aliases() -> dict[str, bool]:
    """Apply dev-admin aliases so ServiceNow runtime uses the intended credential pair."""
    environment_updates = {
        "was_service_now_username_set_from_dev_admin": False,
        "was_service_now_password_set_from_dev_admin": False,
        "was_service_now_url_set_from_dev_admin": False,
    }

    dev_admin_username = os.getenv(SERVICE_NOW_DEV_ADMIN_USERNAME_ENVIRONMENT_NAME)
    if dev_admin_username and not os.getenv(SERVICE_NOW_USERNAME_ENVIRONMENT_NAME):
        os.environ[SERVICE_NOW_USERNAME_ENVIRONMENT_NAME] = dev_admin_username
        environment_updates["was_service_now_username_set_from_dev_admin"] = True

    dev_admin_password = os.getenv(SERVICE_NOW_DEV_ADMIN_PASSWORD_ENVIRONMENT_NAME)
    if dev_admin_password and not os.getenv(SERVICE_NOW_PASSWORD_ENVIRONMENT_NAME):
        os.environ[SERVICE_NOW_PASSWORD_ENVIRONMENT_NAME] = dev_admin_password
        environment_updates["was_service_now_password_set_from_dev_admin"] = True

    dev_admin_url = os.getenv(SERVICE_NOW_DEV_ADMIN_URL_ENVIRONMENT_NAME)
    if dev_admin_url and not os.getenv(SERVICE_NOW_URL_ENVIRONMENT_NAME):
        os.environ[SERVICE_NOW_URL_ENVIRONMENT_NAME] = dev_admin_url
        environment_updates["was_service_now_url_set_from_dev_admin"] = True

    return environment_updates


def _has_local_mcp_runtime_available() -> bool:
    """Check whether the local repo-owned MCP runtime files are present."""
    required_mcp_files = (
        "mcp_tool_runner.py",
        "mcp_jira_server.py",
        "mcp_servicenow_server.py",
    )
    return all(Path(__file__).with_name(required_file_name).exists() for required_file_name in required_mcp_files)


def ensure_live_integration_environment() -> dict[str, Any]:
    """Ensure live integration runtime settings are available using vault metadata when possible."""
    vault_entries, resolved_vault_port = _load_vault_entries_metadata(DEFAULT_VAULT_PORT_CANDIDATES)
    environment_alias_summary = _apply_service_now_dev_admin_environment_aliases()
    selected_integration_mode = resolve_integration_mode()
    jira_url_was_set = False
    service_now_url_was_set = False
    jira_project_key_was_defaulted = False

    if not os.getenv(JIRA_URL_ENVIRONMENT_NAME):
        inferred_jira_url = _infer_associated_url(vault_entries, JIRA_KEYWORDS)
        if inferred_jira_url:
            os.environ[JIRA_URL_ENVIRONMENT_NAME] = inferred_jira_url
            jira_url_was_set = True

    if not os.getenv(SERVICE_NOW_URL_ENVIRONMENT_NAME):
        inferred_service_now_url = _infer_associated_url(vault_entries, SERVICE_NOW_KEYWORDS)
        if inferred_service_now_url:
            os.environ[SERVICE_NOW_URL_ENVIRONMENT_NAME] = inferred_service_now_url
            service_now_url_was_set = True

    if not os.getenv(JIRA_PROJECT_KEY_ENVIRONMENT_NAME):
        os.environ[JIRA_PROJECT_KEY_ENVIRONMENT_NAME] = DEFAULT_JIRA_PROJECT_KEY
        jira_project_key_was_defaulted = True

    missing_runtime_items = _collect_missing_runtime_items()
    can_use_rest_integrations = len(missing_runtime_items) == 0
    is_mcp_mode_selected = selected_integration_mode == IntegrationMode.MCP
    has_local_mcp_runtime = _has_local_mcp_runtime_available()

    mcp_mode_warning = None
    if is_mcp_mode_selected and not has_local_mcp_runtime:
        mcp_mode_warning = (
            "MCP mode is selected, but the repo-owned Jira and ServiceNow MCP runtime files are not available. "
            "Live integrations are blocked to prevent silent REST fallback."
        )
    can_use_mcp_integrations = has_local_mcp_runtime and len(missing_runtime_items) == 0

    return {
        "was_vault_metadata_retrieved": bool(vault_entries),
        "vault_entries_count": len(vault_entries),
        "vault_metadata_port": resolved_vault_port,
        "was_jira_base_url_set_from_vault_metadata": jira_url_was_set,
        "was_service_now_instance_url_set_from_vault_metadata": service_now_url_was_set,
        "was_jira_project_key_defaulted": jira_project_key_was_defaulted,
        **environment_alias_summary,
        "has_jira_base_url": _has_any_environment_value(REQUIRED_RUNTIME_ENVIRONMENT_CANDIDATES["JIRA_BASE_URL"]),
        "has_service_now_instance_url": _has_any_environment_value(
            REQUIRED_RUNTIME_ENVIRONMENT_CANDIDATES["SERVICE_NOW_INSTANCE_URL"]
        ),
        "has_jira_project_key": _has_any_environment_value(REQUIRED_RUNTIME_ENVIRONMENT_CANDIDATES["JIRA_PROJECT_KEY"]),
        "missing_required_runtime_items": missing_runtime_items,
        "integration_mode": selected_integration_mode.value,
        "is_mcp_mode_selected": is_mcp_mode_selected,
        "has_local_mcp_runtime": has_local_mcp_runtime,
        "can_use_live_integrations": can_use_rest_integrations if not is_mcp_mode_selected else can_use_mcp_integrations,
        "mcp_mode_warning": mcp_mode_warning,
    }
