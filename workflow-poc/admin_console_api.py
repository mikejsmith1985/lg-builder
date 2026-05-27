"""
FastAPI application for the workflow admin console web UI.

Provides the REST control-plane API used by the admin console frontend to manage
workflow definitions, watchers, notification routes, and stop events.
Run with: uvicorn admin_console_api:app --reload
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from admin_console_api_models import (
    ApprovalRequest,
    RouteRequest,
    RouteResponse,
    StatusResponse,
    StopEventResponse,
    WatcherRequest,
    WatcherResponse,
    WorkflowRequest,
    WorkflowResponse,
)
from admin_console_models import (
    WorkflowDefinition,
    WorkflowNotificationRouteDefinition,
    WorkflowResponseAction,
    WorkflowStopEvent,
    WorkflowStopResponse,
    WorkflowWatcherDefinition,
)
from admin_console_store import AdminConsoleStore

# ── Constants ──────────────────────────────────────────────────────────────────

# Production database lives alongside the rest of the workflow-poc artefacts.
PRODUCTION_DATABASE_PATH = r"C:\ProjectsWin\DBAI\workflow-poc\admin.sqlite3"

# Vite dev server origin added automatically so local frontend development works out of the box.
CORS_DEV_ORIGIN = "http://localhost:5173"

# Sentinel strings for stop-event status filtering — avoids magic string comparisons in endpoints.
STOP_STATUS_PENDING = "pending"
STOP_STATUS_RESOLVED = "resolved"
VALID_STOP_STATUS_VALUES = frozenset({STOP_STATUS_PENDING, STOP_STATUS_RESOLVED})

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

# ── Store lifecycle ────────────────────────────────────────────────────────────

# Module-level store reference populated during application startup.
# Opening a fresh SQLite connection per operation makes this safe to share across requests.
_console_store: AdminConsoleStore | None = None


@asynccontextmanager
async def _application_lifespan(fastapi_app: FastAPI):
    """
    Initialize the admin console store at startup and release it at shutdown.

    Using the lifespan hook (not deprecated @app.on_event) is the FastAPI-recommended
    pattern since version 0.93 for managing startup side-effects.
    """
    global _console_store
    database_path = os.environ.get("ADMIN_CONSOLE_DB_PATH", PRODUCTION_DATABASE_PATH)
    _console_store = AdminConsoleStore(database_path=database_path)
    logger.info("Admin console store initialized at %s", database_path)
    yield
    logger.info("Admin console API shutting down")


def _get_console_store() -> AdminConsoleStore:
    """
    FastAPI dependency that provides the shared admin console store.

    The global reference is set by the lifespan hook.  A RuntimeError here means
    the lifespan did not run — a deployment misconfiguration, not a user error.
    """
    if _console_store is None:
        raise RuntimeError("Admin console store is not initialized — lifespan hook may not have run.")
    return _console_store


# Type alias keeps endpoint signatures readable while preserving full dependency injection.
StoreDep = Annotated[AdminConsoleStore, Depends(_get_console_store)]

# ── Application setup ──────────────────────────────────────────────────────────

# Support comma-separated env var for production deployments with multiple allowed origins.
_cors_origins = os.environ.get("CORS_ALLOWED_ORIGINS", CORS_DEV_ORIGIN).split(",")

app = FastAPI(
    title="Admin Console API",
    version="1.0.0",
    description="Control-plane REST API for the workflow admin console.",
    lifespan=_application_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Domain → response conversion helpers ──────────────────────────────────────


def _workflow_to_response(workflow_definition: WorkflowDefinition) -> WorkflowResponse:
    """Convert a domain WorkflowDefinition to its API response shape."""
    serialized = workflow_definition.to_dict()
    return WorkflowResponse(
        workflow_name=serialized["workflow_name"],
        description=serialized["description"],
        is_active=serialized["is_active"],
        version=serialized["version"],
        created_at=serialized["created_at"],
        updated_at=serialized["updated_at"],
        rule_set=serialized["rule_set"],
        watchers=serialized.get("watchers", []),
        notification_routes=serialized.get("notification_routes", []),
    )


def _watcher_to_response(watcher_definition: WorkflowWatcherDefinition) -> WatcherResponse:
    """Convert a domain WorkflowWatcherDefinition to its API response shape."""
    return WatcherResponse(
        watcher_name=watcher_definition.watcher_name,
        source_system=watcher_definition.source_system,
        trigger_mode=watcher_definition.trigger_mode,
        trigger_query=watcher_definition.trigger_query,
        is_enabled=watcher_definition.is_enabled,
        poll_interval_seconds=watcher_definition.poll_interval_seconds,
        metadata=dict(watcher_definition.metadata),
    )


def _route_to_response(route_definition: WorkflowNotificationRouteDefinition) -> RouteResponse:
    """Convert a domain WorkflowNotificationRouteDefinition to its API response shape."""
    return RouteResponse(
        route_name=route_definition.route_name,
        channel_type=route_definition.channel_type,
        destination=route_definition.destination,
        is_enabled=route_definition.is_enabled,
        metadata=dict(route_definition.metadata),
    )


def _stop_event_to_response(stop_event: WorkflowStopEvent) -> StopEventResponse:
    """Convert a domain WorkflowStopEvent to its API response shape with a derived status string."""
    return StopEventResponse(
        stop_event_id=stop_event.stop_event_id,
        workflow_name=stop_event.workflow_name,
        stop_reason=stop_event.stop_reason,
        stop_summary=stop_event.stop_summary,
        checkpoint_id=stop_event.checkpoint_id,
        requires_response=stop_event.requires_response,
        # Derive a human-readable status so UIs don't have to interpret requires_response booleans.
        status=STOP_STATUS_PENDING if stop_event.requires_response else STOP_STATUS_RESOLVED,
        created_at=stop_event.created_at,
        payload=dict(stop_event.payload),
    )


# ── Request → domain conversion helper ────────────────────────────────────────


def _workflow_request_to_definition(
    workflow_request: WorkflowRequest,
    version: int = 1,
    created_at: str | None = None,
) -> WorkflowDefinition:
    """
    Convert a WorkflowRequest Pydantic model to the domain WorkflowDefinition dataclass.

    Delegates to WorkflowDefinition.from_dict so that nested deserialization and
    default-value logic stays in the domain models layer, not scattered across the API.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    raw_payload = {
        "workflow_name": workflow_request.workflow_name,
        "description": workflow_request.description,
        "is_active": workflow_request.is_active,
        "rule_set": workflow_request.rule_set,
        "watchers": workflow_request.watchers,
        "notification_routes": workflow_request.notification_routes,
        "version": version,
        "created_at": created_at or now_iso,
        "updated_at": now_iso,
    }
    return WorkflowDefinition.from_dict(raw_payload)


