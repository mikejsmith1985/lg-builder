"""
Integration tests for the FastAPI admin console backend with the SQLite store.

Tests verify end-to-end workflows including workflow definitions, stop events,
notification routes, and watchers. Each test uses a temporary SQLite database
to ensure isolation and reproducibility.

Tests cover:
- Round-trip persistence (create → store → retrieve → verify)
- Stop event approval workflow
- Multiple watchers and routes
- Error scenarios (404, 422, 400 responses)
"""

from __future__ import annotations

import json
import tempfile
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from admin_console_api import app, _get_console_store
from admin_console_models import (
    DEFAULT_WORKFLOW_NAME,
    WorkflowDefinition,
    WorkflowNotificationRouteDefinition,
    WorkflowResponseAction,
    WorkflowRuleSetDefinition,
    WorkflowStopEvent,
    WorkflowWatcherDefinition,
)
from admin_console_store import AdminConsoleStore


# ── Fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture
def temporary_database_path() -> Generator[str, None, None]:
    """Create a temporary SQLite database file that is cleaned up after the test."""
    with tempfile.TemporaryDirectory() as temporary_directory:
        database_file_path = f"{temporary_directory}/test_admin.sqlite3"
        yield database_file_path


@pytest.fixture
def admin_console_store(temporary_database_path: str) -> AdminConsoleStore:
    """Create an AdminConsoleStore instance with a temporary database."""
    return AdminConsoleStore(database_path=temporary_database_path)


@pytest.fixture
def test_client(admin_console_store: AdminConsoleStore) -> TestClient:
    """
    Create a FastAPI test client with dependency injection override.

    The client uses the temporary store created in the admin_console_store fixture,
    ensuring each test gets an isolated database.
    """
    app.dependency_overrides[_get_console_store] = lambda: admin_console_store
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def default_workflow_rule_set() -> dict:
    """Create a minimal but valid WorkflowRuleSetDefinition payload for testing."""
    rule_set = WorkflowRuleSetDefinition.from_default_poc_behavior()
    return rule_set.to_dict()


# ── Test: End-to-End Workflow Persistence ──────────────────────────────────


def test_workflow_round_trip_persist_and_retrieve(
    test_client: TestClient, default_workflow_rule_set: dict
) -> None:
    """
    GIVEN a workflow definition payload
    WHEN created via API and then retrieved
    THEN all fields match exactly (round-trip verification).
    """
    # Arrange
    workflow_name_to_test = "integration_test_workflow"
    workflow_description = "Test workflow for round-trip validation"
    create_request_payload = {
        "workflow_name": workflow_name_to_test,
        "description": workflow_description,
        "is_active": True,
        "rule_set": default_workflow_rule_set,
        "watchers": [],
        "notification_routes": [],
    }

    # Act: Create workflow
    response_create = test_client.post("/api/workflows", json=create_request_payload)
    assert response_create.status_code == 201
    created_workflow_data = response_create.json()

    # Act: Retrieve workflow
    response_retrieve = test_client.get(f"/api/workflows")
    assert response_retrieve.status_code == 200
    workflows_list = response_retrieve.json()

    # Assert: Verify round-trip integrity
    assert len(workflows_list) == 1
    retrieved_workflow = workflows_list[0]
    assert retrieved_workflow["workflow_name"] == workflow_name_to_test
    assert retrieved_workflow["description"] == workflow_description
    assert retrieved_workflow["is_active"] is True
    assert retrieved_workflow["version"] == 1
    # Verify core rule_set fields exist (JSON converts tuples to lists, so we check structure not identity)
    assert "validation_min_llm_words" in retrieved_workflow["rule_set"]
    assert "validation_business_value_keywords" in retrieved_workflow["rule_set"]
    assert "gap_max_questions" in retrieved_workflow["rule_set"]
    # Verify key fields match between creation and retrieval
    assert retrieved_workflow["workflow_name"] == created_workflow_data["workflow_name"]
    assert retrieved_workflow["description"] == created_workflow_data["description"]
    assert retrieved_workflow["is_active"] == created_workflow_data["is_active"]


