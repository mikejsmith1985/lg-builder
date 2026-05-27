"""
Tests for the admin console FastAPI REST API (admin_console_api.py).

Each test gets an isolated temporary SQLite database via pytest fixture so that
tests never interfere with each other or with the production admin.sqlite3 file.
"""

from __future__ import annotations

import os
import tempfile

import pytest
from fastapi.testclient import TestClient

from admin_console_models import WorkflowRuleSetDefinition, WorkflowStopEvent
from admin_console_store import AdminConsoleStore


# ── Fixtures ───────────────────────────────────────────────────────────────────


@pytest.fixture
def test_client_and_store():
    """
    Provide an isolated FastAPI TestClient wired to a per-test temporary SQLite database.

    We use a temp file (not :memory:) because the store opens a new connection per
    operation — SQLite's :memory: mode would give each connection a fresh empty database,
    breaking any test that reads data it just wrote.
    """
    with tempfile.TemporaryDirectory() as temp_directory:
        test_database_path = os.path.join(temp_directory, "test_admin.sqlite3")
        test_store = AdminConsoleStore(database_path=test_database_path)

        # Point the lifespan hook at the temp file so it never touches production data.
        os.environ["ADMIN_CONSOLE_DB_PATH"] = test_database_path

        from admin_console_api import _get_console_store, app

        # Save and restore dependency overrides so tests don't pollute each other.
        original_overrides = dict(app.dependency_overrides)
        app.dependency_overrides[_get_console_store] = lambda: test_store

        with TestClient(app) as api_client:
            yield api_client, test_store

        app.dependency_overrides.clear()
        app.dependency_overrides.update(original_overrides)
        del os.environ["ADMIN_CONSOLE_DB_PATH"]


# ── Payload builder helpers ────────────────────────────────────────────────────


def _build_workflow_payload(workflow_name: str = "test-workflow") -> dict:
    """Build a valid workflow creation request payload with a default rule set."""
    return {
        "workflow_name": workflow_name,
        "description": "A workflow used during automated testing.",
        "is_active": True,
        "rule_set": WorkflowRuleSetDefinition.from_default_poc_behavior().to_dict(),
        "watchers": [],
        "notification_routes": [],
    }


def _build_watcher_payload(watcher_name: str = "test-watcher") -> dict:
    """Build a valid watcher creation request payload."""
    return {
        "watcher_name": watcher_name,
        "source_system": "TestSystem",
        "trigger_mode": "polling",
        "trigger_query": "active=true",
        "is_enabled": True,
        "poll_interval_seconds": 15.0,
        "metadata": {},
    }


def _build_route_payload(route_name: str = "test-route") -> dict:
    """Build a valid notification route creation request payload."""
    return {
        "route_name": route_name,
        "channel_type": "discord_webhook",
        "destination": "https://discord.example.invalid/webhook",
        "is_enabled": True,
        "metadata": {},
    }


def _seed_pending_stop_event(store: AdminConsoleStore, workflow_name: str = "default") -> WorkflowStopEvent:
    """Insert a pending stop event directly into the store, bypassing the API."""
    stop_event = WorkflowStopEvent(
        workflow_name=workflow_name,
        stop_reason="awaiting_review",
        stop_summary="Paused for human review during testing.",
    )
    store.record_stop_event(stop_event)
    return stop_event


# ── Workflow endpoint tests ────────────────────────────────────────────────────


def test_list_workflows_returns_empty_list_initially(test_client_and_store):
    """GIVEN an empty store WHEN listing workflows THEN an empty array is returned."""
    api_client, _ = test_client_and_store
    response = api_client.get("/api/workflows")
    assert response.status_code == 200
    assert response.json() == []