# ── Workflow endpoints ─────────────────────────────────────────────────────────


@app.get("/api/workflows", response_model=list[WorkflowResponse])
async def list_workflows(store: StoreDep) -> list[WorkflowResponse]:
    """List all configured workflow definitions."""
    logger.info("GET /api/workflows")
    return [_workflow_to_response(workflow_def) for workflow_def in store.list_workflow_definitions()]


@app.post("/api/workflows", response_model=WorkflowResponse, status_code=201)
async def create_workflow(workflow_request: WorkflowRequest, store: StoreDep) -> WorkflowResponse:
    """
    Create a new workflow definition.

    Returns 400 if a workflow with the same name already exists (use PUT to update),
    or if the rule_set payload cannot be deserialized into a valid WorkflowRuleSetDefinition.
    """
    logger.info("POST /api/workflows — name=%s", workflow_request.workflow_name)
    if store.get_workflow_definition(workflow_request.workflow_name) is not None:
        raise HTTPException(
            status_code=400,
            detail=f"Workflow '{workflow_request.workflow_name}' already exists. Use PUT to update.",
        )
    try:
        workflow_definition = _workflow_request_to_definition(workflow_request)
    except (KeyError, ValueError, TypeError) as deserialization_error:
        raise HTTPException(status_code=400, detail=str(deserialization_error))
    store.upsert_workflow_definition(workflow_definition)
    return _workflow_to_response(workflow_definition)


