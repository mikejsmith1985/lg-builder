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


def test_list_stops_returns_discord_gap_payload(test_client_and_store):
    """GIVEN a stop event with Discord checkpoint data WHEN listing stops THEN the payload is preserved."""
    api_client, store = test_client_and_store
    stop_event = WorkflowStopEvent(
        workflow_name="incident-123",
        stop_reason="gap_analysis",
        stop_summary="Questions posted to Discord.",
        checkpoint_id="checkpoint-discord-1",
        payload={
            "workflow_status": "WAITING_PO_INPUT",
            "po_questions": ["What is the launch date?"],
            "po_responses": None,
            "approval_source": "discord",
        },
    )
    store.record_stop_event(stop_event)

    response = api_client.get("/api/stops")

    assert response.status_code == 200
    returned_event = next(event for event in response.json() if event["stop_event_id"] == stop_event.stop_event_id)
    assert returned_event["checkpoint_id"] == "checkpoint-discord-1"
    assert returned_event["payload"]["po_questions"] == ["What is the launch date?"]
    assert returned_event["payload"]["approval_source"] == "discord"


def test_approve_stop_event_marks_event_as_resolved(test_client_and_store):
    """GIVEN a pending stop event WHEN approving it THEN the returned status is 'resolved'."""
    api_client, store = test_client_and_store
    stop_event = _seed_pending_stop_event(store)
    payload = {"responder_id": "operator-1", "notes": "Looks good, proceeding."}
    response = api_client.post(f"/api/stops/{stop_event.stop_event_id}/approve", json=payload)
    assert response.status_code == 200
    assert response.json()["status"] == "resolved"
    assert response.json()["resolved_action"] == "approve"
    assert response.json()["resolved_at"] is not None
    assert response.json()["requires_response"] is False
    assert response.json()["payload"]["approval_status"] == "approve"
    assert response.json()["payload"]["approval_source"] == "admin_console"
    assert isinstance(response.json()["payload"].get("lifecycle_timeline"), list)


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
    assert response.json()["resolved_action"] == "reject"
    assert response.json()["resolved_at"] is not None
    assert response.json()["requires_response"] is False
    assert response.json()["payload"]["approval_status"] == "reject"
    assert response.json()["payload"]["approval_source"] == "admin_console"


def test_modify_stop_event_marks_event_as_resolved(test_client_and_store):
    """GIVEN a pending stop event WHEN marking it modified THEN the returned status is resolved with modify action."""
    api_client, store = test_client_and_store
    stop_event = _seed_pending_stop_event(store)
    payload = {"responder_id": "operator-1", "notes": "Needs revised acceptance criteria."}
    response = api_client.post(f"/api/stops/{stop_event.stop_event_id}/modify", json=payload)
    assert response.status_code == 200
    assert response.json()["status"] == "resolved"
    assert response.json()["resolved_action"] == "modify"
    assert response.json()["requires_response"] is False
    assert response.json()["payload"]["approval_status"] == "modify"
    assert response.json()["payload"]["approval_source"] == "admin_console"
    timeline_entries = response.json()["payload"].get("lifecycle_timeline") or []
    timeline_stages = [entry.get("stage") for entry in timeline_entries if isinstance(entry, dict)]
    assert "PO_RESPONDED" in timeline_stages
    assert "MODIFY" in timeline_stages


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


def test_reopen_stop_event_returns_pending_status(test_client_and_store):
    """GIVEN a resolved stop event WHEN reopening THEN the event returns to pending review."""
    api_client, store = test_client_and_store
    stop_event = _seed_pending_stop_event(store)
    approval_payload = {"responder_id": "operator-1", "notes": "Reject first."}
    api_client.post(f"/api/stops/{stop_event.stop_event_id}/reject", json=approval_payload)

    reopen_payload = {"responder_id": "operator-2", "notes": "Reopening for updated business context."}
    reopen_response = api_client.post(f"/api/stops/{stop_event.stop_event_id}/reopen", json=reopen_payload)

    assert reopen_response.status_code == 200
    assert reopen_response.json()["status"] == "pending"
    assert reopen_response.json()["requires_response"] is True
    assert reopen_response.json()["resolved_action"] is None
    assert reopen_response.json()["payload"]["approval_status"] == "pending"
    timeline_entries = reopen_response.json()["payload"].get("lifecycle_timeline") or []
    timeline_stages = [entry.get("stage") for entry in timeline_entries if isinstance(entry, dict)]
    assert "REOPENED" in timeline_stages


def test_reopen_pending_stop_event_returns_400(test_client_and_store):
    """GIVEN a pending stop event WHEN reopening THEN 400 is returned."""
    api_client, store = test_client_and_store
    stop_event = _seed_pending_stop_event(store)
    payload = {"responder_id": "operator-2", "notes": "Should not reopen pending item."}
    reopen_response = api_client.post(f"/api/stops/{stop_event.stop_event_id}/reopen", json=payload)
    assert reopen_response.status_code == 400
    assert "already pending" in reopen_response.json()["detail"]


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


# ── Full config endpoint tests ─────────────────────────────────────────────────


def _build_servicenow_payload(**overrides) -> dict:
    """Build a valid ServiceNow configuration request payload."""
    payload = {
        "instance_url": "https://test.service-now.invalid",
        "username": "svc_workflow",
        "password": "s3cr3t",
        "poll_ticket_limit": 10,
        "request_timeout_seconds": 20,
        "webhook_secret": "",
        "issue_types": [
            {
                "issue_type_name": "Incident",
                "table_name": "incident",
                "poll_query_filter": "active=true",
                "writeback_ready_comment": "DOR Met, proceed to dev",
                "writeback_ready_state": "2",
                "selected_fields": [
                    {"field_name": "short_description", "field_label": "Short Description"},
                    {"field_name": "description", "field_label": "Description"},
                ],
                "display_field_names": ["short_description"],
            }
        ],
    }
    payload.update(overrides)
    return payload


def _build_jira_payload(**overrides) -> dict:
    """Build a valid Jira configuration request payload."""
    payload = {
        "base_url": "https://test.atlassian.invalid",
        "username": "admin@example.invalid",
        "api_token": "jira-secret-token",
        "project_key": "SDLC",
        "default_issue_type": "Story",
        "default_priority": "Medium",
        "api_version": "2",
        "auto_labels": ["dbai-poc"],
    }
    payload.update(overrides)
    return payload


def _build_runner_payload(**overrides) -> dict:
    """Build a valid runner configuration request payload."""
    payload = {
        "poll_interval_seconds": 30.0,
        "human_wait_timeout_seconds": 0.0,
        "max_auto_resume_attempts": 0,
        "checkpoint_directory": ".hitl_checkpoints",
        "environment_label": "staging",
    }
    payload.update(overrides)
    return payload


def _build_validation_payload(**overrides) -> dict:
    """Build a valid validation configuration request payload."""
    payload = {
        "business_value_keywords": ["roi", "impact"],
        "user_persona_keywords": ["as a ", "stakeholder"],
        "acceptance_criteria_keywords": ["given", "when", "then"],
        "min_words_for_llm": 25,
        "max_gap_questions": 3,
    }
    payload.update(overrides)
    return payload


def _build_channel_payload(channel_name: str = "test-discord", **overrides) -> dict:
    """Build a valid notification channel request payload."""
    payload = {
        "channel_name": channel_name,
        "platform": "discord",
        "webhook_url": "https://discord.com/api/webhooks/test/test",
        "is_enabled": True,
        "notify_on_stop": True,
        "notify_on_complete": False,
        "notify_on_error": True,
    }
    payload.update(overrides)
    return payload


def _build_runtime_payload(**overrides) -> dict:
    """Build a valid runtime configuration request payload."""
    payload = {
        "is_enabled": True,
        "conversation_policy": {
            "primary_channel_platform": "discord",
            "response_sla_minutes": 60,
            "escalation_sla_minutes": 240,
            "is_auto_reject_enabled": True,
            "is_reopen_allowed": True,
            "multi_response_policy": "first_response_wins",
            "plain_language_guidance": (
                "Ask one clear question at a time in plain language and wait for the Product Owner response."
            ),
        },
        "ai_runtime": {
            "integration_mode": "mcp",
            "ai_provider": "anthropic",
            "model_name": "claude-sonnet-4.5",
            "credential_reference": "FORGE_VAULT:ANTHROPIC_API_KEY",
            "system_prompt": "Keep explanations business-friendly for Product Owners.",
            "temperature": 0.2,
        },
    }
    payload.update(overrides)
    return payload


def test_get_config_returns_default_when_no_config_exists(test_client_and_store):
    """GIVEN an empty store WHEN getting full config THEN a default config is auto-created and returned."""
    api_client, _ = test_client_and_store
    response = api_client.get("/api/config")
    assert response.status_code == 200
    config_data = response.json()
    assert config_data["config_id"] == "default"
    assert config_data["is_active"] is True
    assert config_data["servicenow"] is None
    assert config_data["jira"] is None
    assert isinstance(config_data["runner"], dict)
    assert isinstance(config_data["validation"], dict)
    assert isinstance(config_data["runtime"], dict)
    assert isinstance(config_data["workflow_blueprint"], dict)


def test_put_servicenow_config_saves_settings_and_returns_200(test_client_and_store):
    """GIVEN a valid ServiceNow payload WHEN saving THEN 200 is returned with the saved settings."""
    api_client, _ = test_client_and_store
    response = api_client.put("/api/config/servicenow", json=_build_servicenow_payload())
    assert response.status_code == 200
    saved_config = response.json()
    assert saved_config["instance_url"] == "https://test.service-now.invalid"
    assert saved_config["username"] == "svc_workflow"
    assert len(saved_config["issue_types"]) == 1
    assert saved_config["issue_types"][0]["table_name"] == "incident"


def test_put_servicenow_config_masks_password_in_response(test_client_and_store):
    """GIVEN a ServiceNow payload with a real password WHEN saving THEN the response masks it as '***'."""
    api_client, _ = test_client_and_store
    response = api_client.put(
        "/api/config/servicenow", json=_build_servicenow_payload(password="super-secret-password")
    )
    assert response.status_code == 200
    assert response.json()["password"] == "***"


def test_put_servicenow_config_masks_webhook_secret_when_set(test_client_and_store):
    """GIVEN a ServiceNow payload with a webhook_secret WHEN saving THEN the secret is masked as '***'."""
    api_client, _ = test_client_and_store
    response = api_client.put(
        "/api/config/servicenow", json=_build_servicenow_payload(webhook_secret="my-webhook-secret")
    )
    assert response.status_code == 200
    assert response.json()["webhook_secret"] == "***"


def test_put_servicenow_config_with_missing_instance_url_returns_422(test_client_and_store):
    """GIVEN a ServiceNow payload missing instance_url WHEN saving THEN 422 is returned."""
    api_client, _ = test_client_and_store
    invalid_payload = {k: v for k, v in _build_servicenow_payload().items() if k != "instance_url"}
    response = api_client.put("/api/config/servicenow", json=invalid_payload)
    assert response.status_code == 422