def test_create_workflow_returns_201_and_stores_workflow(test_client_and_store):
    """GIVEN a valid payload WHEN creating a workflow THEN it is persisted and returned."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/workflows", json=_build_workflow_payload())
    assert response.status_code == 201
    created_workflow = response.json()
    assert created_workflow["workflow_name"] == "test-workflow"
    assert created_workflow["version"] == 1
    assert created_workflow["is_active"] is True


def test_create_workflow_is_visible_in_subsequent_list_call(test_client_and_store):
    """GIVEN a created workflow WHEN listing workflows THEN the new workflow appears."""
    api_client, _ = test_client_and_store
    api_client.post("/api/workflows", json=_build_workflow_payload("listed-workflow"))
    list_response = api_client.get("/api/workflows")
    workflow_names = [workflow["workflow_name"] for workflow in list_response.json()]
    assert "listed-workflow" in workflow_names


def test_create_workflow_with_duplicate_name_returns_400(test_client_and_store):
    """GIVEN an existing workflow WHEN creating another with the same name THEN 400 is returned."""
    api_client, _ = test_client_and_store
    api_client.post("/api/workflows", json=_build_workflow_payload())
    duplicate_response = api_client.post("/api/workflows", json=_build_workflow_payload())
    assert duplicate_response.status_code == 400
    assert "already exists" in duplicate_response.json()["detail"]


def test_create_workflow_with_missing_workflow_name_returns_422(test_client_and_store):
    """GIVEN a payload missing workflow_name WHEN creating a workflow THEN 422 is returned."""
    api_client, _ = test_client_and_store
    invalid_payload = {key: value for key, value in _build_workflow_payload().items() if key != "workflow_name"}
    response = api_client.post("/api/workflows", json=invalid_payload)
    assert response.status_code == 422


def test_create_workflow_with_missing_rule_set_returns_422(test_client_and_store):
    """GIVEN a payload missing rule_set WHEN creating a workflow THEN 422 is returned."""
    api_client, _ = test_client_and_store
    invalid_payload = {key: value for key, value in _build_workflow_payload().items() if key != "rule_set"}
    response = api_client.post("/api/workflows", json=invalid_payload)
    assert response.status_code == 422


def test_update_workflow_returns_updated_description(test_client_and_store):
    """GIVEN an existing workflow WHEN updating it THEN the new description is returned."""
    api_client, _ = test_client_and_store
    api_client.post("/api/workflows", json=_build_workflow_payload())
    updated_payload = _build_workflow_payload()
    updated_payload["description"] = "Updated description for testing."
    response = api_client.put("/api/workflows/test-workflow", json=updated_payload)
    assert response.status_code == 200
    assert response.json()["description"] == "Updated description for testing."


def test_update_workflow_increments_version_number(test_client_and_store):
    """GIVEN an existing workflow WHEN updating it THEN the version number is incremented."""
    api_client, _ = test_client_and_store
    api_client.post("/api/workflows", json=_build_workflow_payload())
    update_response = api_client.put("/api/workflows/test-workflow", json=_build_workflow_payload())
    assert update_response.status_code == 200
    assert update_response.json()["version"] == 2


def test_update_nonexistent_workflow_returns_404(test_client_and_store):
    """GIVEN no matching workflow WHEN updating THEN 404 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.put("/api/workflows/does-not-exist", json=_build_workflow_payload())
    assert response.status_code == 404


def test_delete_workflow_returns_204_on_success(test_client_and_store):
    """GIVEN an existing workflow WHEN deleting it THEN 204 is returned."""
    api_client, _ = test_client_and_store
    api_client.post("/api/workflows", json=_build_workflow_payload())
    response = api_client.delete("/api/workflows/test-workflow")
    assert response.status_code == 204


def test_delete_workflow_removes_it_from_listing(test_client_and_store):
    """GIVEN a deleted workflow WHEN listing workflows THEN it no longer appears."""
    api_client, _ = test_client_and_store
    api_client.post("/api/workflows", json=_build_workflow_payload())
    api_client.delete("/api/workflows/test-workflow")
    list_response = api_client.get("/api/workflows")
    workflow_names = [workflow["workflow_name"] for workflow in list_response.json()]
    assert "test-workflow" not in workflow_names


def test_delete_nonexistent_workflow_returns_404(test_client_and_store):
    """GIVEN no matching workflow WHEN deleting THEN 404 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.delete("/api/workflows/does-not-exist")
    assert response.status_code == 404


# ── Watcher endpoint tests ─────────────────────────────────────────────────────


def test_list_watchers_returns_empty_list_initially(test_client_and_store):
    """GIVEN an empty store WHEN listing watchers THEN an empty array is returned."""
    api_client, _ = test_client_and_store
    response = api_client.get("/api/watchers")
    assert response.status_code == 200
    assert response.json() == []


def test_create_watcher_returns_201_and_stores_watcher(test_client_and_store):
    """GIVEN a valid watcher payload WHEN creating a watcher THEN it is persisted and returned."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/watchers", json=_build_watcher_payload())
    assert response.status_code == 201
    created_watcher = response.json()
    assert created_watcher["watcher_name"] == "test-watcher"
    assert created_watcher["source_system"] == "TestSystem"
    assert created_watcher["is_enabled"] is True