@app.put("/api/workflows/{workflow_id}", response_model=WorkflowResponse)
async def update_workflow(
    workflow_id: str, workflow_request: WorkflowRequest, store: StoreDep
) -> WorkflowResponse:
    """
    Replace an existing workflow definition.

    The version number is automatically incremented on each successful update so
    external systems can detect configuration drift without comparing full payloads.
    Returns 404 if the workflow does not exist.
    """
    logger.info("PUT /api/workflows/%s", workflow_id)
    existing_workflow = store.get_workflow_definition(workflow_id)
    if existing_workflow is None:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
    try:
        updated_definition = _workflow_request_to_definition(
            workflow_request,
            version=existing_workflow.version + 1,
            # Preserve the original creation timestamp so audit trails are not broken.
            created_at=existing_workflow.created_at,
        )
    except (KeyError, ValueError, TypeError) as deserialization_error:
        raise HTTPException(status_code=400, detail=str(deserialization_error))
    store.upsert_workflow_definition(updated_definition)
    return _workflow_to_response(updated_definition)


@app.delete("/api/workflows/{workflow_id}", status_code=204)
async def delete_workflow(workflow_id: str, store: StoreDep) -> None:
    """Delete a workflow definition by name. Returns 404 if it does not exist."""
    logger.info("DELETE /api/workflows/%s", workflow_id)
    was_deleted = store.delete_workflow_definition(workflow_id)
    if not was_deleted:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")


# ── Watcher endpoints ──────────────────────────────────────────────────────────


@app.get("/api/watchers", response_model=list[WatcherResponse])
async def list_watchers(store: StoreDep) -> list[WatcherResponse]:
    """List all registered workflow watchers."""
    logger.info("GET /api/watchers")
    return [_watcher_to_response(watcher_def) for watcher_def in store.list_watchers()]


@app.post("/api/watchers", response_model=WatcherResponse, status_code=201)
async def create_watcher(watcher_request: WatcherRequest, store: StoreDep) -> WatcherResponse:
    """Register a new workflow watcher."""
    logger.info("POST /api/watchers — name=%s", watcher_request.watcher_name)
    watcher_definition = WorkflowWatcherDefinition(
        watcher_name=watcher_request.watcher_name,
        source_system=watcher_request.source_system,
        trigger_mode=watcher_request.trigger_mode,
        trigger_query=watcher_request.trigger_query,
        is_enabled=watcher_request.is_enabled,
        poll_interval_seconds=watcher_request.poll_interval_seconds,
        metadata=watcher_request.metadata,
    )
    store.upsert_watcher(watcher_definition)
    return _watcher_to_response(watcher_definition)


@app.delete("/api/watchers/{watcher_id}", status_code=204)
async def delete_watcher(watcher_id: str, store: StoreDep) -> None:
    """Remove a watcher by name. Returns 404 if it does not exist."""
    logger.info("DELETE /api/watchers/%s", watcher_id)
    was_deleted = store.delete_watcher(watcher_id)
    if not was_deleted:
        raise HTTPException(status_code=404, detail=f"Watcher '{watcher_id}' not found.")


# ── Notification route endpoints ───────────────────────────────────────────────


@app.get("/api/routes", response_model=list[RouteResponse])
async def list_routes(store: StoreDep) -> list[RouteResponse]:
    """List all configured notification routes."""
    logger.info("GET /api/routes")
    return [_route_to_response(route_def) for route_def in store.list_notification_routes()]


@app.post("/api/routes", response_model=RouteResponse, status_code=201)
async def create_route(route_request: RouteRequest, store: StoreDep) -> RouteResponse:
    """Register a new notification route."""
    logger.info("POST /api/routes — name=%s", route_request.route_name)
    route_definition = WorkflowNotificationRouteDefinition(
        route_name=route_request.route_name,
        channel_type=route_request.channel_type,
        destination=route_request.destination,
        is_enabled=route_request.is_enabled,
        metadata=route_request.metadata,
    )
    store.upsert_notification_route(route_definition)
    return _route_to_response(route_definition)


@app.delete("/api/routes/{route_id}", status_code=204)
async def delete_route(route_id: str, store: StoreDep) -> None:
    """Remove a notification route by name. Returns 404 if it does not exist."""
    logger.info("DELETE /api/routes/%s", route_id)
    was_deleted = store.delete_notification_route(route_id)
    if not was_deleted:
        raise HTTPException(status_code=404, detail=f"Route '{route_id}' not found.")


# ── Stop event endpoints ───────────────────────────────────────────────────────