def test_get_config_shows_servicenow_section_after_saving(test_client_and_store):
    """GIVEN a saved ServiceNow config WHEN fetching full config THEN the servicenow section is present."""
    api_client, _ = test_client_and_store
    api_client.put("/api/config/servicenow", json=_build_servicenow_payload())
    response = api_client.get("/api/config")
    assert response.status_code == 200
    assert response.json()["servicenow"] is not None
    assert response.json()["servicenow"]["instance_url"] == "https://test.service-now.invalid"


def test_put_jira_config_saves_settings_and_returns_200(test_client_and_store):
    """GIVEN a valid Jira payload WHEN saving THEN 200 is returned with the saved settings."""
    api_client, _ = test_client_and_store
    response = api_client.put("/api/config/jira", json=_build_jira_payload())
    assert response.status_code == 200
    saved_config = response.json()
    assert saved_config["base_url"] == "https://test.atlassian.invalid"
    assert saved_config["project_key"] == "SDLC"


def test_put_jira_config_masks_api_token_in_response(test_client_and_store):
    """GIVEN a Jira payload with a real API token WHEN saving THEN the response masks it as '***'."""
    api_client, _ = test_client_and_store
    response = api_client.put(
        "/api/config/jira", json=_build_jira_payload(api_token="real-secret-jira-token")
    )
    assert response.status_code == 200
    assert response.json()["api_token"] == "***"


def test_put_jira_config_with_invalid_api_version_returns_422(test_client_and_store):
    """GIVEN a Jira payload with api_version '4' (unsupported) WHEN saving THEN 422 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.put("/api/config/jira", json=_build_jira_payload(api_version="4"))
    assert response.status_code == 422


def test_put_runner_config_saves_new_poll_interval(test_client_and_store):
    """GIVEN a runner payload with poll_interval_seconds=60 WHEN saving THEN 200 is returned with that value."""
    api_client, _ = test_client_and_store
    response = api_client.put(
        "/api/config/runner", json=_build_runner_payload(poll_interval_seconds=60.0)
    )
    assert response.status_code == 200
    assert response.json()["poll_interval_seconds"] == 60.0


def test_put_runner_config_accepts_forever_human_wait_timeout(test_client_and_store):
    """GIVEN a runner payload with timeout 0 WHEN saving THEN the API accepts the forever-wait default."""
    api_client, _ = test_client_and_store
    response = api_client.put(
        "/api/config/runner", json=_build_runner_payload(human_wait_timeout_seconds=0.0)
    )
    assert response.status_code == 200
    assert response.json()["human_wait_timeout_seconds"] == 0.0


def test_put_runner_config_with_poll_interval_below_minimum_returns_422(test_client_and_store):
    """GIVEN a runner payload with poll_interval_seconds=2.0 (< 5.0 minimum) WHEN saving THEN 422 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.put(
        "/api/config/runner", json=_build_runner_payload(poll_interval_seconds=2.0)
    )
    assert response.status_code == 422


def test_put_validation_config_saves_keyword_lists(test_client_and_store):
    """GIVEN a validation payload with custom keyword lists WHEN saving THEN they are returned correctly."""
    api_client, _ = test_client_and_store
    response = api_client.put(
        "/api/config/validation",
        json=_build_validation_payload(business_value_keywords=["profit", "efficiency", "growth"]),
    )
    assert response.status_code == 200
    assert "profit" in response.json()["business_value_keywords"]


def test_put_validation_config_with_zero_max_gap_questions_returns_422(test_client_and_store):
    """GIVEN a validation payload with max_gap_questions=0 (< minimum 1) WHEN saving THEN 422 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.put(
        "/api/config/validation", json=_build_validation_payload(max_gap_questions=0)
    )
    assert response.status_code == 422


def _build_github_config_payload(**overrides) -> dict:
    """Build a valid GitHub write-connector payload for the config endpoint tests."""
    payload = {
        "repo": "acme/widgets",
        "app_id": "123456",
        "private_key": "-----BEGIN PRIVATE KEY-----\nkey\n-----END PRIVATE KEY-----",
        "installation_id": "789",
        "default_labels": ["intake"],
    }
    payload.update(overrides)
    return payload


def test_put_github_config_saves_and_masks_private_key(test_client_and_store):
    """GIVEN GitHub App settings WHEN saved THEN they persist and the response masks the private key."""
    api_client, _ = test_client_and_store
    response = api_client.put("/api/config/github", json=_build_github_config_payload())
    assert response.status_code == 200
    body = response.json()
    assert body["repo"] == "acme/widgets"
    assert body["private_key"] == "***"  # never echoed back in the clear
    assert body["is_configured"] is True


def test_get_github_config_returns_masked_key_after_save(test_client_and_store):
    """GIVEN saved GitHub settings WHEN fetched THEN the key is masked and is_configured is true."""
    api_client, _ = test_client_and_store
    api_client.put("/api/config/github", json=_build_github_config_payload())
    response = api_client.get("/api/config/github")
    assert response.status_code == 200
    assert response.json()["private_key"] == "***"
    assert response.json()["is_configured"] is True


def test_put_github_config_with_masked_key_preserves_stored_key(test_client_and_store):
    """GIVEN a saved key WHEN re-saving with the masked sentinel THEN the stored PEM is preserved."""
    api_client, store = test_client_and_store
    api_client.put("/api/config/github", json=_build_github_config_payload())
    # Re-save with the masked sentinel (as the UI does when the operator didn't retype the key).
    api_client.put("/api/config/github", json=_build_github_config_payload(private_key="***", repo="acme/other"))
    stored = store.get_active_config().github
    assert stored.repo == "acme/other"
    assert stored.private_key.startswith("-----BEGIN PRIVATE KEY-----")  # original key intact


def test_test_github_connection_returns_400_when_not_configured(test_client_and_store):
    """GIVEN no GitHub config WHEN testing the connection THEN 400 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/config/test-github")
    assert response.status_code == 400


def test_test_github_pr_connection_returns_400_when_not_configured(test_client_and_store):
    """GIVEN no GitHub PR-detection repo/token saved WHEN testing THEN a clear 400 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/config/test-github-pr")
    assert response.status_code == 400
    assert "GitHub" in response.json()["detail"]


def test_put_runtime_config_saves_runtime_policy(test_client_and_store):
    """GIVEN a valid runtime payload WHEN saving THEN runtime values are returned as persisted."""
    api_client, _ = test_client_and_store
    response = api_client.put(
        "/api/config/runtime",
        json=_build_runtime_payload(
            conversation_policy={
                "primary_channel_platform": "discord",
                "response_sla_minutes": 45,
                "escalation_sla_minutes": 180,
                "is_auto_reject_enabled": True,
                "is_reopen_allowed": True,
                "multi_response_policy": "primary_channel_only",
                "plain_language_guidance": "Use short, business-friendly prompts.",
            }
        ),
    )
    assert response.status_code == 200
    runtime_data = response.json()
    assert runtime_data["conversation_policy"]["response_sla_minutes"] == 45
    assert runtime_data["conversation_policy"]["multi_response_policy"] == "primary_channel_only"
    assert runtime_data["ai_runtime"]["integration_mode"] == "mcp"


def test_get_runtime_status_reports_plain_language_readiness(test_client_and_store):
    """GIVEN runtime and matching channel config WHEN requesting runtime status THEN readiness is true and message is returned."""
    api_client, _ = test_client_and_store
    api_client.put("/api/config/runtime", json=_build_runtime_payload())
    api_client.post("/api/config/channels", json=_build_channel_payload("discord-alerts", platform="discord"))

    response = api_client.get("/api/runtime/status")

    assert response.status_code == 200
    status_data = response.json()
    assert status_data["is_runtime_configured"] is True
    assert status_data["integration_mode"] == "mcp"
    assert status_data["primary_channel_platform"] == "discord"
    assert status_data["has_notification_route_for_primary_channel"] is True
    assert isinstance(status_data["status_message"], str)


def test_post_channel_creates_discord_channel_and_returns_201(test_client_and_store):
    """GIVEN a valid Discord channel payload WHEN posting THEN 201 is returned with the saved channel."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/config/channels", json=_build_channel_payload("discord-alerts"))
    assert response.status_code == 201
    channel_data = response.json()
    assert channel_data["channel_name"] == "discord-alerts"
    assert channel_data["platform"] == "discord"


def test_post_channel_with_invalid_platform_returns_422(test_client_and_store):
    """GIVEN a channel payload with platform='telegram' (unsupported) WHEN posting THEN 422 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.post(
        "/api/config/channels",
        json=_build_channel_payload(platform="telegram"),
    )
    assert response.status_code == 422


def test_post_duplicate_channel_returns_400(test_client_and_store):
    """GIVEN an existing channel WHEN posting again with the same name THEN 400 is returned."""
    api_client, _ = test_client_and_store
    api_client.post("/api/config/channels", json=_build_channel_payload("repeated-channel"))
    duplicate_response = api_client.post(
        "/api/config/channels", json=_build_channel_payload("repeated-channel")
    )
    assert duplicate_response.status_code == 400
    assert "already exists" in duplicate_response.json()["detail"]


def test_get_config_shows_channel_after_adding(test_client_and_store):
    """GIVEN a saved channel WHEN fetching full config THEN the channel appears in the list."""
    api_client, _ = test_client_and_store
    api_client.post("/api/config/channels", json=_build_channel_payload("teams-ops"))
    response = api_client.get("/api/config")
    assert response.status_code == 200
    channel_names = [ch["channel_name"] for ch in response.json()["notification_channels"]]
    assert "teams-ops" in channel_names


def test_delete_channel_removes_it_and_returns_204(test_client_and_store):
    """GIVEN an existing channel WHEN deleting it THEN 204 is returned and it no longer appears in config."""
    api_client, _ = test_client_and_store
    api_client.post("/api/config/channels", json=_build_channel_payload("slack-dev"))
    delete_response = api_client.delete("/api/config/channels/slack-dev")
    assert delete_response.status_code == 204
    config_response = api_client.get("/api/config")
    channel_names = [ch["channel_name"] for ch in config_response.json()["notification_channels"]]
    assert "slack-dev" not in channel_names


def test_delete_nonexistent_channel_returns_404(test_client_and_store):
    """GIVEN no matching channel WHEN deleting THEN 404 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.delete("/api/config/channels/does-not-exist")
    assert response.status_code == 404


def test_test_servicenow_without_saved_config_returns_400(test_client_and_store):
    """GIVEN no ServiceNow config saved WHEN testing connection THEN 400 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/config/test-servicenow")
    assert response.status_code == 400
    assert "ServiceNow" in response.json()["detail"]


def test_test_servicenow_with_saved_config_returns_connection_result(test_client_and_store):
    """GIVEN a saved ServiceNow config WHEN testing connection THEN 200 is returned with connection fields."""
    api_client, _ = test_client_and_store
    api_client.put("/api/config/servicenow", json=_build_servicenow_payload())
    response = api_client.post("/api/config/test-servicenow")
    assert response.status_code == 200
    result = response.json()
    assert "is_reachable" in result
    assert "status_message" in result


def test_provision_servicenow_push_returns_400_when_not_configured(test_client_and_store):
    """GIVEN no ServiceNow config saved WHEN provisioning the push rule THEN a clear 400 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.post(
        "/api/config/servicenow/provision-push",
        json={"webhook_url": "https://app.example.com/api/webhooks/servicenow"},
    )
    assert response.status_code == 400
    assert "ServiceNow" in response.json()["detail"]


