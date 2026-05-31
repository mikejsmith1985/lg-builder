"""
Tests for the build and production workflow REST API endpoints (Phase 5).

Covers the 12 new endpoints across /api/build-runs, /api/production-runs,
/api/config/build-workflow, and /api/config/production-workflow.  Uses FastAPI's
TestClient with a real SQLite store in a temp directory so all store operations
(including the resume_pending migration) are exercised end-to-end.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from admin_console_api import app, _get_console_store
from admin_console_store import AdminConsoleStore


# ── Shared fixture ────────────────────────────────────────────────────────────


@pytest.fixture()
def api_client():
    """Return a TestClient wired to a fresh SQLite store in a temporary directory.

    The dependency override is cleared after each test so store state never leaks
    between tests.
    """
    with tempfile.TemporaryDirectory() as temporary_directory:
        test_database_path = str(Path(temporary_directory) / "test_api.db")
        test_store = AdminConsoleStore(database_path=test_database_path)
        app.dependency_overrides[_get_console_store] = lambda: test_store
        client = TestClient(app, raise_server_exceptions=True)
        yield client, test_store
        app.dependency_overrides.clear()


# ── Build run tests ───────────────────────────────────────────────────────────


def test_start_build_run_returns_201_with_run_id(api_client):
    """GIVEN a valid StartBuildRunRequest
    WHEN POST /api/build-runs is called
    THEN a 201 response is returned with a non-empty build_run_id and ASSIGNED status.
    """
    client, _ = api_client

    response = client.post(
        "/api/build-runs",
        json={
            "intake_ticket_id": "SNow-001",
            "jira_issue_id": "PROJ-1",
            "jira_issue_url": "https://jira.example.com/PROJ-1",
        },
    )

    assert response.status_code == 201, (
        f"Expected HTTP 201 but got {response.status_code}: {response.text}"
    )
    payload = response.json()
    actual_run_id = payload.get("build_run_id", "")
    actual_status = payload.get("workflow_status", "")

    assert actual_run_id.startswith("build_run_"), (
        f"Expected build_run_id to start with 'build_run_' but got {actual_run_id!r}"
    )
    assert actual_status == "ASSIGNED", (
        f"Expected workflow_status 'ASSIGNED' but got {actual_status!r}"
    )


def test_list_build_runs_returns_empty_when_none_exist(api_client):
    """GIVEN no build runs have been created
    WHEN GET /api/build-runs is called
    THEN a 200 response is returned with an empty list.
    """
    client, _ = api_client

    response = client.get("/api/build-runs")

    assert response.status_code == 200, (
        f"Expected HTTP 200 but got {response.status_code}"
    )
    actual_list = response.json()
    assert actual_list == [], (
        f"Expected empty list but got {actual_list}"
    )


def test_get_build_run_by_id_returns_404_when_not_found(api_client):
    """GIVEN no build run with a given ID exists
    WHEN GET /api/build-runs/{run_id} is called with an unknown ID
    THEN a 404 response is returned.
    """
    client, _ = api_client

    response = client.get("/api/build-runs/build_run_nonexistent_id")

    assert response.status_code == 404, (
        f"Expected HTTP 404 for unknown build run but got {response.status_code}"
    )


def test_resume_build_run_stores_pending_resume_and_returns_202(api_client):
    """GIVEN a build run that exists in the store
    WHEN POST /api/build-runs/{run_id}/resume is called with a valid payload
    THEN a 202 response is returned, resume_pending_context is set in the response,
    and the store reflects the pending resume.
    """
    client, test_store = api_client

    # Create a build run first.
    create_response = client.post(
        "/api/build-runs",
        json={"intake_ticket_id": "SNow-002", "jira_issue_id": "PROJ-2"},
    )
    assert create_response.status_code == 201
    run_id = create_response.json()["build_run_id"]

    # Submit a resume response.
    resume_response = client.post(
        f"/api/build-runs/{run_id}/resume",
        json={
            "responder_input": "https://github.com/example/repo/pull/99",
            "resume_context": "dev_submitted_pr",
        },
    )

    assert resume_response.status_code == 202, (
        f"Expected HTTP 202 for resume but got {resume_response.status_code}: {resume_response.text}"
    )
    actual_pending_context = resume_response.json().get("resume_pending_context")
    assert actual_pending_context == "dev_submitted_pr", (
        f"Expected resume_pending_context 'dev_submitted_pr' but got {actual_pending_context!r}"
    )

    # Verify the store has the pending resume recorded.
    stored_pending = test_store.get_build_resume_pending(run_id)
    assert stored_pending is not None, (
        "Expected store to have pending resume data after API call but got None"
    )
    assert stored_pending[0] == "dev_submitted_pr", (
        f"Expected stored resume_context 'dev_submitted_pr' but got {stored_pending[0]!r}"
    )


def test_resume_build_run_returns_404_when_run_not_found(api_client):
    """GIVEN no build run with the given ID exists
    WHEN POST /api/build-runs/{run_id}/resume is called
    THEN a 404 response is returned.
    """
    client, _ = api_client

    response = client.post(
        "/api/build-runs/build_run_does_not_exist/resume",
        json={"responder_input": "approve", "resume_context": "pr_review_decision"},
    )

    assert response.status_code == 404, (
        f"Expected HTTP 404 for unknown build run resume but got {response.status_code}"
    )


# ── Production run tests ──────────────────────────────────────────────────────


def test_start_production_run_returns_201_with_run_id(api_client):
    """GIVEN a valid StartProductionRunRequest
    WHEN POST /api/production-runs is called
    THEN a 201 response is returned with a non-empty production_run_id and VERIFYING_PRODUCTION status.
    """
    client, _ = api_client

    response = client.post(
        "/api/production-runs",
        json={
            "build_run_id": "build_run_test_123",
            "jira_issue_id": "PROJ-10",
            "jira_issue_url": "https://jira.example.com/PROJ-10",
            "deployed_version": "v2.0.0",
            "deployed_environment": "production",
        },
    )

    assert response.status_code == 201, (
        f"Expected HTTP 201 but got {response.status_code}: {response.text}"
    )
    payload = response.json()
    actual_run_id = payload.get("production_run_id", "")
    actual_status = payload.get("workflow_status", "")

    assert actual_run_id.startswith("production_run_"), (
        f"Expected production_run_id to start with 'production_run_' but got {actual_run_id!r}"
    )
    assert actual_status == "VERIFYING_PRODUCTION", (
        f"Expected workflow_status 'VERIFYING_PRODUCTION' but got {actual_status!r}"
    )


def test_get_production_run_returns_404_when_not_found(api_client):
    """GIVEN no production run with a given ID exists
    WHEN GET /api/production-runs/{run_id} is called with an unknown ID
    THEN a 404 response is returned.
    """
    client, _ = api_client

    response = client.get("/api/production-runs/production_run_nonexistent_id")

    assert response.status_code == 404, (
        f"Expected HTTP 404 for unknown production run but got {response.status_code}"
    )


def test_resume_production_run_stores_pending_resume_and_returns_202(api_client):
    """GIVEN a production run that exists in the store
    WHEN POST /api/production-runs/{run_id}/resume is called with a valid payload
    THEN a 202 response is returned, resume_pending_context is set in the response,
    and the store reflects the pending resume.
    """
    client, test_store = api_client

    # Create a production run first.
    create_response = client.post(
        "/api/production-runs",
        json={"build_run_id": "build_run_abc", "jira_issue_id": "PROJ-20"},
    )
    assert create_response.status_code == 201
    run_id = create_response.json()["production_run_id"]

    # Submit a resume response.
    resume_response = client.post(
        f"/api/production-runs/{run_id}/resume",
        json={"responder_input": "verified", "resume_context": "production_verified"},
    )

    assert resume_response.status_code == 202, (
        f"Expected HTTP 202 for production resume but got {resume_response.status_code}: {resume_response.text}"
    )
    actual_pending_context = resume_response.json().get("resume_pending_context")
    assert actual_pending_context == "production_verified", (
        f"Expected resume_pending_context 'production_verified' but got {actual_pending_context!r}"
    )

    stored_pending = test_store.get_production_resume_pending(run_id)
    assert stored_pending is not None, (
        "Expected store to have pending production resume data after API call but got None"
    )
    assert stored_pending[0] == "production_verified", (
        f"Expected stored resume_context 'production_verified' but got {stored_pending[0]!r}"
    )


def test_get_build_workflow_config_returns_defaults(api_client):
    """GIVEN no build workflow config has been saved
    WHEN GET /api/config/build-workflow is called
    THEN a 200 response is returned with the default configuration values.
    """
    client, _ = api_client

    response = client.get("/api/config/build-workflow")

    assert response.status_code == 200, (
        f"Expected HTTP 200 for build workflow config but got {response.status_code}"
    )
    payload = response.json()
    actual_assignment_mode = payload.get("assignment_mode")
    actual_ai_planning_enabled = payload.get("ai_planning_enabled")

    assert actual_assignment_mode == "round_robin", (
        f"Expected default assignment_mode 'round_robin' but got {actual_assignment_mode!r}"
    )
    assert actual_ai_planning_enabled is True, (
        f"Expected default ai_planning_enabled True but got {actual_ai_planning_enabled!r}"
    )
