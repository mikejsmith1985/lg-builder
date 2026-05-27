"""
Pydantic request and response models for the admin console REST API.

These models validate all inbound data and shape all outbound responses, keeping
the HTTP layer decoupled from the domain dataclasses in admin_console_models.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


# ── Request models ─────────────────────────────────────────────────────────────


class WorkflowRequest(BaseModel):
    """Inbound payload for creating or replacing a named workflow definition."""

    model_config = ConfigDict(str_strip_whitespace=True)

    workflow_name: str = Field(..., min_length=1, description="Unique name that identifies the workflow.")
    description: str = Field(..., min_length=1, description="Human-readable purpose of this workflow.")
    is_active: bool = Field(True, description="Whether the workflow should run automatically.")
    # Accepting rule_set as a raw dict lets WorkflowDefinition.from_dict handle all
    # nested deserialization, keeping validation logic in one place.
    rule_set: dict[str, Any] = Field(..., description="Full WorkflowRuleSetDefinition payload.")
    watchers: list[dict[str, Any]] = Field(
        default_factory=list, description="Watcher definitions embedded in this workflow."
    )
    notification_routes: list[dict[str, Any]] = Field(
        default_factory=list, description="Notification route definitions embedded in this workflow."
    )


class WatcherRequest(BaseModel):
    """Inbound payload for registering or updating a workflow watcher."""

    model_config = ConfigDict(str_strip_whitespace=True)

    watcher_name: str = Field(..., min_length=1, description="Unique name for this watcher.")
    source_system: str = Field(..., min_length=1, description="System this watcher monitors (e.g. ServiceNow).")
    trigger_mode: str = Field(..., min_length=1, description="How the watcher fires (polling, webhook, etc.).")
    trigger_query: str = Field(..., min_length=1, description="Filter expression sent to the source system.")
    is_enabled: bool = Field(True, description="Whether this watcher should run.")
    poll_interval_seconds: float = Field(15.0, gt=0, description="Polling frequency in seconds.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Extra watcher configuration.")


class RouteRequest(BaseModel):
    """Inbound payload for registering or updating a notification route."""

    model_config = ConfigDict(str_strip_whitespace=True)

    route_name: str = Field(..., min_length=1, description="Unique name for this route.")
    channel_type: str = Field("discord_webhook", description="Notification channel type.")
    destination: str = Field(..., min_length=1, description="Webhook URL or destination address.")
    is_enabled: bool = Field(True, description="Whether this route should send notifications.")
    metadata: dict[str, Any] = Field(default_factory=dict, description="Extra route configuration.")


class ApprovalRequest(BaseModel):
    """Inbound payload for approving or rejecting a workflow stop event."""

    model_config = ConfigDict(str_strip_whitespace=True)

    responder_id: str = Field(..., min_length=1, description="Identity of the person making the decision.")
    notes: str = Field("", description="Optional explanation or instructions for the workflow runner.")


# ── Response models ────────────────────────────────────────────────────────────


class WorkflowResponse(BaseModel):
    """Outbound representation of a persisted workflow definition."""

    workflow_name: str
    description: str
    is_active: bool
    version: int
    created_at: str
    updated_at: str
    rule_set: dict[str, Any]
    watchers: list[dict[str, Any]]
    notification_routes: list[dict[str, Any]]


class WatcherResponse(BaseModel):
    """Outbound representation of a persisted watcher."""

    watcher_name: str
    source_system: str
    trigger_mode: str
    trigger_query: str
    is_enabled: bool
    poll_interval_seconds: float
    metadata: dict[str, Any]


class RouteResponse(BaseModel):
    """Outbound representation of a persisted notification route."""

    route_name: str
    channel_type: str
    destination: str
    is_enabled: bool
    metadata: dict[str, Any]


class StopEventResponse(BaseModel):
    """Outbound representation of a workflow stop event with a derived human-readable status."""

    stop_event_id: str
    workflow_name: str
    stop_reason: str
    stop_summary: str
    checkpoint_id: str | None
    requires_response: bool
    # Derived string so UIs display "pending" / "resolved" without interpreting booleans.
    status: str
    created_at: str
    payload: dict[str, Any]


class StatusResponse(BaseModel):
    """Summary of current admin console health for dashboard display."""

    pending_stop_events_count: int
    active_watchers_count: int
    total_workflows_count: int
    total_routes_count: int
