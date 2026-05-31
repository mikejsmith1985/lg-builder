"""
Tests for runtime environment bootstrap using local vault metadata only.
"""

from __future__ import annotations

import json

import runtime_env_bootstrap


class _FakeHttpResponse:
    """Fake HTTP response object for urlopen patching in unit tests."""

    def __init__(self, payload: str):
        self.payload = payload

    def read(self) -> bytes:
        return self.payload.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        del exc_type, exc_value, traceback
        return False


def test_bootstrap_sets_urls_and_default_project_key_from_vault_metadata(monkeypatch):
    """GIVEN missing URL env vars WHEN vault metadata includes associated URLs THEN bootstrap sets runtime values."""
    monkeypatch.delenv("JIRA_BASE_URL", raising=False)
    monkeypatch.delenv("SERVICE_NOW_INSTANCE_URL", raising=False)
    monkeypatch.delenv("JIRA_PROJECT_KEY", raising=False)
    # SNOW_DEV_ADMIN_URL is aliased onto SERVICE_NOW_INSTANCE_URL during bootstrap, so it must
    # be cleared too; otherwise a leaked value pre-sets the URL and the vault-metadata path is
    # skipped, making this test order-dependent under the full suite.
    monkeypatch.delenv("SNOW_DEV_ADMIN_URL", raising=False)
    monkeypatch.setenv("JIRA_USERNAME", "jira-user")
    monkeypatch.setenv("JIRA_API_TOKEN", "jira-token")
    monkeypatch.setenv("SERVICE_NOW_USERNAME", "service-now-user")
    monkeypatch.setenv("SERVICE_NOW_PASSWORD", "service-now-password")

    vault_entries_payload = [
        {
            "secretName": "Jira Username",
            "envVarName": "JIRA_USERNAME",
            "associatedUrl": "https://example.atlassian.net",
        },
        {
            "secretName": "ServiceNow Password",
            "envVarName": "SERVICE_NOW_PASSWORD",
            "associatedUrl": "https://example.service-now.com",
        },
    ]

    def fake_urlopen(http_request, timeout=2):
        del timeout
        request_url = http_request.full_url
        if "localhost:3005" in request_url:
            return _FakeHttpResponse(json.dumps(vault_entries_payload))
        raise OSError("port unavailable")

    monkeypatch.setattr(runtime_env_bootstrap.request, "urlopen", fake_urlopen)

    summary = runtime_env_bootstrap.ensure_live_integration_environment()

    assert summary["was_jira_base_url_set_from_vault_metadata"] is True
    assert summary["was_service_now_instance_url_set_from_vault_metadata"] is True
    assert summary["was_jira_project_key_defaulted"] is True
    assert summary["can_use_live_integrations"] is True
    assert summary["missing_required_runtime_items"] == []


def test_bootstrap_preserves_existing_urls(monkeypatch):
    """GIVEN existing URL env vars WHEN bootstrap runs THEN existing values are preserved."""
    monkeypatch.setenv("JIRA_BASE_URL", "https://existing.atlassian.net")
    monkeypatch.setenv("SERVICE_NOW_INSTANCE_URL", "https://existing.service-now.com")
    monkeypatch.setenv("JIRA_PROJECT_KEY", "SBRO")
    monkeypatch.setenv("JIRA_USERNAME", "jira-user")
    monkeypatch.setenv("JIRA_API_TOKEN", "jira-token")
    monkeypatch.setenv("SERVICE_NOW_USERNAME", "service-now-user")
    monkeypatch.setenv("SERVICE_NOW_PASSWORD", "service-now-password")
    monkeypatch.setattr(runtime_env_bootstrap.request, "urlopen", lambda http_request, timeout=2: (_ for _ in ()).throw(OSError()))

    summary = runtime_env_bootstrap.ensure_live_integration_environment()

    assert summary["was_jira_base_url_set_from_vault_metadata"] is False
    assert summary["was_service_now_instance_url_set_from_vault_metadata"] is False
    assert summary["can_use_live_integrations"] is True