def test_create_watcher_with_missing_required_fields_returns_422(test_client_and_store):
    """GIVEN a payload missing required watcher fields WHEN creating THEN 422 is returned."""
    api_client, _ = test_client_and_store
    # source_system, trigger_mode, and trigger_query are all required
    incomplete_payload = {"watcher_name": "incomplete-watcher"}
    response = api_client.post("/api/watchers", json=incomplete_payload)
    assert response.status_code == 422


def test_delete_watcher_returns_204_on_success(test_client_and_store):
    """GIVEN an existing watcher WHEN deleting it THEN 204 is returned."""
    api_client, _ = test_client_and_store
    api_client.post("/api/watchers", json=_build_watcher_payload())
    response = api_client.delete("/api/watchers/test-watcher")
    assert response.status_code == 204


def test_delete_nonexistent_watcher_returns_404(test_client_and_store):
    """GIVEN no matching watcher WHEN deleting THEN 404 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.delete("/api/watchers/does-not-exist")
    assert response.status_code == 404


# ── Notification route endpoint tests ─────────────────────────────────────────


def test_list_routes_returns_empty_list_initially(test_client_and_store):
    """GIVEN an empty store WHEN listing routes THEN an empty array is returned."""
    api_client, _ = test_client_and_store
    response = api_client.get("/api/routes")
    assert response.status_code == 200
    assert response.json() == []


def test_create_route_returns_201_and_stores_route(test_client_and_store):
    """GIVEN a valid route payload WHEN creating a route THEN it is persisted and returned."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/routes", json=_build_route_payload())
    assert response.status_code == 201
    created_route = response.json()
    assert created_route["route_name"] == "test-route"
    assert created_route["channel_type"] == "discord_webhook"


def test_create_route_with_missing_destination_returns_422(test_client_and_store):
    """GIVEN a payload missing the destination field WHEN creating a route THEN 422 is returned."""
    api_client, _ = test_client_and_store
    invalid_payload = {key: value for key, value in _build_route_payload().items() if key != "destination"}
    response = api_client.post("/api/routes", json=invalid_payload)
    assert response.status_code == 422


def test_delete_route_returns_204_on_success(test_client_and_store):
    """GIVEN an existing route WHEN deleting it THEN 204 is returned."""
    api_client, _ = test_client_and_store
    api_client.post("/api/routes", json=_build_route_payload())
    response = api_client.delete("/api/routes/test-route")
    assert response.status_code == 204


def test_delete_nonexistent_route_returns_404(test_client_and_store):
    """GIVEN no matching route WHEN deleting THEN 404 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.delete("/api/routes/does-not-exist")
    assert response.status_code == 404


# ── Stop event endpoint tests ──────────────────────────────────────────────────


def test_list_stops_returns_empty_list_initially(test_client_and_store):
    """GIVEN an empty store WHEN listing stop events THEN an empty array is returned."""
    api_client, _ = test_client_and_store
    response = api_client.get("/api/stops")
    assert response.status_code == 200
    assert response.json() == []


def test_list_stops_with_pending_filter_returns_only_unresolved_events(test_client_and_store):
    """GIVEN pending and resolved events WHEN filtering by pending THEN only pending are returned."""
    api_client, store = test_client_and_store
    pending_event = _seed_pending_stop_event(store, "workflow-a")
    resolved_event = _seed_pending_stop_event(store, "workflow-b")
    store.resolve_stop_event(resolved_event.stop_event_id)

    response = api_client.get("/api/stops", params={"status": "pending"})
    assert response.status_code == 200
    returned_ids = {event["stop_event_id"] for event in response.json()}
    assert pending_event.stop_event_id in returned_ids
    assert resolved_event.stop_event_id not in returned_ids


def test_list_stops_with_resolved_filter_returns_only_resolved_events(test_client_and_store):
    """GIVEN pending and resolved events WHEN filtering by resolved THEN only resolved are returned."""
    api_client, store = test_client_and_store
    pending_event = _seed_pending_stop_event(store, "workflow-a")
    resolved_event = _seed_pending_stop_event(store, "workflow-b")
    store.resolve_stop_event(resolved_event.stop_event_id)

    response = api_client.get("/api/stops", params={"status": "resolved"})
    assert response.status_code == 200
    returned_ids = {event["stop_event_id"] for event in response.json()}
    assert resolved_event.stop_event_id in returned_ids
    assert pending_event.stop_event_id not in returned_ids


def test_list_stops_with_invalid_filter_returns_400(test_client_and_store):
    """GIVEN an unrecognised status value WHEN filtering THEN 400 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.get("/api/stops", params={"status": "unknown"})
    assert response.status_code == 400