def test_test_jira_without_saved_config_returns_400(test_client_and_store):
    """GIVEN no Jira config saved WHEN testing connection THEN 400 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/config/test-jira")
    assert response.status_code == 400
    assert "Jira" in response.json()["detail"]


def test_test_jira_with_saved_config_returns_connection_result(test_client_and_store):
    """GIVEN a saved Jira config WHEN testing connection THEN 200 is returned with connection fields."""
    api_client, _ = test_client_and_store
    api_client.put("/api/config/jira", json=_build_jira_payload())
    response = api_client.post("/api/config/test-jira")
    assert response.status_code == 200
    result = response.json()
    assert "is_reachable" in result
    assert "status_message" in result


def test_jira_fields_no_credentials_returns_clear_400(test_client_and_store):
    """GIVEN no Jira config and no token in the body WHEN loading fields THEN a clear 400 (not a silent empty 200)."""
    api_client, _ = test_client_and_store
    response = api_client.post(
        "/api/config/jira/fields",
        json={"project": "SBRO", "issuetype": "Story", "base_url": "", "username": "", "api_token": ""},
    )
    assert response.status_code == 400
    assert "Jira" in response.json()["detail"]


def test_jira_fields_masked_stored_token_returns_actionable_400(test_client_and_store):
    """GIVEN a saved Jira config whose token is the masked sentinel AND a masked token in the body
    WHEN loading fields THEN a clear, actionable 400 — never a silent empty 200 (the reported bug)."""
    api_client, _ = test_client_and_store
    # Reproduce the bug state: stored token is the masked sentinel '***'.
    api_client.put("/api/config/jira", json=_build_jira_payload(api_token="***"))
    response = api_client.post(
        "/api/config/jira/fields",
        json={"project": "SBRO", "issuetype": "Story", "base_url": "", "username": "", "api_token": "***"},
    )
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "API token" in detail  # tells the operator exactly what to do


def test_test_notification_for_nonexistent_channel_returns_404(test_client_and_store):
    """GIVEN no channel with the given name WHEN testing notification THEN 404 is returned."""
    api_client, _ = test_client_and_store
    # Ensure a config bundle exists so the 404 is about the missing channel, not missing config.
    api_client.get("/api/config")
    response = api_client.post("/api/config/test-notification/nonexistent-channel")
    assert response.status_code == 404


def test_test_notification_channel_returns_connection_result(test_client_and_store):
    """GIVEN a saved channel WHEN testing it THEN 200 is returned with is_reachable and status_message."""
    api_client, _ = test_client_and_store
    api_client.post("/api/config/channels", json=_build_channel_payload("webex-ops", platform="webex"))
    response = api_client.post("/api/config/test-notification/webex-ops")
    assert response.status_code == 200
    result = response.json()
    assert "is_reachable" in result
    assert "status_message" in result


def test_get_servicenow_fields_without_saved_config_returns_400(test_client_and_store):
    """GIVEN no ServiceNow config WHEN requesting field metadata THEN 400 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.get("/api/config/servicenow/fields")
    assert response.status_code == 400
    assert "ServiceNow configuration" in response.json()["detail"]


def test_get_servicenow_fields_returns_label_mapped_options(test_client_and_store, monkeypatch):
    """GIVEN a saved ServiceNow config WHEN requesting field metadata THEN labeled options are returned."""
    api_client, _ = test_client_and_store
    api_client.put("/api/config/servicenow", json=_build_servicenow_payload())

    import admin_console_api

    monkeypatch.setattr(
        admin_console_api,
        "_fetch_servicenow_table_fields",
        lambda config, table_name=None: [
            admin_console_api.ServiceNowFieldOptionResponse(field_name="short_description", field_label="Short description"),
            admin_console_api.ServiceNowFieldOptionResponse(field_name="u_requester_role", field_label="Requester role"),
        ],
    )
    response = api_client.get("/api/config/servicenow/fields")
    assert response.status_code == 200
    field_options = response.json()
    assert field_options[0]["field_name"] == "short_description"
    assert field_options[0]["field_label"] == "Short description"


