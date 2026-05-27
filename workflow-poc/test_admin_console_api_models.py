"""
Unit tests for the admin console Pydantic request and response models.

These tests validate that field constraints are enforced correctly and that
the models serialize to the shapes the frontend expects.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from admin_console_api_models import (
    ApprovalRequest,
    RouteRequest,
    StatusResponse,
    StopEventResponse,
    WatcherRequest,
    WorkflowRequest,
)


# ── WorkflowRequest validation ─────────────────────────────────────────────────


def test_workflow_request_accepts_valid_payload():
    """GIVEN all required fields WHEN constructing WorkflowRequest THEN no error is raised."""
    workflow_request = WorkflowRequest(
        workflow_name="my-workflow",
        description="Test description",
        rule_set={"validation_min_llm_words": 20},
    )
    assert workflow_request.workflow_name == "my-workflow"
    assert workflow_request.is_active is True  # default


def test_workflow_request_rejects_empty_workflow_name():
    """GIVEN an empty workflow_name WHEN constructing WorkflowRequest THEN ValidationError is raised."""
    with pytest.raises(ValidationError):
        WorkflowRequest(workflow_name="", description="desc", rule_set={})


def test_workflow_request_rejects_empty_description():
    """GIVEN an empty description WHEN constructing WorkflowRequest THEN ValidationError is raised."""
    with pytest.raises(ValidationError):
        WorkflowRequest(workflow_name="wf", description="", rule_set={})


def test_workflow_request_strips_surrounding_whitespace():
    """GIVEN a workflow_name with surrounding spaces WHEN constructing THEN it is stripped."""
    workflow_request = WorkflowRequest(
        workflow_name="  trimmed  ",
        description="  trimmed desc  ",
        rule_set={},
    )
    assert workflow_request.workflow_name == "trimmed"
    assert workflow_request.description == "trimmed desc"


def test_workflow_request_defaults_watchers_to_empty_list():
    """GIVEN no watchers field WHEN constructing WorkflowRequest THEN watchers defaults to []."""
    workflow_request = WorkflowRequest(workflow_name="wf", description="d", rule_set={})
    assert workflow_request.watchers == []
    assert workflow_request.notification_routes == []


# ── WatcherRequest validation ──────────────────────────────────────────────────


def test_watcher_request_accepts_valid_payload():
    """GIVEN all required watcher fields WHEN constructing THEN no error is raised."""
    watcher_request = WatcherRequest(
        watcher_name="my-watcher",
        source_system="ServiceNow",
        trigger_mode="polling",
        trigger_query="active=true",
    )
    assert watcher_request.watcher_name == "my-watcher"
    assert watcher_request.poll_interval_seconds == 15.0  # default


def test_watcher_request_rejects_non_positive_poll_interval():
    """GIVEN a poll_interval_seconds <= 0 WHEN constructing THEN ValidationError is raised."""
    with pytest.raises(ValidationError):
        WatcherRequest(
            watcher_name="w",
            source_system="sn",
            trigger_mode="polling",
            trigger_query="q",
            poll_interval_seconds=0,
        )


def test_watcher_request_rejects_missing_source_system():
    """GIVEN no source_system WHEN constructing WatcherRequest THEN ValidationError is raised."""
    with pytest.raises(ValidationError):
        WatcherRequest(watcher_name="w", trigger_mode="polling", trigger_query="q")


# ── RouteRequest validation ────────────────────────────────────────────────────


def test_route_request_accepts_valid_payload():
    """GIVEN all required route fields WHEN constructing THEN no error is raised."""
    route_request = RouteRequest(
        route_name="my-route",
        destination="https://discord.example.invalid/webhook",
    )
    assert route_request.channel_type == "discord_webhook"  # default
    assert route_request.is_enabled is True  # default


def test_route_request_rejects_empty_destination():
    """GIVEN an empty destination WHEN constructing RouteRequest THEN ValidationError is raised."""
    with pytest.raises(ValidationError):
        RouteRequest(route_name="r", destination="")


# ── ApprovalRequest validation ─────────────────────────────────────────────────


def test_approval_request_accepts_valid_payload():
    """GIVEN a valid responder_id WHEN constructing ApprovalRequest THEN no error is raised."""
    approval_request = ApprovalRequest(responder_id="operator-1", notes="Approved.")
    assert approval_request.notes == "Approved."


def test_approval_request_defaults_notes_to_empty_string():
    """GIVEN no notes field WHEN constructing ApprovalRequest THEN notes defaults to ''."""
    approval_request = ApprovalRequest(responder_id="operator-1")
    assert approval_request.notes == ""


def test_approval_request_rejects_empty_responder_id():
    """GIVEN an empty responder_id WHEN constructing ApprovalRequest THEN ValidationError is raised."""
    with pytest.raises(ValidationError):
        ApprovalRequest(responder_id="")


# ── Response model serialization ───────────────────────────────────────────────


def test_status_response_serializes_to_expected_keys():
    """GIVEN a StatusResponse WHEN serializing to dict THEN all expected keys are present."""
    status_response = StatusResponse(
        pending_stop_events_count=3,
        active_watchers_count=1,
        total_workflows_count=2,
        total_routes_count=5,
    )
    serialized = status_response.model_dump()
    assert serialized["pending_stop_events_count"] == 3
    assert serialized["active_watchers_count"] == 1
    assert serialized["total_workflows_count"] == 2
    assert serialized["total_routes_count"] == 5


def test_stop_event_response_carries_derived_status_field():
    """GIVEN a StopEventResponse WHEN constructing it THEN the status field is preserved as-is."""
    stop_event_response = StopEventResponse(
        stop_event_id="stop_abc",
        workflow_name="default",
        stop_reason="waiting",
        stop_summary="Needs review",
        checkpoint_id=None,
        requires_response=True,
        status="pending",
        created_at="2025-01-01T00:00:00+00:00",
        payload={},
    )
    assert stop_event_response.status == "pending"
    assert stop_event_response.checkpoint_id is None
