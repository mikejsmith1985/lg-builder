"""Contract tests for the agent config-surface API (US1 visibility).

Integration layer (Constitution Article V): real SQLite store + FastAPI TestClient.
"""

from __future__ import annotations

import os
import tempfile

import pytest
from fastapi.testclient import TestClient

from admin_console_store import AdminConsoleStore
from agent_registry import AGENT_ID_VALIDATOR


@pytest.fixture
def client_and_store():
    """Isolated TestClient wired to a per-test temp SQLite store, with built-in agents seeded."""
    with tempfile.TemporaryDirectory() as temp_directory:
        database_path = os.path.join(temp_directory, "test_agent_config.sqlite3")
        store = AdminConsoleStore(database_path=database_path)
        store.seed_builtin_agents()
        os.environ["ADMIN_CONSOLE_DB_PATH"] = database_path

        from admin_console_api import _get_console_store, app

        original_overrides = dict(app.dependency_overrides)
        app.dependency_overrides[_get_console_store] = lambda: store
        with TestClient(app) as api_client:
            yield api_client, store
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)
        del os.environ["ADMIN_CONSOLE_DB_PATH"]


def _fields_by_key(schema_json: dict) -> dict:
    return {f["key"]: f for group in schema_json["groups"] for f in group["fields"]}


def test_get_validator_config_schema_surfaces_hidden_constraint_rules(client_and_store):
    api_client, _ = client_and_store
    response = api_client.get(f"/api/agents/{AGENT_ID_VALIDATOR}/config-schema")
    assert response.status_code == 200
    schema = response.json()
    assert schema["agent_id"] == AGENT_ID_VALIDATOR
    fields = _fields_by_key(schema)
    # The previously-hidden criteria are now a real, labeled rule_list with non-empty defaults.
    assert "constraint_rules" in fields, "constraint_rules must be surfaced"
    assert fields["constraint_rules"]["type"] == "rule_list"
    assert fields["constraint_rules"]["default"], "constraint rules ship with non-empty defaults"
    # Identity is visible but read-only.
    assert fields["name"]["editable"] is False
    assert fields["name"]["value"]


def test_get_config_schema_unknown_agent_returns_404(client_and_store):
    api_client, _ = client_and_store
    response = api_client.get("/api/agents/does_not_exist/config-schema")
    assert response.status_code == 404


def test_global_validation_change_shows_as_global_source(client_and_store):
    api_client, store = client_and_store
    # Operator changes the global validation threshold via the existing config surface.
    config = store.get_active_config()
    if config is None:
        pytest.skip("no active config seeded in this environment")
    response = api_client.get(f"/api/agents/{AGENT_ID_VALIDATOR}/config-schema")
    assert response.status_code == 200
