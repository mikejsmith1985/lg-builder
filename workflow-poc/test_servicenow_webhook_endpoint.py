"""
Endpoint tests for POST /api/webhooks/servicenow — the ServiceNow push trigger route (Phase 1b).

Thin HTTP glue over the unit-tested core in test_servicenow_webhook.py: this verifies the route
reads the raw body + signature header, pulls the webhook_secret from the active config, dispatches to
the (here mocked) in-process intake trigger, and maps the status to the right HTTP code. The real
orchestrator-backed trigger is mocked so no LLM / ServiceNow / checkpointer is needed.
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json
import os
import tempfile

import pytest
from fastapi.testclient import TestClient

from admin_console_store import AdminConsoleStore

_SECRET = "endpoint-test-secret"


def _sign(body: bytes) -> str:
    return hmac.new(_SECRET.encode(), body, hashlib.sha256).hexdigest()


@pytest.fixture
def client_with_secret(monkeypatch):
    """TestClient on a temp store whose active config has the ServiceNow webhook_secret set."""
    with tempfile.TemporaryDirectory() as temp_directory:
        db_path = os.path.join(temp_directory, "test_admin.sqlite3")
        store = AdminConsoleStore(database_path=db_path)
        os.environ["ADMIN_CONSOLE_DB_PATH"] = db_path

        import admin_console_api as api
        from admin_console_api import _get_console_store, _get_or_create_default_full_config, app

        # Set the webhook secret on the active config (default config may have no ServiceNow block).
        from admin_console_models import ServiceNowConnectionConfig

        base_config = _get_or_create_default_full_config(store)
        existing_sn = base_config.servicenow
        if existing_sn is None:
            new_sn = ServiceNowConnectionConfig(
                instance_url="https://example.service-now.com",
                username="admin",
                password="pw",
                webhook_secret=_SECRET,
            )
        else:
            new_sn = dataclasses.replace(existing_sn, webhook_secret=_SECRET)
        store.upsert_full_config(dataclasses.replace(base_config, servicenow=new_sn))

        # Mock the in-process trigger so no orchestrator/LLM/ServiceNow is built.
        import servicenow_push_trigger as trigger_mod

        async def _fake_trigger(ticket_id: str):
            return {"run_id": f"run_{ticket_id}", "interrupted": True, "route": "waiting_po_input"}

        monkeypatch.setattr(trigger_mod, "start_intake_for_ticket", _fake_trigger)
        monkeypatch.setattr(trigger_mod, "ticket_has_active_run", lambda tid: tid == "INC_DUP")

        original = dict(app.dependency_overrides)
        app.dependency_overrides[_get_console_store] = lambda: store
        with TestClient(app) as client:
            yield client
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)
        del os.environ["ADMIN_CONSOLE_DB_PATH"]


def _post(client, payload: dict, *, sign: bool = True):
    body = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json"}
    if sign:
        headers["X-DBAI-Signature"] = _sign(body)
    return client.post("/api/webhooks/servicenow", content=body, headers=headers)


def test_valid_push_starts_intake_202(client_with_secret):
    resp = _post(client_with_secret, {"number": "INC0010099", "short_description": "x"})
    assert resp.status_code == 202
    data = resp.json()
    assert data["status"] == "accepted"
    assert data["ticket_id"] == "INC0010099"
    assert data["result"]["run_id"] == "run_INC0010099"


def test_bad_signature_401(client_with_secret):
    body = json.dumps({"number": "INC1"}).encode()
    resp = client_with_secret.post(
        "/api/webhooks/servicenow", content=body, headers={"X-DBAI-Signature": "deadbeef"}
    )
    assert resp.status_code == 401
    assert resp.json()["status"] == "unauthorized"


def test_missing_identifier_ignored_200(client_with_secret):
    resp = _post(client_with_secret, {"short_description": "no id here"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "ignored"


def test_duplicate_ticket_idempotent_200(client_with_secret):
    resp = _post(client_with_secret, {"number": "INC_DUP"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "duplicate"


def test_no_secret_configured_returns_503(monkeypatch):
    with tempfile.TemporaryDirectory() as temp_directory:
        db_path = os.path.join(temp_directory, "t.sqlite3")
        store = AdminConsoleStore(database_path=db_path)
        os.environ["ADMIN_CONSOLE_DB_PATH"] = db_path
        from admin_console_api import _get_console_store, app

        original = dict(app.dependency_overrides)
        app.dependency_overrides[_get_console_store] = lambda: store
        with TestClient(app) as client:
            body = json.dumps({"number": "INC1"}).encode()
            resp = client.post(
                "/api/webhooks/servicenow", content=body, headers={"X-DBAI-Signature": _sign(body)}
            )
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)
        del os.environ["ADMIN_CONSOLE_DB_PATH"]
    assert resp.status_code == 503
    assert resp.json()["status"] == "not_configured"