def test_approve_stop_event_marks_event_as_resolved(test_client_and_store):
    """GIVEN a pending stop event WHEN approving it THEN the returned status is 'resolved'."""
    api_client, store = test_client_and_store
    stop_event = _seed_pending_stop_event(store)
    payload = {"responder_id": "operator-1", "notes": "Looks good, proceeding."}
    response = api_client.post(f"/api/stops/{stop_event.stop_event_id}/approve", json=payload)
    assert response.status_code == 200
    assert response.json()["status"] == "resolved"
    assert response.json()["requires_response"] is False


def test_approve_nonexistent_stop_event_returns_404(test_client_and_store):
    """GIVEN no matching stop event WHEN approving THEN 404 is returned."""
    api_client, _ = test_client_and_store
    payload = {"responder_id": "operator-1", "notes": ""}
    response = api_client.post("/api/stops/stop_doesnotexist/approve", json=payload)
    assert response.status_code == 404


def test_reject_stop_event_marks_event_as_resolved(test_client_and_store):
    """GIVEN a pending stop event WHEN rejecting it THEN the returned status is 'resolved'."""
    api_client, store = test_client_and_store
    stop_event = _seed_pending_stop_event(store)
    payload = {"responder_id": "operator-1", "notes": "Scope not ready, blocking."}
    response = api_client.post(f"/api/stops/{stop_event.stop_event_id}/reject", json=payload)
    assert response.status_code == 200
    assert response.json()["status"] == "resolved"
    assert response.json()["requires_response"] is False


def test_reject_already_resolved_stop_event_returns_400(test_client_and_store):
    """GIVEN an already-resolved stop event WHEN rejecting again THEN 400 is returned."""
    api_client, store = test_client_and_store
    stop_event = _seed_pending_stop_event(store)
    approval_payload = {"responder_id": "operator-1", "notes": "First approval."}
    api_client.post(f"/api/stops/{stop_event.stop_event_id}/approve", json=approval_payload)

    reject_payload = {"responder_id": "operator-2", "notes": "Attempted second action."}
    second_response = api_client.post(f"/api/stops/{stop_event.stop_event_id}/reject", json=reject_payload)
    assert second_response.status_code == 400
    assert "already been resolved" in second_response.json()["detail"]


# ── Status endpoint tests ──────────────────────────────────────────────────────


def test_status_endpoint_returns_correct_counts(test_client_and_store):
    """GIVEN mixed data in the store WHEN fetching status THEN counts reflect reality."""
    api_client, store = test_client_and_store
    api_client.post("/api/workflows", json=_build_workflow_payload("wf-1"))
    api_client.post("/api/workflows", json=_build_workflow_payload("wf-2"))
    api_client.post("/api/watchers", json=_build_watcher_payload("watcher-1"))
    api_client.post("/api/routes", json=_build_route_payload("route-1"))
    _seed_pending_stop_event(store)

    response = api_client.get("/api/status")
    assert response.status_code == 200
    status_data = response.json()
    assert status_data["total_workflows_count"] == 2
    assert status_data["active_watchers_count"] == 1
    assert status_data["total_routes_count"] == 1
    assert status_data["pending_stop_events_count"] == 1


def test_status_endpoint_reflects_resolved_stop_events(test_client_and_store):
    """GIVEN a resolved stop event WHEN fetching status THEN pending count is zero."""
    api_client, store = test_client_and_store
    stop_event = _seed_pending_stop_event(store)
    store.resolve_stop_event(stop_event.stop_event_id)

    response = api_client.get("/api/status")
    assert response.status_code == 200
    assert response.json()["pending_stop_events_count"] == 0