def test_bootstrap_reports_missing_runtime_items_when_environment_is_incomplete(monkeypatch):
    """GIVEN incomplete environment WHEN vault metadata is unavailable THEN missing runtime requirements are reported."""
    candidate_environment_names = {
        environment_name
        for environment_name_group in runtime_env_bootstrap.REQUIRED_RUNTIME_ENVIRONMENT_CANDIDATES.values()
        for environment_name in environment_name_group
    }
    for environment_name in candidate_environment_names:
        monkeypatch.delenv(environment_name, raising=False)
    monkeypatch.setattr(runtime_env_bootstrap.request, "urlopen", lambda http_request, timeout=2: (_ for _ in ()).throw(OSError()))

    summary = runtime_env_bootstrap.ensure_live_integration_environment()

    assert summary["can_use_live_integrations"] is False
    assert "JIRA_BASE_URL" in summary["missing_required_runtime_items"]
    assert "SERVICE_NOW_INSTANCE_URL" in summary["missing_required_runtime_items"]
    assert "JIRA_USERNAME" in summary["missing_required_runtime_items"]
    assert "SERVICE_NOW_PASSWORD" in summary["missing_required_runtime_items"]


def test_bootstrap_maps_service_now_dev_admin_aliases(monkeypatch):
    """GIVEN dev-admin ServiceNow env vars WHEN bootstrap runs THEN standard env aliases are set."""
    monkeypatch.delenv("SERVICE_NOW_INSTANCE_URL", raising=False)
    monkeypatch.delenv("SERVICE_NOW_USERNAME", raising=False)
    monkeypatch.delenv("SERVICE_NOW_PASSWORD", raising=False)
    monkeypatch.setenv("SNOW_DEV_ADMIN_URL", "https://dev275188.service-now.com")
    monkeypatch.setenv("SNOW_DEV_ADMIN_USERNAME", "dev-admin-user")
    monkeypatch.setenv("SNOW_DEV_ADMIN_PASSWORD", "dev-admin-password")
    monkeypatch.setattr(runtime_env_bootstrap.request, "urlopen", lambda http_request, timeout=2: (_ for _ in ()).throw(OSError()))

    summary = runtime_env_bootstrap.ensure_live_integration_environment()

    assert summary["was_service_now_url_set_from_dev_admin"] is True
    assert summary["was_service_now_username_set_from_dev_admin"] is True
    assert summary["was_service_now_password_set_from_dev_admin"] is True
    assert summary["has_service_now_instance_url"] is True


def test_bootstrap_includes_integration_mode_in_summary(monkeypatch):
    """GIVEN environment configured WHEN bootstrap runs THEN integration mode is included in summary."""
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net")
    monkeypatch.setenv("SERVICE_NOW_INSTANCE_URL", "https://example.service-now.com")
    monkeypatch.setenv("JIRA_PROJECT_KEY", "SBRO")
    monkeypatch.setenv("JIRA_USERNAME", "jira-user")
    monkeypatch.setenv("JIRA_API_TOKEN", "jira-token")
    monkeypatch.setenv("SERVICE_NOW_USERNAME", "service-now-user")
    monkeypatch.setenv("SERVICE_NOW_PASSWORD", "service-now-password")
    monkeypatch.delenv("INTEGRATION_MODE", raising=False)
    monkeypatch.setattr(runtime_env_bootstrap.request, "urlopen", lambda http_request, timeout=2: (_ for _ in ()).throw(OSError()))

    summary = runtime_env_bootstrap.ensure_live_integration_environment()

    assert summary["integration_mode"] == "rest"
    assert summary["is_mcp_mode_selected"] is False
    assert summary["can_use_live_integrations"] is True
    assert summary.get("mcp_mode_warning") is None