def test_create_live_scenario_with_invalid_name_returns_400(test_client_and_store):
    """GIVEN unsupported scenario name WHEN creating live scenario ticket THEN 400 is returned."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/test/live-scenarios/not-a-real-scenario")
    assert response.status_code == 400
    assert "Unsupported scenario" in response.json()["detail"]


def test_create_live_scenario_creates_incident_with_expected_response_shape(test_client_and_store, monkeypatch):
    """GIVEN saved ServiceNow config WHEN starting a live scenario THEN incident details are returned."""
    api_client, _ = test_client_and_store
    api_client.put("/api/config/servicenow", json=_build_servicenow_payload())

    import admin_console_api

    monkeypatch.setattr(
        admin_console_api,
        "_create_servicenow_incident_record",
        lambda config, scenario_name: admin_console_api.LiveScenarioCreateResponse(
            scenario_name=scenario_name,
            incident_number="INC0012345",
            incident_sys_id="1234567890abcdef",
            expected_behavior="This ticket should pass validation and continue without Product Owner intervention.",
        ),
    )
    response = api_client.post("/api/test/live-scenarios/ready_path")
    assert response.status_code == 201
    scenario_response = response.json()
    assert scenario_response["scenario_name"] == "ready_path"
    assert scenario_response["incident_number"] == "INC0012345"


def test_build_live_scenario_payload_keeps_ready_path_context_when_description_field_missing():
    """GIVEN no description mapping WHEN building ready scenario payload THEN title still carries validation context."""
    import admin_console_api
    from admin_console_models import ServiceNowConnectionConfig, ServiceNowIssueTypeConfig

    service_now_config = ServiceNowConnectionConfig(
        instance_url="https://example.service-now.com",
        username="admin",
        password="password",
        issue_types=(ServiceNowIssueTypeConfig(
            issue_type_name="Incident",
            table_name="incident",
            selected_fields=({"field_name": "short_description", "field_label": "Short Description"},),
            display_field_names=("short_description",),
        ),),
    )

    incident_payload = admin_console_api._build_live_scenario_ticket_payload(
        service_now_config,
        admin_console_api.LIVE_TEST_SCENARIO_READY_PATH,
    )

    assert "short_description" in incident_payload
    assert "as a developer" in incident_payload["short_description"].lower()
    assert "acceptance criteria" in incident_payload["short_description"].lower()
    assert "hello, world!" in incident_payload["short_description"].lower()
    assert "system constraints" in incident_payload["short_description"].lower()
    assert "" not in incident_payload


def test_build_live_scenario_payload_includes_dor_ready_persona_and_constraints():
    """GIVEN ready scenario WHEN description mapping exists THEN payload includes persona and system constraints."""
    import admin_console_api
    from admin_console_models import ServiceNowConnectionConfig, ServiceNowIssueTypeConfig

    service_now_config = ServiceNowConnectionConfig(
        instance_url="https://example.service-now.com",
        username="admin",
        password="password",
        issue_types=(ServiceNowIssueTypeConfig(
            issue_type_name="Incident",
            table_name="incident",
            selected_fields=(
                {"field_name": "short_description", "field_label": "Short Description"},
                {"field_name": "description", "field_label": "Description"},
            ),
            display_field_names=("short_description",),
        ),),
    )

    incident_payload = admin_console_api._build_live_scenario_ticket_payload(
        service_now_config,
        admin_console_api.LIVE_TEST_SCENARIO_READY_PATH,
    )

    assert "description" in incident_payload
    assert "as a developer" in incident_payload["description"].lower()
    assert "acceptance criteria" in incident_payload["description"].lower()
    assert "business value" in incident_payload["description"].lower()
    assert "hello, world!" in incident_payload["description"].lower()
    assert "system constraints" in incident_payload["description"].lower()


def test_build_live_scenario_payload_hitl_path_is_vague_hello_world():
    """The HITL-path scenario must be hello-world themed (coherent with the SimHITL testbot and
    the build/deploy) yet deliberately VAGUE — no acceptance criteria — so Definition-of-Ready
    validation fails and the PO-clarification checkpoint fires."""
    import admin_console_api
    from admin_console_models import ServiceNowConnectionConfig, ServiceNowIssueTypeConfig

    service_now_config = ServiceNowConnectionConfig(
        instance_url="https://example.service-now.com",
        username="admin",
        password="password",
        issue_types=(ServiceNowIssueTypeConfig(
            issue_type_name="Incident",
            table_name="incident",
            selected_fields=(
                {"field_name": "short_description", "field_label": "Short Description"},
                {"field_name": "description", "field_label": "Description"},
            ),
            display_field_names=("short_description",),
        ),),
    )

    incident_payload = admin_console_api._build_live_scenario_ticket_payload(
        service_now_config,
        admin_console_api.LIVE_TEST_SCENARIO_HITL_PATH,
    )

    combined_text = " ".join(incident_payload.values()).lower()
    # Coherent with the rest of the chain (hello-world), but missing DoR specifics.
    assert "hello world" in combined_text
    assert "acceptance criteria" not in combined_text


def test_escalation_path_scenario_is_supported_and_reaches_po_pause():
    """The escalation-path scenario is registered and reuses the vague (not-ready) ticket so the run
    reaches the Product Owner pause — where, left unanswered past the response SLA, it escalates to
    'Blocked — senior review' and posts to the escalation channel."""
    import admin_console_api
    from admin_console_models import ServiceNowConnectionConfig, ServiceNowIssueTypeConfig

    assert (
        admin_console_api.LIVE_TEST_SCENARIO_ESCALATION_PATH
        in admin_console_api.SUPPORTED_LIVE_TEST_SCENARIOS
    )

    service_now_config = ServiceNowConnectionConfig(
        instance_url="https://example.service-now.com",
        username="admin",
        password="password",
        issue_types=(ServiceNowIssueTypeConfig(
            issue_type_name="Incident",
            table_name="incident",
            selected_fields=(
                {"field_name": "short_description", "field_label": "Short Description"},
                {"field_name": "description", "field_label": "Description"},
            ),
            display_field_names=("short_description",),
        ),),
    )

    incident_payload = admin_console_api._build_live_scenario_ticket_payload(
        service_now_config,
        admin_console_api.LIVE_TEST_SCENARIO_ESCALATION_PATH,
    )

    # Same vague, not-ready ticket as the HITL path, so it reaches the PO pause checkpoint.
    combined_text = " ".join(incident_payload.values()).lower()
    assert "hello world" in combined_text
    assert "acceptance criteria" not in combined_text
    # No Slack/expense content — the old incoherent scenario is gone.
    assert "slack" not in combined_text
    assert "expense" not in combined_text


def test_production_defect_scenario_is_supported_and_dor_ready():
    """The production-defect scenario is registered and produces a fully-specified, defect-shaped,
    DoR-ready ticket (so it flows straight through to a fix + deploy, where the close-the-loop
    trigger resolves the originating incident)."""
    import admin_console_api
    from admin_console_models import ServiceNowConnectionConfig, ServiceNowIssueTypeConfig

    assert (
        admin_console_api.LIVE_TEST_SCENARIO_PRODUCTION_DEFECT
        in admin_console_api.SUPPORTED_LIVE_TEST_SCENARIOS
    )

    service_now_config = ServiceNowConnectionConfig(
        instance_url="https://example.service-now.com",
        username="admin",
        password="password",
        issue_types=(ServiceNowIssueTypeConfig(
            issue_type_name="Incident",
            table_name="incident",
            selected_fields=(
                {"field_name": "short_description", "field_label": "Short Description"},
                {"field_name": "description", "field_label": "Description"},
            ),
            display_field_names=("short_description",),
        ),),
    )

    incident_payload = admin_console_api._build_live_scenario_ticket_payload(
        service_now_config,
        admin_console_api.LIVE_TEST_SCENARIO_PRODUCTION_DEFECT,
    )

    title = incident_payload["short_description"].lower()
    description = incident_payload["description"].lower()
    # Shaped like the watcher's auto-raised defect.
    assert "[auto-detected]" in title
    # DoR-ready so it passes validation without an intake HITL pause.
    assert "acceptance criteria" in description
    assert "business value" in description
    assert "hello, world!" in description  # the corrected greeting (the fix)
    # Reads as a production defect whose resolution is gated on the fix shipping.
    assert "production defect" in description


# ── AI connection test endpoint tests ─────────────────────────────────────────


import json as _json
from unittest.mock import MagicMock, patch


class _FakeHTTPResponse:
    """Minimal urllib HTTP response stand-in for use inside with blocks."""

    def __init__(self, body: str, status: int = 200) -> None:
        self._body = body.encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def _make_anthropic_response(model: str) -> str:
    """Build a minimal Anthropic Messages API response body."""
    return _json.dumps({"id": "msg_test", "type": "message", "role": "assistant", "model": model, "content": []})


def _make_openai_response(model: str) -> str:
    """Build a minimal OpenAI Chat Completions API response body."""
    return _json.dumps({"id": "chatcmpl-test", "object": "chat.completion", "model": model, "choices": []})


def _make_gemini_response(model_version: str) -> str:
    """Build a minimal Gemini generateContent API response body."""
    return _json.dumps({"candidates": [], "modelVersion": model_version})


def test_test_ai_anthropic_model_match_returns_success(test_client_and_store):
    """GIVEN Anthropic returns a date-versioned form of the configured model
    WHEN testing AI connection THEN is_reachable and is_model_match are both True."""
    api_client, _ = test_client_and_store
    fake_response = _FakeHTTPResponse(_make_anthropic_response("claude-sonnet-4-5-20251101"), 200)
    with patch("urllib.request.urlopen", return_value=fake_response):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"}):
            response = api_client.post("/api/config/test-ai", json={
                "ai_provider": "anthropic",
                "model_name": "claude-sonnet-4.5",
                "credential_reference": "FORGE_VAULT:ANTHROPIC_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["is_reachable"] is True
    assert data["is_model_match"] is True
    assert data["configured_model"] == "claude-sonnet-4.5"
    assert data["actual_model_used"] == "claude-sonnet-4-5-20251101"


def test_test_ai_anthropic_different_tier_returns_model_mismatch(test_client_and_store):
    """GIVEN Anthropic returns a different model tier (opus instead of sonnet)
    WHEN testing AI connection THEN is_reachable is True but is_model_match is False."""
    api_client, _ = test_client_and_store
    fake_response = _FakeHTTPResponse(_make_anthropic_response("claude-opus-4-8-20251101"), 200)
    with patch("urllib.request.urlopen", return_value=fake_response):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"}):
            response = api_client.post("/api/config/test-ai", json={
                "ai_provider": "anthropic",
                "model_name": "claude-sonnet-4.5",
                "credential_reference": "FORGE_VAULT:ANTHROPIC_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["is_reachable"] is True
    assert data["is_model_match"] is False
    assert "claude-opus" in data["actual_model_used"]


def test_test_ai_openai_gpt41_mini_does_not_match_gpt41(test_client_and_store):
    """GIVEN OpenAI returns gpt-4.1-mini when gpt-4.1 was configured
    WHEN testing AI connection THEN is_model_match is False (mini is a different tier)."""
    api_client, _ = test_client_and_store
    fake_response = _FakeHTTPResponse(_make_openai_response("gpt-4.1-mini-2025-04-14"), 200)
    with patch("urllib.request.urlopen", return_value=fake_response):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}):
            response = api_client.post("/api/config/test-ai", json={
                "ai_provider": "openai",
                "model_name": "gpt-4.1",
                "credential_reference": "FORGE_VAULT:OPENAI_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["is_reachable"] is True
    assert data["is_model_match"] is False


def test_test_ai_openai_model_with_date_suffix_matches(test_client_and_store):
    """GIVEN OpenAI returns gpt-4.1 with a date suffix (not a tier change)
    WHEN testing AI connection THEN is_model_match is True."""
    api_client, _ = test_client_and_store
    fake_response = _FakeHTTPResponse(_make_openai_response("gpt-4.1-2025-04-14"), 200)
    with patch("urllib.request.urlopen", return_value=fake_response):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}):
            response = api_client.post("/api/config/test-ai", json={
                "ai_provider": "openai",
                "model_name": "gpt-4.1",
                "credential_reference": "FORGE_VAULT:OPENAI_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["is_reachable"] is True
    assert data["is_model_match"] is True


def test_test_ai_auth_failure_returns_not_reachable(test_client_and_store):
    """GIVEN the API returns HTTP 401 WHEN testing AI connection THEN is_reachable is False."""
    import urllib.error
    api_client, _ = test_client_and_store
    error_body = _json.dumps({"error": {"message": "Invalid API key."}}).encode("utf-8")
    http_error = urllib.error.HTTPError(url=None, code=401, msg="Unauthorized", hdrs=None, fp=None)
    http_error.read = lambda: error_body
    with patch("urllib.request.urlopen", side_effect=http_error):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "bad-key"}):
            response = api_client.post("/api/config/test-ai", json={
                "ai_provider": "anthropic",
                "model_name": "claude-sonnet-4.5",
                "credential_reference": "FORGE_VAULT:ANTHROPIC_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["is_reachable"] is False
    assert data["is_model_match"] is False
    assert "401" in data["status_message"] or "Invalid API key" in data["status_message"]


def test_test_ai_missing_api_key_returns_error_message(test_client_and_store):
    """GIVEN no API key is set in the environment
    WHEN testing AI connection THEN is_reachable is False with a helpful message."""
    api_client, _ = test_client_and_store
    # Remove the key from the environment so none can be resolved.
    env_without_key = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    with patch.dict(os.environ, env_without_key, clear=True):
        response = api_client.post("/api/config/test-ai", json={
            "ai_provider": "anthropic",
            "model_name": "claude-sonnet-4.5",
            "credential_reference": "",
        })
    assert response.status_code == 200
    data = response.json()
    assert data["is_reachable"] is False
    assert "ANTHROPIC_API_KEY" in data["status_message"]


def test_test_ai_unsupported_provider_returns_error_message(test_client_and_store):
    """GIVEN an unsupported provider name WHEN testing AI connection THEN is_reachable is False."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/config/test-ai", json={
        "ai_provider": "cohere",
        "model_name": "command-r-plus",
        "credential_reference": "",
    })
    assert response.status_code == 200
    data = response.json()
    assert data["is_reachable"] is False
    assert "cohere" in data["status_message"].lower() or "unsupported" in data["status_message"].lower()


