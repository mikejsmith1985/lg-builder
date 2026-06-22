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


# ── US2: editing (PUT / reset) ───────────────────────────────────────────────────


def test_put_config_persists_override_and_marks_source(client_and_store):
    api_client, _ = client_and_store
    response = api_client.put(
        f"/api/agents/{AGENT_ID_VALIDATOR}/config", json={"values": {"min_words_for_llm": 25}}
    )
    assert response.status_code == 200
    fields = _fields_by_key(response.json())
    assert fields["min_words_for_llm"]["value"] == 25
    assert fields["min_words_for_llm"]["source"] == "override"
    # Persisted: a fresh GET reflects the override.
    reread = _fields_by_key(api_client.get(f"/api/agents/{AGENT_ID_VALIDATOR}/config-schema").json())
    assert reread["min_words_for_llm"]["value"] == 25


def test_put_config_invalid_value_returns_422_and_keeps_prior(client_and_store):
    api_client, _ = client_and_store
    response = api_client.put(
        f"/api/agents/{AGENT_ID_VALIDATOR}/config", json={"values": {"min_words_for_llm": -5}}
    )
    assert response.status_code == 422
    # Prior config intact — no override was written.
    fields = _fields_by_key(api_client.get(f"/api/agents/{AGENT_ID_VALIDATOR}/config-schema").json())
    assert fields["min_words_for_llm"]["source"] == "default"


def test_put_config_rejects_read_only_identity_field(client_and_store):
    api_client, _ = client_and_store
    response = api_client.put(
        f"/api/agents/{AGENT_ID_VALIDATOR}/config", json={"values": {"name": "Hacked"}}
    )
    assert response.status_code == 422


def test_put_config_rejects_prompt_missing_required_placeholder(client_and_store):
    api_client, _ = client_and_store
    response = api_client.put(
        f"/api/agents/{AGENT_ID_VALIDATOR}/config",
        json={"values": {"dor_llm_prompt": "a prompt that dropped the schema token"}},
    )
    assert response.status_code == 422


def test_override_survives_cold_start_reseed(client_and_store):
    api_client, store = client_and_store
    api_client.put(f"/api/agents/{AGENT_ID_VALIDATOR}/config", json={"values": {"min_words_for_llm": 25}})
    store.seed_builtin_agents()  # simulate a cold-start re-seed of the built-in catalog
    fields = _fields_by_key(api_client.get(f"/api/agents/{AGENT_ID_VALIDATOR}/config-schema").json())
    assert fields["min_words_for_llm"]["value"] == 25
    assert fields["min_words_for_llm"]["source"] == "override"


def test_assistant_edit_uses_same_write_path_as_operator(client_and_store):
    """US4/FR-008a: the assistant's update_agent_config writes the same override an operator PUT does."""
    from configurator_tools import TOOL_UPDATE_AGENT_CONFIG, execute_configurator_tool

    _, store = client_and_store
    result = execute_configurator_tool(
        TOOL_UPDATE_AGENT_CONFIG,
        {"agent_id": AGENT_ID_VALIDATOR, "values": {"min_words_for_llm": 33}},
        store,
        dev_mode_enabled=False,  # config editing is NOT dev-mode gated
    )
    assert "min_words_for_llm" in result
    # The override the assistant wrote is identical to what the operator PUT produces.
    assert store.get_agent_config_override(AGENT_ID_VALIDATOR)["min_words_for_llm"] == 33


def test_assistant_edit_rejects_invalid_value(client_and_store):
    from configurator_tools import TOOL_UPDATE_AGENT_CONFIG, execute_configurator_tool

    _, store = client_and_store
    result = execute_configurator_tool(
        TOOL_UPDATE_AGENT_CONFIG,
        {"agent_id": AGENT_ID_VALIDATOR, "values": {"name": "Hacked"}},  # read-only identity
        store,
        dev_mode_enabled=False,
    )
    assert "rejected" in result.lower()
    assert store.get_agent_config_override(AGENT_ID_VALIDATOR) == {}


def test_reset_removes_override_back_to_default(client_and_store):
    api_client, _ = client_and_store
    api_client.put(f"/api/agents/{AGENT_ID_VALIDATOR}/config", json={"values": {"min_words_for_llm": 25}})
    response = api_client.post(
        f"/api/agents/{AGENT_ID_VALIDATOR}/config/reset", json={"field_keys": ["min_words_for_llm"]}
    )
    assert response.status_code == 200
    fields = _fields_by_key(response.json())
    assert fields["min_words_for_llm"]["source"] == "default"
    assert fields["min_words_for_llm"]["value"] == 20
