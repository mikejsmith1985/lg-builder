"""
Integration seam tests for the Vault bootstrap and runtime environment bootstrap path.
"""

from __future__ import annotations

from pathlib import Path

import fetch_from_vault
import runtime_env_bootstrap


COMPLETE_VAULT_DATA = {
    "service_now_username": "sn-user",
    "service_now_password": "sn-pass",
    "service_now_url": "https://dev99.service-now.com",
    "jira_token": "jira-tok",
    "jira_url": "https://acme.atlassian.net",
    "jira_project": "SBRO",
    "jira_username": "jira-user@acme.com",
}


def _apply_environment_file(monkeypatch, environment_file_content: str) -> None:
    """Apply bash-style KEY=value lines to the test environment."""
    for environment_line in environment_file_content.splitlines():
        environment_name, _, environment_value = environment_line.partition("=")
        monkeypatch.setenv(environment_name.strip(), environment_value.strip())


def test_vault_environment_file_satisfies_runtime_bootstrap(monkeypatch):
    """A complete Vault entry should satisfy all runtime bootstrap requirements."""
    fetcher = fetch_from_vault.VaultCredentialFetcher("http://localhost:3005", "test-token")
    environment_file_content = fetcher.build_environment_file(COMPLETE_VAULT_DATA)

    _apply_environment_file(monkeypatch, environment_file_content)
    monkeypatch.setattr(
        runtime_env_bootstrap.request,
        "urlopen",
        lambda http_request, timeout=2: (_ for _ in ()).throw(OSError()),
    )

    bootstrap_summary = runtime_env_bootstrap.ensure_live_integration_environment()

    assert bootstrap_summary["can_use_live_integrations"] is True
    assert bootstrap_summary["missing_required_runtime_items"] == []


def test_vault_environment_file_reports_missing_jira_username(monkeypatch):
    """Missing Jira username should surface in runtime bootstrap validation."""
    incomplete_vault_data = {key: value for key, value in COMPLETE_VAULT_DATA.items() if key != "jira_username"}
    fetcher = fetch_from_vault.VaultCredentialFetcher("http://localhost:3005", "test-token")
    environment_file_content = fetcher.build_environment_file(incomplete_vault_data)

    _apply_environment_file(monkeypatch, environment_file_content)
    monkeypatch.delenv("JIRA_USERNAME", raising=False)
    monkeypatch.delenv("ATLASSIAN_USERNAME", raising=False)
    monkeypatch.setattr(
        runtime_env_bootstrap.request,
        "urlopen",
        lambda http_request, timeout=2: (_ for _ in ()).throw(OSError()),
    )

    bootstrap_summary = runtime_env_bootstrap.ensure_live_integration_environment()

    assert "JIRA_USERNAME" in bootstrap_summary["missing_required_runtime_items"]


def test_dockerfile_normalizes_entrypoint_line_endings():
    """The Docker image should normalize entrypoint line endings so Linux can execute it from a Windows checkout."""
    dockerfile_path = Path(__file__).with_name("Dockerfile")
    dockerfile_content = dockerfile_path.read_text(encoding="utf-8")

    assert "sed -i 's/\\r$//' entrypoint.sh && chmod +x entrypoint.sh" in dockerfile_content