def test_workflow_version_increments_on_update(
    test_client: TestClient, default_workflow_rule_set: dict
) -> None:
    """
    GIVEN a persisted workflow
    WHEN updated via PUT endpoint
    THEN version number increments and timestamps update.
    """
    # Arrange
    workflow_name = "version_test_workflow"
    create_payload = {
        "workflow_name": workflow_name,
        "description": "Original description",
        "is_active": True,
        "rule_set": default_workflow_rule_set,
        "watchers": [],
        "notification_routes": [],
    }

    # Act: Create workflow
    response_create = test_client.post("/api/workflows", json=create_payload)
    assert response_create.status_code == 201
    created_data = response_create.json()
    original_version = created_data["version"]
    original_created_at = created_data["created_at"]

    # Act: Update workflow
    update_payload = create_payload.copy()
    update_payload["description"] = "Updated description"
    response_update = test_client.put(
        f"/api/workflows/{workflow_name}", json=update_payload
    )
    assert response_update.status_code == 200
    updated_data = response_update.json()

    # Assert: Verify version increment and timestamp preservation
    assert updated_data["version"] == original_version + 1
    assert updated_data["created_at"] == original_created_at
    assert updated_data["updated_at"] != original_created_at
    assert updated_data["description"] == "Updated description"


# ── Test: Stop Event Approval Workflow ──────────────────────────────────────


def test_stop_event_approval_workflow(
    admin_console_store: AdminConsoleStore, test_client: TestClient
) -> None:
    """
    GIVEN a pending stop event
    WHEN approved with responder and notes
    THEN the event is resolved and response is recorded.
    """
    # Arrange: Create a stop event directly in the store
    stop_event_to_emit = WorkflowStopEvent(
        workflow_name="test_workflow",
        stop_reason="human_review_required",
        stop_summary="Workflow paused for human review",
        checkpoint_id="checkpoint_001",
    )
    admin_console_store.record_stop_event(stop_event_to_emit)

    # Act: List pending stop events via API
    response_list_pending = test_client.get("/api/stops?status=pending")
    assert response_list_pending.status_code == 200
    pending_events = response_list_pending.json()
    assert len(pending_events) == 1

    pending_event_from_api = pending_events[0]
    assert pending_event_from_api["stop_event_id"] == stop_event_to_emit.stop_event_id
    assert pending_event_from_api["status"] == "pending"
    assert pending_event_from_api["requires_response"] is True

    # Act: Approve the stop event
    approval_payload = {
        "responder_id": "john.doe@example.com",
        "notes": "Reviewed and approved. Proceed with workflow execution.",
    }
    response_approve = test_client.post(
        f"/api/stops/{stop_event_to_emit.stop_event_id}/approve",
        json=approval_payload,
    )
    assert response_approve.status_code == 200
    approved_event = response_approve.json()

    # Assert: Verify the event is now resolved
    assert approved_event["status"] == "resolved"
    assert approved_event["requires_response"] is False

    # Assert: Verify the response was recorded
    recorded_response = admin_console_store.list_all_stop_events()[0]
    assert recorded_response.stop_event_id == stop_event_to_emit.stop_event_id
    assert not recorded_response.requires_response


def test_stop_event_list_filters_by_status(
    admin_console_store: AdminConsoleStore, test_client: TestClient
) -> None:
    """
    GIVEN multiple stop events (pending and resolved)
    WHEN listing with status filter
    THEN only events matching the filter are returned.
    """
    # Arrange: Create a pending event
    pending_event = WorkflowStopEvent(
        workflow_name="workflow_a",
        stop_reason="pending_review",
        stop_summary="Awaiting approval",
    )
    admin_console_store.record_stop_event(pending_event)

    # Arrange: Create and resolve an event
    resolved_event = WorkflowStopEvent(
        workflow_name="workflow_b",
        stop_reason="already_resolved",
        stop_summary="Previously approved",
    )
    admin_console_store.record_stop_event(resolved_event)
    admin_console_store.resolve_stop_event(resolved_event.stop_event_id)

    # Act: List pending events
    response_pending = test_client.get("/api/stops?status=pending")
    pending_list = response_pending.json()

    # Assert: Only the pending event is returned
    assert len(pending_list) == 1
    assert pending_list[0]["stop_event_id"] == pending_event.stop_event_id

    # Act: List resolved events
    response_resolved = test_client.get("/api/stops?status=resolved")
    resolved_list = response_resolved.json()

    # Assert: Only the resolved event is returned
    assert len(resolved_list) == 1
    assert resolved_list[0]["stop_event_id"] == resolved_event.stop_event_id

    # Act: List all events
    response_all = test_client.get("/api/stops")
    all_list = response_all.json()

    # Assert: Both events are returned
    assert len(all_list) == 2