def test_bootstrap_allows_mcp_mode_when_local_runtime_is_available(monkeypatch):
    """GIVEN INTEGRATION_MODE=mcp with local MCP runtime WHEN bootstrap runs THEN live integrations stay enabled."""
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net")
    monkeypatch.setenv("SERVICE_NOW_INSTANCE_URL", "https://example.service-now.com")
    monkeypatch.setenv("JIRA_PROJECT_KEY", "SBRO")
    monkeypatch.setenv("JIRA_USERNAME", "jira-user")
    monkeypatch.setenv("JIRA_API_TOKEN", "jira-token")
    monkeypatch.setenv("SERVICE_NOW_USERNAME", "service-now-user")
    monkeypatch.setenv("SERVICE_NOW_PASSWORD", "service-now-password")
    monkeypatch.setenv("INTEGRATION_MODE", "mcp")
    monkeypatch.setattr(runtime_env_bootstrap.request, "urlopen", lambda http_request, timeout=2: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(runtime_env_bootstrap, "_has_local_mcp_runtime_available", lambda: True)

    summary = runtime_env_bootstrap.ensure_live_integration_environment()

    assert summary["integration_mode"] == "mcp"
    assert summary["is_mcp_mode_selected"] is True
    assert summary["has_local_mcp_runtime"] is True
    assert summary["can_use_live_integrations"] is True
    assert summary["mcp_mode_warning"] is None


def test_bootstrap_reports_mcp_warning_when_local_runtime_is_missing(monkeypatch):
    """GIVEN INTEGRATION_MODE=mcp without local MCP runtime WHEN bootstrap runs THEN a capability warning is returned."""
    monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net")
    monkeypatch.setenv("SERVICE_NOW_INSTANCE_URL", "https://example.service-now.com")
    monkeypatch.setenv("JIRA_PROJECT_KEY", "SBRO")
    monkeypatch.setenv("JIRA_USERNAME", "jira-user")
    monkeypatch.setenv("JIRA_API_TOKEN", "jira-token")
    monkeypatch.setenv("SERVICE_NOW_USERNAME", "service-now-user")
    monkeypatch.setenv("SERVICE_NOW_PASSWORD", "service-now-password")
    monkeypatch.setenv("INTEGRATION_MODE", "mcp")
    monkeypatch.setattr(runtime_env_bootstrap.request, "urlopen", lambda http_request, timeout=2: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(runtime_env_bootstrap, "_has_local_mcp_runtime_available", lambda: False)

    summary = runtime_env_bootstrap.ensure_live_integration_environment()

    assert summary["integration_mode"] == "mcp"
    assert summary["is_mcp_mode_selected"] is True
    assert summary["can_use_live_integrations"] is False
    assert summary["mcp_mode_warning"] is not None
    assert "repo-owned Jira and ServiceNow MCP runtime files are not available" in summary["mcp_mode_warning"]


def test_bootstrap_reports_missing_credentials_even_when_mcp_runtime_exists(monkeypatch):
    """GIVEN INTEGRATION_MODE=mcp without credentials WHEN bootstrap runs THEN missing runtime items are reported."""
    monkeypatch.delenv("JIRA_BASE_URL", raising=False)
    monkeypatch.delenv("SERVICE_NOW_INSTANCE_URL", raising=False)
    monkeypatch.delenv("JIRA_USERNAME", raising=False)
    monkeypatch.delenv("JIRA_API_TOKEN", raising=False)
    monkeypatch.delenv("SERVICE_NOW_USERNAME", raising=False)
    monkeypatch.delenv("SERVICE_NOW_PASSWORD", raising=False)
    monkeypatch.setenv("INTEGRATION_MODE", "mcp")
    monkeypatch.setattr(runtime_env_bootstrap.request, "urlopen", lambda http_request, timeout=2: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(runtime_env_bootstrap, "_has_local_mcp_runtime_available", lambda: True)

    summary = runtime_env_bootstrap.ensure_live_integration_environment()

    assert summary["integration_mode"] == "mcp"
    assert summary["is_mcp_mode_selected"] is True
    assert summary["can_use_live_integrations"] is False
    assert "JIRA_BASE_URL" in summary["missing_required_runtime_items"]
    assert summary["mcp_mode_warning"] is None