def test_test_ai_gemini_preview_suffix_matches(test_client_and_store):
    """GIVEN Gemini returns a preview-qualified version of the configured model
    WHEN testing AI connection THEN is_model_match is True (preview is an allowed suffix)."""
    api_client, _ = test_client_and_store
    fake_response = _FakeHTTPResponse(_make_gemini_response("gemini-2-5-pro-preview-06-05"), 200)
    with patch("urllib.request.urlopen", return_value=fake_response):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            response = api_client.post("/api/config/test-ai", json={
                "ai_provider": "gemini",
                "model_name": "gemini-2.5-pro",
                "credential_reference": "FORGE_VAULT:GEMINI_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["is_reachable"] is True
    assert data["is_model_match"] is True


def test_test_ai_gemini_flash_does_not_match_pro(test_client_and_store):
    """GIVEN Gemini returns gemini-2.5-flash when gemini-2.5-pro was configured
    WHEN testing AI connection THEN is_model_match is False (flash is a different tier)."""
    api_client, _ = test_client_and_store
    fake_response = _FakeHTTPResponse(_make_gemini_response("gemini-2-5-flash"), 200)
    with patch("urllib.request.urlopen", return_value=fake_response):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            response = api_client.post("/api/config/test-ai", json={
                "ai_provider": "gemini",
                "model_name": "gemini-2.5-pro",
                "credential_reference": "FORGE_VAULT:GEMINI_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["is_reachable"] is True
    assert data["is_model_match"] is False


# ── AI model discovery endpoint tests ──────────────────────────────────────────


def _make_anthropic_models_response(*model_ids: str) -> str:
    """Build a minimal Anthropic GET /v1/models list response body."""
    return _json.dumps({
        "data": [{"type": "model", "id": model_id, "display_name": model_id} for model_id in model_ids],
        "has_more": False,
    })


def _make_openai_models_response(*model_ids: str) -> str:
    """Build a minimal OpenAI GET /v1/models list response body."""
    return _json.dumps({
        "object": "list",
        "data": [{"id": model_id, "object": "model"} for model_id in model_ids],
    })


def _make_gemini_models_response(*name_method_pairs: tuple[str, list[str]]) -> str:
    """Build a minimal Gemini GET /v1beta/models list response body.

    Each pair is (resource_name, supported_generation_methods).
    """
    return _json.dumps({
        "models": [
            {"name": resource_name, "supportedGenerationMethods": supported_methods}
            for resource_name, supported_methods in name_method_pairs
        ]
    })


def test_list_models_anthropic_returns_model_ids(test_client_and_store):
    """GIVEN Anthropic returns a list of models
    WHEN the model-discovery endpoint is called THEN every model id is returned with no error."""
    api_client, _ = test_client_and_store
    fake_response = _FakeHTTPResponse(
        _make_anthropic_models_response("claude-opus-4-8-20251101", "claude-3-5-haiku-20241022"),
        200,
    )
    with patch("urllib.request.urlopen", return_value=fake_response):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"}):
            response = api_client.post("/api/config/ai-models", json={
                "ai_provider": "anthropic",
                "credential_reference": "FORGE_VAULT:ANTHROPIC_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["error_message"] is None
    assert data["models"] == ["claude-opus-4-8-20251101", "claude-3-5-haiku-20241022"]


def test_list_models_openai_filters_to_chat_models(test_client_and_store):
    """GIVEN OpenAI returns chat, reasoning, embedding, and audio models
    WHEN listing models THEN only chat/reasoning models survive (no embeddings or whisper)."""
    api_client, _ = test_client_and_store
    fake_response = _FakeHTTPResponse(
        _make_openai_models_response("gpt-4.1", "o3", "text-embedding-3-small", "whisper-1"),
        200,
    )
    with patch("urllib.request.urlopen", return_value=fake_response):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}):
            response = api_client.post("/api/config/ai-models", json={
                "ai_provider": "openai",
                "credential_reference": "FORGE_VAULT:OPENAI_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["error_message"] is None
    assert "gpt-4.1" in data["models"]
    assert "o3" in data["models"]
    assert "text-embedding-3-small" not in data["models"]
    assert "whisper-1" not in data["models"]


def test_list_models_gemini_filters_generatecontent_and_strips_prefix(test_client_and_store):
    """GIVEN Gemini returns generative and embedding models
    WHEN listing models THEN only generateContent models survive and the models/ prefix is stripped."""
    api_client, _ = test_client_and_store
    fake_response = _FakeHTTPResponse(
        _make_gemini_models_response(
            ("models/gemini-2.5-pro", ["generateContent", "countTokens"]),
            ("models/embedding-001", ["embedContent"]),
        ),
        200,
    )
    with patch("urllib.request.urlopen", return_value=fake_response):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            response = api_client.post("/api/config/ai-models", json={
                "ai_provider": "gemini",
                "credential_reference": "FORGE_VAULT:GEMINI_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["error_message"] is None
    assert data["models"] == ["gemini-2.5-pro"]


def test_list_models_invalid_key_surfaces_error(test_client_and_store):
    """GIVEN the provider returns HTTP 401
    WHEN listing models THEN models is empty and error_message explains the failure (not swallowed)."""
    import urllib.error
    api_client, _ = test_client_and_store
    error_body = _json.dumps({"error": {"message": "invalid x-api-key"}}).encode("utf-8")
    http_error = urllib.error.HTTPError(url=None, code=401, msg="Unauthorized", hdrs=None, fp=None)
    http_error.read = lambda: error_body
    with patch("urllib.request.urlopen", side_effect=http_error):
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "bad-key"}):
            response = api_client.post("/api/config/ai-models", json={
                "ai_provider": "anthropic",
                "credential_reference": "FORGE_VAULT:ANTHROPIC_API_KEY",
            })
    assert response.status_code == 200
    data = response.json()
    assert data["models"] == []
    assert data["error_message"] is not None
    assert "401" in data["error_message"] or "invalid" in data["error_message"].lower()


def test_list_models_missing_key_returns_helpful_error(test_client_and_store):
    """GIVEN no API key is resolvable
    WHEN listing models THEN error_message names the expected environment variable."""
    api_client, _ = test_client_and_store
    env_without_key = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    with patch.dict(os.environ, env_without_key, clear=True):
        response = api_client.post("/api/config/ai-models", json={
            "ai_provider": "anthropic",
            "credential_reference": "",
        })
    assert response.status_code == 200
    data = response.json()
    assert data["models"] == []
    assert "ANTHROPIC_API_KEY" in data["error_message"]


def test_list_models_unsupported_provider_returns_error(test_client_and_store):
    """GIVEN an unsupported provider WHEN listing models THEN error_message flags it as unsupported."""
    api_client, _ = test_client_and_store
    response = api_client.post("/api/config/ai-models", json={
        "ai_provider": "cohere",
        "credential_reference": "",
    })
    assert response.status_code == 200
    data = response.json()
    assert data["models"] == []
    assert "cohere" in data["error_message"].lower() or "unsupported" in data["error_message"].lower()


def test_list_models_with_stored_sentinel_resolves_from_db(test_client_and_store):
    """GIVEN a raw key already stored in the DB
    WHEN listing models with the __KEY_STORED__ sentinel THEN the stored key is used for the call."""
    api_client, _ = test_client_and_store
    raw_key = "StoredKeyForModelListing123"
    save_payload = _build_runtime_payload()
    save_payload["ai_runtime"]["ai_provider"] = "anthropic"
    save_payload["ai_runtime"]["credential_reference"] = raw_key
    api_client.put("/api/config/runtime", json=save_payload)

    fake_response = _FakeHTTPResponse(_make_anthropic_models_response("claude-opus-4-8-20251101"), 200)
    with patch("urllib.request.urlopen", return_value=fake_response) as mock_urlopen:
        response = api_client.post("/api/config/ai-models", json={
            "ai_provider": "anthropic",
            "credential_reference": "__KEY_STORED__",
        })
    assert response.status_code == 200
    data = response.json()
    assert data["error_message"] is None
    assert data["models"] == ["claude-opus-4-8-20251101"]
    assert mock_urlopen.called


# ── API key obfuscation / sentinel tests ───────────────────────────────────────


def test_put_runtime_raw_api_key_is_obfuscated_in_store(test_client_and_store):
    """GIVEN a raw API key typed into the credential field
    WHEN saving runtime config THEN the value stored in the DB starts with RAW_KEY: (never plaintext).
    The HTTP response must return the __KEY_STORED__ sentinel so the raw key is never sent over the wire."""
    api_client, store = test_client_and_store
    raw_key = "AlzaSyCjewSomeRealKey123"
    payload = _build_runtime_payload()
    payload["ai_runtime"]["credential_reference"] = raw_key
    # Mock the live-model fetch so the (real) raw key here never hits the provider network.
    with patch("admin_console_api._fetch_ai_provider_models", return_value=([], None)):
        response = api_client.put("/api/config/runtime", json=payload)
    assert response.status_code == 200
    data = response.json()
    # Frontend receives the sentinel, not the raw key.
    assert data["ai_runtime"]["credential_reference"] == "__KEY_STORED__"
    # The raw value must NOT appear anywhere in the serialised response.
    assert raw_key not in _json.dumps(data)
    # The stored value must be obfuscated with the RAW_KEY: prefix.
    saved_config = store.get_active_config()
    assert saved_config is not None
    stored_credential = saved_config.runtime.ai_runtime.credential_reference
    assert stored_credential.startswith("RAW_KEY:")
    assert raw_key not in stored_credential


def test_put_runtime_sentinel_preserves_existing_stored_key(test_client_and_store):
    """GIVEN a raw key already saved in the DB
    WHEN saving runtime config with __KEY_STORED__ as credential_reference
    THEN the existing stored key is preserved unchanged."""
    api_client, store = test_client_and_store
    raw_key = "OriginalRawKey456"
    # Mock the live-model fetch so the raw key here never hits the provider network.
    with patch("admin_console_api._fetch_ai_provider_models", return_value=([], None)):
        # First save — persists the raw key obfuscated.
        first_payload = _build_runtime_payload()
        first_payload["ai_runtime"]["credential_reference"] = raw_key
        api_client.put("/api/config/runtime", json=first_payload)

        saved_after_first = store.get_active_config()
        assert saved_after_first is not None
        stored_obfuscated = saved_after_first.runtime.ai_runtime.credential_reference
        assert stored_obfuscated.startswith("RAW_KEY:")

        # Second save — frontend sends sentinel meaning "keep the stored key".
        sentinel_payload = _build_runtime_payload()
        sentinel_payload["ai_runtime"]["credential_reference"] = "__KEY_STORED__"
        response = api_client.put("/api/config/runtime", json=sentinel_payload)
        assert response.status_code == 200

    saved_after_second = store.get_active_config()
    assert saved_after_second is not None
    # The stored value must be identical to what was stored after the first save.
    assert saved_after_second.runtime.ai_runtime.credential_reference == stored_obfuscated


def test_put_runtime_empty_credential_preserves_existing_stored_key(test_client_and_store):
    """GIVEN a raw key already saved in the DB
    WHEN saving runtime config with an EMPTY credential_reference (e.g. Flowbot changes the model
    without re-sending the key, or any partial save) THEN the existing stored key is preserved — not
    silently wiped. Regression guard for the per-user AI key not persisting across runtime edits."""
    api_client, store = test_client_and_store
    raw_key = "KeyThatMustSurvive789"
    # Mock the live-model fetch so the raw key here never hits the provider network.
    with patch("admin_console_api._fetch_ai_provider_models", return_value=([], None)):
        # First save — persist the raw key (obfuscated).
        first_payload = _build_runtime_payload()
        first_payload["ai_runtime"]["credential_reference"] = raw_key
        api_client.put("/api/config/runtime", json=first_payload)
        stored_obfuscated = store.get_active_config().runtime.ai_runtime.credential_reference
        assert stored_obfuscated.startswith("RAW_KEY:")

        # Second save — model changed, key field left EMPTY (the real-world Flowbot/partial-save case
        # that was wiping the key). Use a real model id so only the empty-key path is under test here.
        empty_payload = _build_runtime_payload()
        empty_payload["ai_runtime"]["credential_reference"] = ""
        empty_payload["ai_runtime"]["model_name"] = "claude-haiku-4-5-20251001"
        response = api_client.put("/api/config/runtime", json=empty_payload)
        assert response.status_code == 200

    saved = store.get_active_config()
    # The key must survive untouched …
    assert saved.runtime.ai_runtime.credential_reference == stored_obfuscated
    # … and the intended model change must still apply.
    assert saved.runtime.ai_runtime.model_name == "claude-haiku-4-5-20251001"


def test_put_runtime_rejects_model_not_in_live_list(test_client_and_store):
    """GIVEN a model name the provider does not actually expose (e.g. a hallucinated
    'claude-sonnet-4.5') WHEN saving runtime config THEN the save is rejected (422) so a fake
    model can never persist and 404 at call time. Enforces the 'only real models' rule."""
    api_client, _ = test_client_and_store
    live_models = ["claude-haiku-4-5-20251001", "claude-sonnet-4-5-20250929"]
    payload = _build_runtime_payload()  # model defaults to the fake 'claude-sonnet-4.5'
    with patch("admin_console_api._resolve_ai_api_key", return_value="real-key"), \
         patch("admin_console_api._fetch_ai_provider_models", return_value=(live_models, None)):
        response = api_client.put("/api/config/runtime", json=payload)
    assert response.status_code == 422
    assert "not a current" in response.json()["detail"]


def test_put_runtime_accepts_model_in_live_list(test_client_and_store):
    """GIVEN a model name that IS in the provider's live list WHEN saving THEN the save succeeds."""
    api_client, _ = test_client_and_store
    live_models = ["claude-haiku-4-5-20251001"]
    payload = _build_runtime_payload()
    payload["ai_runtime"]["model_name"] = "claude-haiku-4-5-20251001"
    with patch("admin_console_api._resolve_ai_api_key", return_value="real-key"), \
         patch("admin_console_api._fetch_ai_provider_models", return_value=(live_models, None)):
        response = api_client.put("/api/config/runtime", json=payload)
    assert response.status_code == 200


def test_put_runtime_allows_save_when_models_cannot_be_verified(test_client_and_store):
    """GIVEN the live model list can't be fetched (provider unreachable / no key) WHEN saving THEN
    the save is NOT blocked on a transient issue — we just don't get to reject."""
    api_client, _ = test_client_and_store
    payload = _build_runtime_payload()  # fake model, but we can't verify it
    with patch("admin_console_api._resolve_ai_api_key", return_value="real-key"), \
         patch("admin_console_api._fetch_ai_provider_models", return_value=([], "provider unreachable")):
        response = api_client.put("/api/config/runtime", json=payload)
    assert response.status_code == 200


def test_test_ai_with_stored_sentinel_resolves_from_db(test_client_and_store):
    """GIVEN a raw key already stored in the DB
    WHEN the test-ai endpoint receives __KEY_STORED__ as credential_reference
    THEN the backend loads the stored key and uses it for the provider test (not a blank key)."""
    import base64
    api_client, _ = test_client_and_store

    raw_key = "StoredKeyForTestEndpoint789"
    # Pre-save the obfuscated key directly via the runtime config endpoint.
    save_payload = _build_runtime_payload()
    save_payload["ai_runtime"]["ai_provider"] = "anthropic"
    save_payload["ai_runtime"]["credential_reference"] = raw_key
    api_client.put("/api/config/runtime", json=save_payload)

    # Now test with the sentinel — the backend must resolve the stored key.
    fake_response = _FakeHTTPResponse(_make_anthropic_response("claude-sonnet-4-5-20251101"), 200)
    with patch("urllib.request.urlopen", return_value=fake_response) as mock_urlopen:
        response = api_client.post("/api/config/test-ai", json={
            "ai_provider": "anthropic",
            "model_name": "claude-sonnet-4.5",
            "credential_reference": "__KEY_STORED__",
        })

    assert response.status_code == 200
    data = response.json()
    assert data["is_reachable"] is True
    # Verify the actual HTTP call was made (i.e., the key was resolved, not rejected).
    assert mock_urlopen.called


def test_obfuscation_roundtrip_decodes_to_original_key():
    """GIVEN a raw API key WHEN obfuscated then deobfuscated THEN the original key is recovered."""
    from admin_console_api import _obfuscate_raw_api_key, _deobfuscate_stored_api_key
    original_key = "AlzaSyCjew-SomeRealAPIKey-12345"
    obfuscated = _obfuscate_raw_api_key(original_key)
    assert obfuscated.startswith("RAW_KEY:")
    assert original_key not in obfuscated  # Must not appear in plaintext.
    recovered = _deobfuscate_stored_api_key(obfuscated)
    assert recovered == original_key


def test_seed_servicenow_config_from_environment_populates_active_config(monkeypatch):
    """GIVEN ServiceNow env secrets and an empty store WHEN seeding THEN the active config gets
    the ServiceNow connection settings (prefers admin creds + clean instance URL)."""
    import tempfile
    from admin_console_api import _seed_servicenow_config_from_environment
    from admin_console_store import AdminConsoleStore

    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        monkeypatch.setenv("SERVICE_NOW_INSTANCE_URL", "https://dev123.service-now.com")
        monkeypatch.setenv("SNOW_DEV_ADMIN_USERNAME", "admin")
        monkeypatch.setenv("SNOW_DEV_ADMIN_PASSWORD", "s3cret")

        _seed_servicenow_config_from_environment(store)

        active_config = store.get_active_config()
        assert active_config is not None
        assert active_config.servicenow is not None
        assert active_config.servicenow.instance_url == "https://dev123.service-now.com"
        assert active_config.servicenow.username == "admin"
        assert active_config.servicenow.password == "s3cret"


def test_seed_servicenow_config_noop_without_environment(monkeypatch):
    """GIVEN no ServiceNow env credentials WHEN seeding THEN nothing is written."""
    import tempfile
    from admin_console_api import _seed_servicenow_config_from_environment
    from admin_console_store import AdminConsoleStore

    for env_var in (
        "SERVICE_NOW_INSTANCE_URL", "SNOW_DEV_ADMIN_URL",
        "SNOW_DEV_ADMIN_USERNAME", "SERVICE_NOW_USERNAME",
        "SNOW_DEV_ADMIN_PASSWORD", "SERVICE_NOW_PASSWORD",
    ):
        monkeypatch.delenv(env_var, raising=False)

    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        _seed_servicenow_config_from_environment(store)
        active_config = store.get_active_config()
        assert active_config is None or active_config.servicenow is None


def test_seed_jira_config_from_environment_populates_active_config(monkeypatch):
    """GIVEN Jira env secrets and an empty store WHEN seeding THEN the active config gets the
    Jira connection settings (base URL, username, API token, project key)."""
    import tempfile
    from admin_console_api import _seed_jira_config_from_environment
    from admin_console_store import AdminConsoleStore

    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        monkeypatch.setenv("JIRA_BASE_URL", "https://example.atlassian.net")
        monkeypatch.setenv("JIRA_USERNAME", "ci@example.com")
        monkeypatch.setenv("JIRA_API_TOKEN", "jira-token")
        monkeypatch.setenv("JIRA_PROJECT_KEY", "SBRO")

        _seed_jira_config_from_environment(store)

        active_config = store.get_active_config()
        assert active_config is not None
        assert active_config.jira is not None
        assert active_config.jira.base_url == "https://example.atlassian.net"
        assert active_config.jira.username == "ci@example.com"
        assert active_config.jira.api_token == "jira-token"
        assert active_config.jira.project_key == "SBRO"


def test_seed_jira_config_noop_without_environment(monkeypatch):
    """GIVEN no Jira env credentials WHEN seeding THEN nothing is written."""
    import tempfile
    from admin_console_api import _seed_jira_config_from_environment
    from admin_console_store import AdminConsoleStore

    for env_var in ("JIRA_BASE_URL", "JIRA_USERNAME", "JIRA_API_TOKEN", "JIRA_PROJECT_KEY"):
        monkeypatch.delenv(env_var, raising=False)

    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=f"{temporary_directory}/admin.sqlite3")
        _seed_jira_config_from_environment(store)
        active_config = store.get_active_config()
        assert active_config is None or active_config.jira is None


# ── GET /api/pipeline/work-items ──────────────────────────────────────────────


def test_pipeline_work_items_returns_empty_list_when_no_data(test_client_and_store):
    """GIVEN no execution log entries WHEN GET /api/pipeline/work-items
    THEN an empty list is returned.
    """
    api_client, _ = test_client_and_store
    response = api_client.get("/api/pipeline/work-items")
    assert response.status_code == 200
    assert response.json() == []


def test_pipeline_work_items_groups_events_by_ticket_id(test_client_and_store):
    """GIVEN execution log entries for two different tickets WHEN GET /api/pipeline/work-items
    THEN two separate work items are returned, each with their own events.
    """
    from admin_console_models import WorkflowExecutionLogEntry
    api_client, store = test_client_and_store

    store.record_execution_log_entry(WorkflowExecutionLogEntry(
        ticket_id="INC0010001", level="info", event_type="workflow_started",
        message="Workflow started", detail={},
    ))
    store.record_execution_log_entry(WorkflowExecutionLogEntry(
        ticket_id="INC0010002", level="info", event_type="workflow_started",
        message="Workflow started", detail={},
    ))

    response = api_client.get("/api/pipeline/work-items")

    assert response.status_code == 200
    items = response.json()
    ticket_ids = {item["ticket_id"] for item in items}
    assert "INC0010001" in ticket_ids
    assert "INC0010002" in ticket_ids


def test_pipeline_work_item_includes_jira_id_from_build_run(test_client_and_store):
    """GIVEN an execution log entry AND a build run for the same ticket
    WHEN GET /api/pipeline/work-items THEN the work item includes the Jira issue ID.
    """
    from admin_console_models import WorkflowExecutionLogEntry
    from schemas import BuildState, WorkflowStatus
    api_client, store = test_client_and_store

    store.record_execution_log_entry(WorkflowExecutionLogEntry(
        ticket_id="INC0010082", level="success", event_type="workflow_completed",
        message="Jira SBRO-28 created", detail={"jira_issue_id": "SBRO-28"},
    ))
    now_iso = "2026-06-02T14:57:00Z"
    store.upsert_build_run(BuildState(
        build_run_id="build_run_test_001",
        intake_ticket_id="INC0010082",
        jira_issue_id="SBRO-28",
        jira_issue_url="https://example.atlassian.net/browse/SBRO-28",
        workflow_status=WorkflowStatus.ASSIGNED,
        created_timestamp=now_iso,
        updated_timestamp=now_iso,
    ))

    response = api_client.get("/api/pipeline/work-items")

    assert response.status_code == 200
    items = response.json()
    inc_item = next((i for i in items if i["ticket_id"] == "INC0010082"), None)
    assert inc_item is not None
    assert inc_item["jira_issue_id"] == "SBRO-28"
    assert inc_item["jira_issue_url"] == "https://example.atlassian.net/browse/SBRO-28"


def test_pipeline_merges_jira_keyed_entries_into_snow_item(test_client_and_store):
    """GIVEN log entries written under both the Jira id and the INC id for one build run
    WHEN GET /api/pipeline/work-items THEN they collapse into a single INC-keyed work item
    (no duplicate Jira-keyed card)."""
    from admin_console_models import WorkflowExecutionLogEntry
    from schemas import BuildState, WorkflowStatus
    api_client, store = test_client_and_store

    # Early entry written under the Jira id (pre-fix), later entry under the INC id.
    store.record_execution_log_entry(WorkflowExecutionLogEntry(
        ticket_id="SBRO-28", level="info", event_type="pr_submitted", message="PR opened", detail={},
    ))
    store.record_execution_log_entry(WorkflowExecutionLogEntry(
        ticket_id="INC0010082", level="info", event_type="workflow_started", message="Build invoice API", detail={},
    ))
    now_iso = "2026-06-02T14:57:00Z"
    store.upsert_build_run(BuildState(
        build_run_id="build_run_merge_1",
        intake_ticket_id="INC0010082",
        jira_issue_id="SBRO-28",
        workflow_status=WorkflowStatus.ASSIGNED,
        created_timestamp=now_iso,
        updated_timestamp=now_iso,
    ))

    items = api_client.get("/api/pipeline/work-items").json()
    # Without the merge this would be two cards (SBRO-28 and INC0010082); now it is one.
    assert len(items) == 1
    assert items[0]["ticket_id"] == "INC0010082"


def test_pipeline_work_item_overall_status_pending_hitl_when_stop_event_pending(test_client_and_store):
    """GIVEN a pending stop event for a ticket WHEN GET /api/pipeline/work-items
    THEN overall_status is 'pending_hitl' and has_pending_hitl is True.
    """
    from admin_console_models import WorkflowExecutionLogEntry, WorkflowStopEvent
    api_client, store = test_client_and_store

    store.record_execution_log_entry(WorkflowExecutionLogEntry(
        ticket_id="INC0010083", level="info", event_type="hitl_checkpoint_created",
        message="HITL pause", detail={},
    ))
    store.record_stop_event(WorkflowStopEvent(
        workflow_name="INC0010083 — Test ticket",
        stop_reason="hitl_checkpoint",
        stop_summary="Waiting for PO",
        checkpoint_id="cp_test_083",
    ))

    response = api_client.get("/api/pipeline/work-items")

    assert response.status_code == 200
    items = response.json()
    item = next((i for i in items if i["ticket_id"] == "INC0010083"), None)
    assert item is not None
    assert item["overall_status"] == "pending_hitl"
    assert item["has_pending_hitl"] is True


def test_pipeline_work_items_filter_by_status(test_client_and_store):
    """GIVEN work items in different statuses WHEN filtered by status=pending_hitl
    THEN only pending HITL items are returned.
    """
    from admin_console_models import WorkflowExecutionLogEntry, WorkflowStopEvent
    api_client, store = test_client_and_store

    store.record_execution_log_entry(WorkflowExecutionLogEntry(
        ticket_id="INC0010084", level="info", event_type="workflow_started",
        message="Started", detail={},
    ))
    store.record_execution_log_entry(WorkflowExecutionLogEntry(
        ticket_id="INC0010085", level="info", event_type="hitl_checkpoint_created",
        message="HITL pause", detail={},
    ))
    store.record_stop_event(WorkflowStopEvent(
        workflow_name="INC0010085 — Another ticket",
        stop_reason="hitl_checkpoint",
        stop_summary="Waiting",
        checkpoint_id="cp_test_085",
    ))

    response = api_client.get("/api/pipeline/work-items?status_filter=pending_hitl")

    assert response.status_code == 200
    items = response.json()
    ticket_ids = {i["ticket_id"] for i in items}
    assert "INC0010085" in ticket_ids
    assert "INC0010084" not in ticket_ids


# ── Conversational configurator chat endpoint ──────────────────────────────────


def test_chat_message_without_ai_key_streams_error_frame(test_client_and_store, monkeypatch):
    """GIVEN no provider key WHEN chatting THEN a graceful error frame is streamed, not a crash."""
    api_client, _store = test_client_and_store
    for provider_key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(provider_key, raising=False)

    response = api_client.post("/api/chat/message", json={"message": "set up SDLC"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    body = response.text
    assert '"type": "session"' in body
    assert '"type": "error"' in body and "Runtime page" in body
    assert '"type": "done"' in body


def test_chat_message_streams_tokens_runs_tool_and_persists(test_client_and_store, monkeypatch):
    """GIVEN a scripted assistant that applies a template THEN tokens stream, the tool runs,
    config changes, and the chat history is persisted for the session."""
    api_client, store = test_client_and_store

    from streaming_llm_client import EVENT_FINAL, EVENT_TEXT_DELTA, EVENT_TOOL_USE

    class _FakeChatClient:
        async def stream_message(self, *, system_prompt, tools, messages):
            # Single tool round: narrate + call apply, then (next turn) confirm.
            if not any(message["role"] == "assistant" for message in messages):
                yield {"type": EVENT_TEXT_DELTA, "text": "Applying the approval template"}
                yield {"type": EVENT_TOOL_USE, "name": "apply_workflow_template"}
                yield {
                    "type": EVENT_FINAL,
                    "stop_reason": "tool_use",
                    "content": [
                        {"type": "text", "text": "Applying the approval template"},
                        {"type": "tool_use", "id": "toolu_1", "name": "apply_workflow_template", "input": {"template_id": "bpa_approval"}},
                    ],
                }
            else:
                yield {"type": EVENT_TEXT_DELTA, "text": "All set."}
                yield {"type": EVENT_FINAL, "stop_reason": "end_turn", "content": [{"type": "text", "text": "All set."}]}

        async def aclose(self):
            pass

    monkeypatch.setattr(
        "streaming_llm_client.build_streaming_client_from_environment", lambda: _FakeChatClient()
    )

    response = api_client.post(
        "/api/chat/message", json={"message": "set up an approval workflow", "session_id": "chat_test_1"}
    )

    assert response.status_code == 200
    body = response.text
    assert '"type": "token"' in body and "Applying the approval template" in body
    assert '"type": "tool"' in body and "apply_workflow_template" in body
    assert "All set." in body
    assert body.rstrip().endswith('data: {"type": "done"}')

    # The tool actually changed the configuration (BPA = straight-through).
    assert store.get_active_config().workflow_blueprint.is_not_ready_path_enabled is False
    # The conversation was persisted for the session.
    persisted = store.get_chat_session("chat_test_1")
    assert [message["role"] for message in persisted] == ["user", "assistant", "user", "assistant"]


# ── Playbook library (read-only) endpoints ────────────────────────────────────


def test_list_playbooks_returns_playbook_one_with_graph(test_client_and_store):
    """GIVEN a seeded store WHEN listing playbooks THEN Playbook #1 is returned with its graph."""
    api_client, _store = test_client_and_store

    response = api_client.get("/api/playbooks")

    assert response.status_code == 200
    playbooks = response.json()
    assert len(playbooks) == 1
    sdlc = playbooks[0]
    assert sdlc["playbook_id"] == "playbook_1_sdlc"
    assert sdlc["is_builtin"] is True
    assert sdlc["trigger"].strip()
    # The renderable graph is present with the intake/validation spine and the DoR branch.
    node_agent_ids = {n["agent_id"] for n in sdlc["graph_spec"]["nodes"] if n["agent_id"]}
    assert {"worker_intake", "worker_validator", "worker_gap", "worker_jira"} <= node_agent_ids
    assert len(sdlc["graph_spec"]["edges"]) > 0


def test_get_playbook_by_id_and_404(test_client_and_store):
    """GIVEN a seeded store WHEN getting a playbook by id THEN it returns, and 404 for unknown ids."""
    api_client, _store = test_client_and_store

    found = api_client.get("/api/playbooks/playbook_1_sdlc")
    assert found.status_code == 200
    assert found.json()["playbook_id"] == "playbook_1_sdlc"

    missing = api_client.get("/api/playbooks/does_not_exist")
    assert missing.status_code == 404


# ── Agent registry (Agent Builder) endpoints ──────────────────────────────────


def test_list_agents_returns_builtin_workers_and_watchers(test_client_and_store):
    """GIVEN a seeded store WHEN listing agents THEN the seven built-in agents are returned."""
    api_client, _store = test_client_and_store
    response = api_client.get("/api/agents")
    assert response.status_code == 200
    agents = response.json()
    agent_ids = {a["agent_id"] for a in agents}
    assert {"worker_intake", "worker_validator", "worker_gap", "worker_jira"} <= agent_ids
    assert {"watcher_servicenow_poller", "watcher_github_pr", "watcher_discord_listener"} <= agent_ids


def test_create_edit_and_delete_custom_agent(test_client_and_store):
    """GIVEN the API WHEN creating, editing, and deleting a custom agent THEN each step persists."""
    api_client, _store = test_client_and_store
    _enable_dev_mode(api_client)  # agent creation is Dev-Mode-gated

    created = api_client.post(
        "/api/agents",
        json={
            "name": "Triage Worker",
            "kind": "worker",
            "description": "Use me to triage low-priority requests.",
            "connectors": ["servicenow"],
            "io_contract": {"inputs": ["ticket_id"], "outputs": ["triage_label"]},
        },
    )
    assert created.status_code == 201
    body = created.json()
    agent_id = body["agent_id"]
    assert body["is_builtin"] is False and body["kind"] == "worker"

    # Edit it.
    edited = api_client.put(
        f"/api/agents/{agent_id}",
        json={"name": "Triage Worker v2", "kind": "worker", "description": "Updated routing text."},
    )
    assert edited.status_code == 200
    assert edited.json()["name"] == "Triage Worker v2"

    # Delete it.
    assert api_client.delete(f"/api/agents/{agent_id}").status_code == 204
    assert api_client.get(f"/api/agents/{agent_id}").status_code == 404


def test_create_agent_rejects_invalid_kind(test_client_and_store):
    """GIVEN an unknown kind WHEN creating an agent THEN the API rejects it (422)."""
    api_client, _store = test_client_and_store
    response = api_client.post(
        "/api/agents",
        json={"name": "Bad", "kind": "supervisor", "description": "nope"},
    )
    assert response.status_code == 422


def test_builtin_agents_cannot_be_deleted(test_client_and_store):
    """GIVEN a built-in agent WHEN deleting it THEN the API protects it (400)."""
    api_client, _store = test_client_and_store
    response = api_client.delete("/api/agents/worker_intake")
    assert response.status_code == 400
    assert api_client.get("/api/agents/worker_intake").status_code == 200


def test_test_validator_agent_runs_offline(test_client_and_store):
    """GIVEN the DoR validator WHEN tested on a sample ticket THEN it returns a real verdict offline."""
    api_client, _store = test_client_and_store
    response = api_client.post(
        "/api/agents/worker_validator/test",
        json={"sample_input": {"title": "Add export button", "description": "Users want CSV export."}},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ran"] is True
    assert "is_ready" in (body["output"] or {})


def test_test_connector_agent_reports_not_offline_testable(test_client_and_store):
    """GIVEN a connector-backed agent WHEN tested THEN it honestly reports no offline path."""
    api_client, _store = test_client_and_store
    response = api_client.post("/api/agents/worker_jira/test", json={"sample_input": {}})
    assert response.status_code == 200
    body = response.json()
    assert body["ran"] is False and body["reason"]


# ── Playbook Builder (draft → approve → library) endpoints ────────────────────


def test_draft_playbook_validates_without_saving(test_client_and_store):
    """GIVEN a valid spec WHEN drafting THEN a graph is returned but the library is unchanged."""
    api_client, store = test_client_and_store
    _enable_dev_mode(api_client)  # playbook authoring is Dev-Mode-gated
    before = len(store.list_playbooks())

    response = api_client.post(
        "/api/playbooks/draft",
        json={
            "name": "Quick Triage",
            "trigger": "Run me when a low-priority request arrives.",
            "description": "Intake then validate.",
            "worker_agent_ids": ["worker_intake", "worker_validator"],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "generated"
    assert len(body["graph_spec"]["nodes"]) >= 3  # two steps + a terminal
    # Draft is NOT persisted.
    assert len(store.list_playbooks()) == before


def test_draft_playbook_rejects_a_watcher_step(test_client_and_store):
    """GIVEN a watcher in the steps WHEN drafting THEN the API rejects it (422)."""
    api_client, _store = test_client_and_store
    _enable_dev_mode(api_client)  # playbook authoring is Dev-Mode-gated
    response = api_client.post(
        "/api/playbooks/draft",
        json={"name": "Bad", "trigger": "run me when", "worker_agent_ids": ["watcher_servicenow_poller"]},
    )
    assert response.status_code == 422


def test_create_then_delete_generated_playbook(test_client_and_store):
    """GIVEN an approved spec WHEN created THEN it joins the library and can be deleted."""
    api_client, store = test_client_and_store
    _enable_dev_mode(api_client)  # playbook authoring is Dev-Mode-gated

    created = api_client.post(
        "/api/playbooks",
        json={
            "name": "Quick Triage",
            "trigger": "Run me when a low-priority request arrives.",
            "worker_agent_ids": ["worker_intake", "worker_validator"],
        },
    )
    assert created.status_code == 201
    playbook_id = created.json()["playbook_id"]
    assert store.get_playbook(playbook_id) is not None  # persisted (the approval)

    assert api_client.delete(f"/api/playbooks/{playbook_id}").status_code == 204
    assert store.get_playbook(playbook_id) is None


def test_builtin_playbook_cannot_be_deleted(test_client_and_store):
    """GIVEN Playbook #1 WHEN deleting it THEN the API protects it (400)."""
    api_client, _store = test_client_and_store
    assert api_client.delete("/api/playbooks/playbook_1_sdlc").status_code == 400


# ── Playbook run (Phase 7: wire + monitor) ─────────────────────────────────────

_RUN_SAMPLE = {"title": "Add CSV export", "description": "As an analyst I want CSV export."}


def test_end_to_end_draft_approve_run(test_client_and_store):
    """The whole chain: draft a playbook of offline workers, approve it, then run it over the registry."""
    api_client, _store = test_client_and_store
    _enable_dev_mode(api_client)  # playbook authoring is Dev-Mode-gated
    spec = {
        "name": "Readiness + clarify",
        "trigger": "Run me to check readiness and ask questions.",
        "worker_agent_ids": ["worker_validator", "worker_gap"],
    }

    # Draft (preview) — not saved.
    assert api_client.post("/api/playbooks/draft", json=spec).status_code == 200
    # Approve (save).
    created = api_client.post("/api/playbooks", json=spec)
    assert created.status_code == 201
    playbook_id = created.json()["playbook_id"]

    # Run it over the registry.
    run = api_client.post(f"/api/playbooks/{playbook_id}/run", json={"sample_input": _RUN_SAMPLE})
    assert run.status_code == 200
    body = run.json()
    assert body["completed"] is True
    statuses = [(s["agent_id"], s["status"]) for s in body["steps"]]
    assert statuses == [("worker_validator", "ran"), ("worker_gap", "ran")]


def test_run_builtin_playbook_one_skips_connectors_offline(test_client_and_store):
    """Running Playbook #1 offline runs the analytical steps and honestly skips the connector steps."""
    api_client, _store = test_client_and_store
    run = api_client.post("/api/playbooks/playbook_1_sdlc/run", json={"sample_input": _RUN_SAMPLE})
    assert run.status_code == 200
    by_agent = {s["agent_id"]: s["status"] for s in run.json()["steps"]}
    assert by_agent["worker_validator"] == "ran"
    assert by_agent["worker_intake"] == "skipped"
    assert run.json()["completed"] is False


def test_run_unknown_playbook_returns_404(test_client_and_store):
    api_client, _store = test_client_and_store
    assert api_client.post("/api/playbooks/nope/run", json={"sample_input": {}}).status_code == 404


def test_test_gap_agent_runs_offline(test_client_and_store):
    """GIVEN the gap worker WHEN tested offline THEN it generates questions (covers the missing_criteria fix)."""
    api_client, _store = test_client_and_store
    response = api_client.post("/api/agents/worker_gap/test", json={"sample_input": _RUN_SAMPLE})
    assert response.status_code == 200
    body = response.json()
    assert body["ran"] is True
    assert "questions" in (body["output"] or {})


# ── Run live (real connectors) endpoint ───────────────────────────────────────


def test_run_live_playbook_uses_live_executors(test_client_and_store, monkeypatch):
    """GIVEN live executors WHEN running a playbook live THEN the connector steps run via them."""
    api_client, _store = test_client_and_store
    _enable_dev_mode(api_client)  # playbook authoring is Dev-Mode-gated
    created = api_client.post(
        "/api/playbooks",
        json={"name": "Live", "trigger": "run me live", "worker_agent_ids": ["worker_validator"]},
    )
    playbook_id = created.json()["playbook_id"]

    def fake_live_executors():
        def run_validator(context):
            return {"summary": "live validated", "output": {"is_ready": False}}
        return {"worker_validator": run_validator}

    monkeypatch.setattr("admin_console_api.build_live_executors_from_environment", fake_live_executors)

    response = api_client.post(
        f"/api/playbooks/{playbook_id}/run-live", json={"sample_input": {"ticket_id": "INC1"}}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["completed"] is True
    assert body["steps"][0]["status"] == "ran" and body["steps"][0]["summary"] == "live validated"


def test_run_live_unknown_playbook_returns_404(test_client_and_store):
    api_client, _store = test_client_and_store
    assert api_client.post("/api/playbooks/nope/run-live", json={"sample_input": {}}).status_code == 404


def test_run_live_returns_503_when_connectors_unconfigured(test_client_and_store, monkeypatch):
    """GIVEN no connector credentials WHEN running live THEN a clear 503 is returned (not a 500)."""
    api_client, _store = test_client_and_store
    _enable_dev_mode(api_client)  # playbook authoring is Dev-Mode-gated
    created = api_client.post(
        "/api/playbooks",
        json={"name": "Live", "trigger": "run me live", "worker_agent_ids": ["worker_validator"]},
    )
    playbook_id = created.json()["playbook_id"]

    def unconfigured():
        raise RuntimeError("ServiceNow instance URL is not configured in environment.")

    monkeypatch.setattr("admin_console_api.build_live_executors_from_environment", unconfigured)

    response = api_client.post(f"/api/playbooks/{playbook_id}/run-live", json={"sample_input": {}})
    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]


# ── Langfuse credential round-trip (masked-secret corruption regression) ─────────


def _build_langfuse_payload(public_key: str = "pk-lf-test", secret_key: str = "sk-lf-secret") -> dict:
    """Build a valid Langfuse config PUT payload."""
    return {
        "is_enabled": True,
        "public_key": public_key,
        "secret_key": secret_key,
        "host": "https://cloud.langfuse.com",
    }


def test_put_langfuse_response_returns_sentinel_not_raw_secret(test_client_and_store):
    """GIVEN a real Langfuse secret typed in WHEN saving THEN the HTTP response returns the
    __KEY_STORED__ sentinel and the raw secret never appears over the wire (no masked partial either)."""
    api_client, store = test_client_and_store
    raw_secret = "sk-lf-super-secret-value-123"
    response = api_client.put("/api/config/langfuse", json=_build_langfuse_payload(secret_key=raw_secret))
    assert response.status_code == 200
    data = response.json()
    assert data["secret_key"] == "__KEY_STORED__"
    assert raw_secret not in _json.dumps(data)
    # The raw secret must be persisted verbatim so connection tests authenticate correctly.
    saved = store.get_active_config()
    assert saved is not None and saved.langfuse is not None
    assert saved.langfuse.secret_key == raw_secret


def test_get_langfuse_returns_sentinel_when_secret_stored(test_client_and_store):
    """GIVEN a stored secret WHEN GET /config/langfuse THEN the secret is the sentinel, never masked."""
    api_client, _store = test_client_and_store
    api_client.put("/api/config/langfuse", json=_build_langfuse_payload(secret_key="sk-lf-abc123"))
    data = api_client.get("/api/config/langfuse").json()
    assert data["secret_key"] == "__KEY_STORED__"
    assert data["public_key"] == "pk-lf-test"


def test_put_langfuse_sentinel_preserves_stored_secret(test_client_and_store):
    """GIVEN a real secret already stored WHEN saving again with the __KEY_STORED__ sentinel
    THEN the stored secret is preserved unchanged (the corruption bug regression guard)."""
    api_client, store = test_client_and_store
    raw_secret = "sk-lf-original-keep-me"
    api_client.put("/api/config/langfuse", json=_build_langfuse_payload(secret_key=raw_secret))

    # Frontend sends the sentinel meaning "keep the stored secret".
    response = api_client.put("/api/config/langfuse", json=_build_langfuse_payload(secret_key="__KEY_STORED__"))
    assert response.status_code == 200
    saved = store.get_active_config()
    assert saved.langfuse.secret_key == raw_secret


def test_put_langfuse_empty_secret_preserves_stored_secret(test_client_and_store):
    """GIVEN a real secret already stored WHEN saving with an EMPTY secret (e.g. operator only edited
    the host) THEN the stored secret is preserved — not silently wiped."""
    api_client, store = test_client_and_store
    raw_secret = "sk-lf-must-survive"
    api_client.put("/api/config/langfuse", json=_build_langfuse_payload(secret_key=raw_secret))

    response = api_client.put("/api/config/langfuse", json=_build_langfuse_payload(secret_key=""))
    assert response.status_code == 200
    saved = store.get_active_config()
    assert saved.langfuse.secret_key == raw_secret


def test_put_langfuse_new_secret_overwrites_stored_secret(test_client_and_store):
    """GIVEN a stored secret WHEN saving a genuinely NEW secret THEN it overwrites the old one."""
    api_client, store = test_client_and_store
    api_client.put("/api/config/langfuse", json=_build_langfuse_payload(secret_key="sk-lf-old"))

    api_client.put("/api/config/langfuse", json=_build_langfuse_payload(secret_key="sk-lf-brand-new"))
    saved = store.get_active_config()
    assert saved.langfuse.secret_key == "sk-lf-brand-new"


# ── Dev Mode gating on creation endpoints ──────────────────────────────────────


def _enable_dev_mode(api_client) -> None:
    """Flip the server-side Dev Mode flag on via the runtime config endpoint."""
    response = api_client.put("/api/config/runtime", json={"dev_mode_enabled": True})
    assert response.status_code == 200
    assert response.json()["dev_mode_enabled"] is True


def test_create_agent_is_forbidden_when_dev_mode_off(test_client_and_store):
    """GIVEN Dev Mode off (default) WHEN creating an agent THEN the endpoint refuses with 403 and a
    generic message that never names Dev Mode."""
    api_client, _store = test_client_and_store
    response = api_client.post(
        "/api/agents", json={"name": "Gated", "kind": "worker", "description": "should not be created"}
    )
    assert response.status_code == 403
    assert "dev mode" not in response.json()["detail"].lower()


def test_create_agent_succeeds_when_dev_mode_on(test_client_and_store):
    """GIVEN Dev Mode on WHEN creating an agent THEN it is created (201)."""
    api_client, _store = test_client_and_store
    _enable_dev_mode(api_client)
    response = api_client.post(
        "/api/agents", json={"name": "Builder Agent", "kind": "worker", "description": "use me to build"}
    )
    assert response.status_code == 201


def test_playbook_draft_and_save_forbidden_when_dev_mode_off(test_client_and_store):
    """GIVEN Dev Mode off WHEN drafting or saving a playbook THEN both endpoints refuse with 403."""
    api_client, _store = test_client_and_store
    payload = {"name": "P", "trigger": "run me", "worker_agent_ids": ["worker_intake"]}
    assert api_client.post("/api/playbooks/draft", json=payload).status_code == 403
    assert api_client.post("/api/playbooks", json=payload).status_code == 403


def test_runtime_config_round_trips_dev_mode_flag(test_client_and_store):
    """GIVEN dev_mode_enabled saved via the runtime endpoint THEN it persists and reads back on."""
    api_client, store = test_client_and_store
    _enable_dev_mode(api_client)
    assert store.get_active_config().runtime.dev_mode_enabled is True
    assert api_client.get("/api/config").json()["runtime"]["dev_mode_enabled"] is True