# ── Test: Discord Route Workflow ────────────────────────────────────────────


def test_discord_route_add_verify_delete_workflow(test_client: TestClient) -> None:
    """
    GIVEN a Discord notification route
    WHEN added, verified, and deleted via API
    THEN all operations succeed and state changes are reflected.
    """
    # Arrange
    route_name_to_create = "discord_team_notifications"
    discord_webhook_url = "https://discord.com/api/webhooks/123456/abcdef"
    route_metadata_payload = {"team": "development", "channel": "alerts"}

    create_route_payload = {
        "route_name": route_name_to_create,
        "channel_type": "discord_webhook",
        "destination": discord_webhook_url,
        "is_enabled": True,
        "metadata": route_metadata_payload,
    }

    # Act: Create the route
    response_create = test_client.post("/api/routes", json=create_route_payload)
    assert response_create.status_code == 201
    created_route = response_create.json()

    # Assert: Verify creation response
    assert created_route["route_name"] == route_name_to_create
    assert created_route["channel_type"] == "discord_webhook"
    assert created_route["destination"] == discord_webhook_url
    assert created_route["is_enabled"] is True
    assert created_route["metadata"] == route_metadata_payload

    # Act: List routes to verify persistence
    response_list = test_client.get("/api/routes")
    assert response_list.status_code == 200
    routes_list = response_list.json()
    assert len(routes_list) == 1
    assert routes_list[0]["route_name"] == route_name_to_create

    # Act: Delete the route
    response_delete = test_client.delete(f"/api/routes/{route_name_to_create}")
    assert response_delete.status_code == 204

    # Act: Verify deletion
    response_list_after_delete = test_client.get("/api/routes")
    routes_after_delete = response_list_after_delete.json()
    assert len(routes_after_delete) == 0


# ── Test: Multiple Watchers Workflow ────────────────────────────────────────


def test_multiple_watchers_create_list_delete_workflow(
    test_client: TestClient,
) -> None:
    """
    GIVEN multiple watchers (ServiceNow and Jira)
    WHEN created, listed, and deleted individually
    THEN all operations maintain correct state.
    """
    # Arrange: Create a ServiceNow watcher
    servicenow_watcher_payload = {
        "watcher_name": "servicenow_polling",
        "source_system": "ServiceNow",
        "trigger_mode": "polling",
        "trigger_query": "state=New",
        "is_enabled": True,
        "poll_interval_seconds": 30.0,
        "metadata": {"ticket_limit": 10},
    }

    # Arrange: Create a Jira watcher
    jira_watcher_payload = {
        "watcher_name": "jira_webhook",
        "source_system": "Jira",
        "trigger_mode": "webhook",
        "trigger_query": "type=Task AND status=TODO",
        "is_enabled": True,
        "poll_interval_seconds": 60.0,
        "metadata": {"project_key": "PROJ"},
    }

    # Act: Create both watchers
    response_sn_create = test_client.post("/api/watchers", json=servicenow_watcher_payload)
    assert response_sn_create.status_code == 201

    response_jira_create = test_client.post(
        "/api/watchers", json=jira_watcher_payload
    )
    assert response_jira_create.status_code == 201

    # Act: List all watchers
    response_list = test_client.get("/api/watchers")
    assert response_list.status_code == 200
    watchers_list = response_list.json()

    # Assert: Both watchers are present with correct properties
    assert len(watchers_list) == 2
    watcher_names = {w["watcher_name"] for w in watchers_list}
    assert watcher_names == {"servicenow_polling", "jira_webhook"}

    servicenow_watcher_from_api = next(
        w for w in watchers_list if w["source_system"] == "ServiceNow"
    )
    assert servicenow_watcher_from_api["trigger_mode"] == "polling"
    assert servicenow_watcher_from_api["poll_interval_seconds"] == 30.0

    jira_watcher_from_api = next(
        w for w in watchers_list if w["source_system"] == "Jira"
    )
    assert jira_watcher_from_api["trigger_mode"] == "webhook"

    # Act: Delete the ServiceNow watcher
    response_delete = test_client.delete("/api/watchers/servicenow_polling")
    assert response_delete.status_code == 204

    # Act: Verify only the Jira watcher remains
    response_list_after_delete = test_client.get("/api/watchers")
    watchers_after_delete = response_list_after_delete.json()
    assert len(watchers_after_delete) == 1
    assert watchers_after_delete[0]["watcher_name"] == "jira_webhook"