@app.get("/api/stops", response_model=list[StopEventResponse])
async def list_stop_events(
    store: StoreDep,
    status: str | None = Query(
        None, description="Filter by 'pending' or 'resolved'. Omit to receive all events."
    ),
) -> list[StopEventResponse]:
    """
    List workflow stop events, optionally filtered by resolution status.

    'pending' returns events still awaiting a human decision.
    'resolved' returns events that have been approved or rejected.
    Omit the status parameter to receive all events regardless of state.
    """
    logger.info("GET /api/stops — status=%s", status)
    if status == STOP_STATUS_PENDING:
        stop_events = store.list_pending_stop_events()
    elif status == STOP_STATUS_RESOLVED:
        stop_events = store.list_resolved_stop_events()
    elif status is None:
        stop_events = store.list_all_stop_events()
    else:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid status '{status}'. Valid values: {sorted(VALID_STOP_STATUS_VALUES)}.",
        )
    return [_stop_event_to_response(stop_event) for stop_event in stop_events]


@app.post("/api/stops/{stop_id}/approve", response_model=StopEventResponse)
async def approve_stop_event(
    stop_id: str, approval_request: ApprovalRequest, store: StoreDep
) -> StopEventResponse:
    """
    Approve a paused workflow stop event, signalling the runner that it may continue.

    Returns 404 if the stop event does not exist.
    Returns 400 if the stop event has already been resolved.
    """
    logger.info("POST /api/stops/%s/approve — responder=%s", stop_id, approval_request.responder_id)
    return _handle_stop_event_decision(
        stop_id=stop_id,
        approval_request=approval_request,
        action=WorkflowResponseAction.APPROVE,
        store=store,
    )


@app.post("/api/stops/{stop_id}/reject", response_model=StopEventResponse)
async def reject_stop_event(
    stop_id: str, approval_request: ApprovalRequest, store: StoreDep
) -> StopEventResponse:
    """
    Reject a paused workflow stop event, signalling the runner that it should not continue.

    Returns 404 if the stop event does not exist.
    Returns 400 if the stop event has already been resolved.
    """
    logger.info("POST /api/stops/%s/reject — responder=%s", stop_id, approval_request.responder_id)
    return _handle_stop_event_decision(
        stop_id=stop_id,
        approval_request=approval_request,
        action=WorkflowResponseAction.REJECT,
        store=store,
    )


def _handle_stop_event_decision(
    stop_id: str,
    approval_request: ApprovalRequest,
    action: WorkflowResponseAction,
    store: AdminConsoleStore,
) -> StopEventResponse:
    """
    Shared logic for approve and reject endpoints.

    Extracted to avoid duplication — the only difference between the two endpoints
    is the WorkflowResponseAction value. Records the human decision then resolves the event.
    """
    existing_stop_event = store.get_stop_event(stop_id)
    if existing_stop_event is None:
        raise HTTPException(status_code=404, detail=f"Stop event '{stop_id}' not found.")
    if not existing_stop_event.requires_response:
        raise HTTPException(
            status_code=400,
            detail=f"Stop event '{stop_id}' has already been resolved.",
        )
    stop_response = WorkflowStopResponse(
        stop_event_id=stop_id,
        responder_name=approval_request.responder_id,
        action=action,
        notes=approval_request.notes,
    )
    store.record_stop_response(stop_response)
    store.resolve_stop_event(stop_id)
    resolved_stop_event = store.get_stop_event(stop_id)
    return _stop_event_to_response(resolved_stop_event)


# ── Status endpoint ────────────────────────────────────────────────────────────


@app.get("/api/status", response_model=StatusResponse)
async def get_status(store: StoreDep) -> StatusResponse:
    """
    Return a health summary for the admin console dashboard.

    Aggregates counts from all store tables so the frontend can render a quick
    overview without making four separate API calls.
    """
    logger.info("GET /api/status")
    pending_stop_events = store.list_pending_stop_events()
    all_watchers = store.list_watchers()
    all_workflows = store.list_workflow_definitions()
    all_routes = store.list_notification_routes()
    active_watcher_count = sum(1 for watcher in all_watchers if watcher.is_enabled)
    return StatusResponse(
        pending_stop_events_count=len(pending_stop_events),
        active_watchers_count=active_watcher_count,
        total_workflows_count=len(all_workflows),
        total_routes_count=len(all_routes),
    )