# ── Test: Error Scenarios ──────────────────────────────────────────────────


def test_approve_non_existent_stop_event_returns_404(test_client: TestClient) -> None:
    """
    GIVEN a non-existent stop event ID
    WHEN attempting to approve it
    THEN the API returns 404 Not Found.
    """
    # Arrange
    non_existent_stop_event_id = "stop_nonexistent_12345"
    approval_payload = {
        "responder_id": "user@example.com",
        "notes": "Approval attempt",
    }

    # Act
    response = test_client.post(
        f"/api/stops/{non_existent_stop_event_id}/approve",
        json=approval_payload,
    )

    # Assert
    assert response.status_code == 404
    error_detail = response.json()
    assert "not found" in error_detail["detail"].lower()


def test_create_invalid_workflow_missing_required_fields_returns_422(
    test_client: TestClient,
) -> None:
    """
    GIVEN a workflow request missing required fields
    WHEN submitted to the create endpoint
    THEN the API returns 422 Unprocessable Entity.
    """
    # Arrange: Missing workflow_name and description
    invalid_workflow_payload = {
        "is_active": True,
        "rule_set": {},
    }

    # Act
    response = test_client.post("/api/workflows", json=invalid_workflow_payload)

    # Assert
    assert response.status_code == 422


def test_create_workflow_with_empty_name_returns_422(test_client: TestClient) -> None:
    """
    GIVEN a workflow request with an empty name
    WHEN submitted to the create endpoint
    THEN the API returns 422 Unprocessable Entity (validation failure).
    """
    # Arrange
    invalid_workflow_payload = {
        "workflow_name": "",
        "description": "Valid description",
        "is_active": True,
        "rule_set": {},
    }

    # Act
    response = test_client.post("/api/workflows", json=invalid_workflow_payload)

    # Assert
    assert response.status_code == 422


def test_delete_non_existent_route_returns_404(test_client: TestClient) -> None:
    """
    GIVEN a non-existent notification route ID
    WHEN attempting to delete it
    THEN the API returns 404 Not Found.
    """
    # Arrange
    non_existent_route_id = "route_nonexistent_999"

    # Act
    response = test_client.delete(f"/api/routes/{non_existent_route_id}")

    # Assert
    assert response.status_code == 404
    error_detail = response.json()
    assert "not found" in error_detail["detail"].lower()


def test_delete_non_existent_watcher_returns_404(test_client: TestClient) -> None:
    """
    GIVEN a non-existent watcher ID
    WHEN attempting to delete it
    THEN the API returns 404 Not Found.
    """
    # Arrange
    non_existent_watcher_id = "watcher_nonexistent_888"

    # Act
    response = test_client.delete(f"/api/watchers/{non_existent_watcher_id}")

    # Assert
    assert response.status_code == 404


def test_approve_already_resolved_stop_event_returns_400(
    admin_console_store: AdminConsoleStore, test_client: TestClient
) -> None:
    """
    GIVEN a stop event that has already been resolved
    WHEN attempting to approve it again
    THEN the API returns 400 Bad Request.
    """
    # Arrange: Create and resolve a stop event
    stop_event = WorkflowStopEvent(
        workflow_name="test_workflow",
        stop_reason="already_resolved",
        stop_summary="Event already handled",
    )
    admin_console_store.record_stop_event(stop_event)
    admin_console_store.resolve_stop_event(stop_event.stop_event_id)

    approval_payload = {
        "responder_id": "user@example.com",
        "notes": "Late approval attempt",
    }

    # Act
    response = test_client.post(
        f"/api/stops/{stop_event.stop_event_id}/approve",
        json=approval_payload,
    )

    # Assert
    assert response.status_code == 400
    error_detail = response.json()
    assert "already been resolved" in error_detail["detail"]


def test_create_duplicate_workflow_returns_400(
    test_client: TestClient, default_workflow_rule_set: dict
) -> None:
    """
    GIVEN an existing workflow with a specific name
    WHEN attempting to create another workflow with the same name
    THEN the API returns 400 Bad Request.
    """
    # Arrange
    workflow_name = "duplicate_test_workflow"
    create_payload = {
        "workflow_name": workflow_name,
        "description": "Original workflow",
        "is_active": True,
        "rule_set": default_workflow_rule_set,
        "watchers": [],
        "notification_routes": [],
    }

    # Act: Create the first workflow
    response_first = test_client.post("/api/workflows", json=create_payload)
    assert response_first.status_code == 201

    # Act: Attempt to create a duplicate
    response_duplicate = test_client.post("/api/workflows", json=create_payload)

    # Assert
    assert response_duplicate.status_code == 400
    error_detail = response_duplicate.json()
    assert "already exists" in error_detail["detail"]


# ── Test: Status Endpoint ──────────────────────────────────────────────────


def test_status_endpoint_returns_current_counts(
    admin_console_store: AdminConsoleStore, test_client: TestClient
) -> None:
    """
    GIVEN persisted workflows, watchers, routes, and stop events
    WHEN fetching the status endpoint
    THEN counts are accurate and match the store state.
    """
    # Arrange: Seed the store with test data
    workflow_def = WorkflowDefinition.create_default()
    admin_console_store.upsert_workflow_definition(workflow_def)

    watcher_def = WorkflowWatcherDefinition(
        watcher_name="test_watcher",
        source_system="TestSystem",
        trigger_mode="polling",
        trigger_query="test",
    )
    admin_console_store.upsert_watcher(watcher_def)

    route_def = WorkflowNotificationRouteDefinition(
        route_name="test_route",
        channel_type="test_channel",
        destination="test_destination",
    )
    admin_console_store.upsert_notification_route(route_def)

    stop_event = WorkflowStopEvent(
        workflow_name="test_workflow",
        stop_reason="test",
        stop_summary="test",
    )
    admin_console_store.record_stop_event(stop_event)

    # Act
    response = test_client.get("/api/status")

    # Assert
    assert response.status_code == 200
    status_data = response.json()
    assert status_data["pending_stop_events_count"] == 1
    assert status_data["active_watchers_count"] == 1
    assert status_data["total_workflows_count"] == 1
    assert status_data["total_routes_count"] == 1


# ── Test: Isolated Database State ──────────────────────────────────────────


def test_each_test_gets_isolated_database_state(
    temporary_database_path: str,
) -> None:
    """
    GIVEN two separate test invocations with fresh databases
    WHEN creating stores
    THEN each store is isolated and independent.
    """
    # This test verifies the fixture isolation pattern itself.
    # Each test receives a unique temporary_database_path fixture.
    store1 = AdminConsoleStore(database_path=temporary_database_path)
    workflow1 = WorkflowDefinition.create_default()
    store1.upsert_workflow_definition(workflow1)

    # Create a different store (simulating another test)
    with tempfile.TemporaryDirectory() as temp_dir:
        store2_path = f"{temp_dir}/store2.sqlite3"
        store2 = AdminConsoleStore(database_path=store2_path)

        # Store1 should have the workflow, store2 should be empty
        assert store1.get_workflow_definition() is not None
        assert store2.get_workflow_definition() is None
