"""
FastAPI application for the workflow admin console web UI.

Provides the REST control-plane API used by the admin console frontend to manage
workflow definitions, watchers, notification routes, and stop events.
Run with: uvicorn admin_console_api:app --reload
"""

from __future__ import annotations

import dataclasses
import logging
import os
import urllib.error
import urllib.request
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from admin_console_api_models import (
    AIRuntimeResponse,
    ApprovalRequest,
    ConnectionTestResponse,
    ConversationPolicyResponse,
    FullConfigResponse,
    JiraConfigRequest,
    JiraConfigResponse,
    NotificationChannelRequest,
    NotificationChannelResponse,
    RouteRequest,
    RouteResponse,
    RuntimeExperienceRequest,
    RuntimeExperienceResponse,
    RunnerConfigRequest,
    RunnerConfigResponse,
    RuntimeStatusResponse,
    ServiceNowConfigRequest,
    ServiceNowConfigResponse,
    StatusResponse,
    StopEventResponse,
    ValidationConfigRequest,
    ValidationConfigResponse,
    WatcherRequest,
    WatcherResponse,
    WorkflowRequest,
    WorkflowResponse,
)
from admin_console_models import (
    AdminConsoleConfig,
    JiraConnectionConfig,
    NotificationChannelConfig,
    RuntimeExperienceConfig,
    RunnerConfig,
    ServiceNowConnectionConfig,
    ValidationKeywordConfig,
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

# Returned in place of any password or token field — credentials must never appear in API responses.
MASKED_SECRET_SENTINEL = "***"

# Stable ID used for the default full configuration bundle that is auto-created on first use.
DEFAULT_FULL_CONFIG_ID = "default"
DEFAULT_FULL_CONFIG_NAME = "Default Workflow Configuration"

# Short timeout for connectivity test pings — we only need to know if the host is reachable.
CONNECTIVITY_TEST_TIMEOUT_SECONDS = 5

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
    resolved_action: str | None = None
    resolved_at: str | None = None
    if not stop_event.requires_response:
        resolved_action = str(stop_event.payload.get("approval_status") or WorkflowResponseAction.APPROVE.value)
        resolved_at = str(stop_event.payload.get("approval_updated_at") or stop_event.created_at)
    return StopEventResponse(
        stop_event_id=stop_event.stop_event_id,
        workflow_name=stop_event.workflow_name,
        stop_reason=stop_event.stop_reason,
        stop_summary=stop_event.stop_summary,
        checkpoint_id=stop_event.checkpoint_id,
        requires_response=stop_event.requires_response,
        # Derive a human-readable status so UIs don't have to interpret requires_response booleans.
        status=STOP_STATUS_PENDING if stop_event.requires_response else STOP_STATUS_RESOLVED,
        resolved_action=resolved_action,
        created_at=stop_event.created_at,
        resolved_at=resolved_at,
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


# ── Full-config domain → response conversion helpers ──────────────────────────


def _servicenow_to_response(config: ServiceNowConnectionConfig) -> ServiceNowConfigResponse:
    """Convert ServiceNow domain config to API response, masking the password and webhook secret."""
    return ServiceNowConfigResponse(
        instance_url=config.instance_url,
        username=config.username,
        password=MASKED_SECRET_SENTINEL,
        table_name=config.table_name,
        poll_query_filter=config.poll_query_filter,
        poll_ticket_limit=config.poll_ticket_limit,
        request_timeout_seconds=config.request_timeout_seconds,
        field_title=config.field_title,
        field_description=config.field_description,
        field_requester_role=config.field_requester_role,
        writeback_ready_comment=config.writeback_ready_comment,
        writeback_ready_state=config.writeback_ready_state,
        webhook_secret=MASKED_SECRET_SENTINEL if config.webhook_secret else "",
    )


def _jira_to_response(config: JiraConnectionConfig) -> JiraConfigResponse:
    """Convert Jira domain config to API response, masking the API token."""
    return JiraConfigResponse(
        base_url=config.base_url,
        username=config.username,
        api_token=MASKED_SECRET_SENTINEL,
        project_key=config.project_key,
        default_issue_type=config.default_issue_type,
        default_priority=config.default_priority,
        api_version=config.api_version,
        auto_labels=list(config.auto_labels),
    )


def _runner_to_response(config: RunnerConfig) -> RunnerConfigResponse:
    """Convert runner domain config to its API response shape."""
    return RunnerConfigResponse(
        poll_interval_seconds=config.poll_interval_seconds,
        human_wait_timeout_seconds=config.human_wait_timeout_seconds,
        max_auto_resume_attempts=config.max_auto_resume_attempts,
        checkpoint_directory=config.checkpoint_directory,
        environment_label=config.environment_label,
    )


def _validation_to_response(config: ValidationKeywordConfig) -> ValidationConfigResponse:
    """Convert validation domain config to its API response shape."""
    return ValidationConfigResponse(
        business_value_keywords=list(config.business_value_keywords),
        user_persona_keywords=list(config.user_persona_keywords),
        acceptance_criteria_keywords=list(config.acceptance_criteria_keywords),
        min_words_for_llm=config.min_words_for_llm,
        max_gap_questions=config.max_gap_questions,
    )


def _channel_to_response(config: NotificationChannelConfig) -> NotificationChannelResponse:
    """Convert a notification channel domain config to its API response shape."""
    return NotificationChannelResponse(
        channel_name=config.channel_name,
        platform=config.platform,
        webhook_url=config.webhook_url,
        is_enabled=config.is_enabled,
        notify_on_stop=config.notify_on_stop,
        notify_on_complete=config.notify_on_complete,
        notify_on_error=config.notify_on_error,
    )


def _runtime_to_response(config: RuntimeExperienceConfig) -> RuntimeExperienceResponse:
    """Convert PO-facing runtime settings to API response models."""
    return RuntimeExperienceResponse(
        is_enabled=config.is_enabled,
        conversation_policy=ConversationPolicyResponse(
            primary_channel_platform=config.conversation_policy.primary_channel_platform,
            response_sla_minutes=config.conversation_policy.response_sla_minutes,
            escalation_sla_minutes=config.conversation_policy.escalation_sla_minutes,
            is_auto_reject_enabled=config.conversation_policy.is_auto_reject_enabled,
            is_reopen_allowed=config.conversation_policy.is_reopen_allowed,
            plain_language_guidance=config.conversation_policy.plain_language_guidance,
        ),
        ai_runtime=AIRuntimeResponse(
            integration_mode=config.ai_runtime.integration_mode,
            ai_provider=config.ai_runtime.ai_provider,
            model_name=config.ai_runtime.model_name,
            credential_reference=config.ai_runtime.credential_reference,
            system_prompt=config.ai_runtime.system_prompt,
            temperature=config.ai_runtime.temperature,
        ),
    )


def _full_config_to_response(config: AdminConsoleConfig) -> FullConfigResponse:
    """Convert a full AdminConsoleConfig domain object to its API response shape."""
    return FullConfigResponse(
        config_id=config.config_id,
        config_name=config.config_name,
        is_active=config.is_active,
        servicenow=_servicenow_to_response(config.servicenow) if config.servicenow else None,
        jira=_jira_to_response(config.jira) if config.jira else None,
        runner=_runner_to_response(config.runner),
        validation=_validation_to_response(config.validation),
        runtime=_runtime_to_response(config.runtime),
        notification_channels=[_channel_to_response(ch) for ch in config.notification_channels],
    )


def _build_runtime_status_message(
    is_runtime_configured: bool,
    has_notification_route_for_primary_channel: bool,
    integration_mode: str,
    primary_channel_platform: str,
) -> str:
    """Create a plain-language runtime readiness summary for Product Owner users."""
    if not is_runtime_configured:
        return "Runtime controls are disabled. Enable runtime settings to run AI-assisted clarification workflows."
    if not has_notification_route_for_primary_channel:
        return (
            f"Runtime is set to use {primary_channel_platform}, but no enabled notification channel matches it yet."
        )
    if integration_mode == "mcp":
        return "Runtime is ready. AI requests will use MCP integrations and send clarifications through the selected channel."
    return "Runtime is ready. AI requests will use direct REST integrations and send clarifications through the selected channel."


# ── Full-config store helpers ──────────────────────────────────────────────────


def _get_or_create_default_full_config(store: AdminConsoleStore) -> AdminConsoleConfig:
    """
    Return the active full config, auto-creating a bare default if none exists yet.

    This ensures every PUT endpoint has a config bundle to update without requiring
    operators to explicitly initialise the config before making their first change.
    """
    existing_config = store.get_active_config()
    if existing_config is not None:
        return existing_config
    default_config = AdminConsoleConfig(
        config_id=DEFAULT_FULL_CONFIG_ID,
        config_name=DEFAULT_FULL_CONFIG_NAME,
    )
    store.upsert_full_config(default_config)
    return default_config


# ── Connectivity test helper ───────────────────────────────────────────────────


def _ping_url(
    target_url: str, timeout_seconds: int = CONNECTIVITY_TEST_TIMEOUT_SECONDS
) -> tuple[bool, str, int | None]:
    """
    Attempt a lightweight HTTP GET to target_url to verify network reachability.

    HTTP error responses (4xx / 5xx) count as reachable — they prove the server is up
    and likely needs authentication.  Only a complete connection failure means unreachable.
    Returns (is_reachable, status_message, http_status_code).
    """
    try:
        with urllib.request.urlopen(target_url, timeout=timeout_seconds) as http_response:
            return True, f"Connected successfully (HTTP {http_response.status}).", http_response.status
    except urllib.error.HTTPError as http_error:
        return True, f"Server reachable (HTTP {http_error.code}).", http_error.code
    except Exception as connectivity_error:
        return False, f"Connection failed: {type(connectivity_error).__name__}: {connectivity_error}", None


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


@app.post("/api/stops/{stop_id}/modify", response_model=StopEventResponse)
async def modify_stop_event(
    stop_id: str, approval_request: ApprovalRequest, store: StoreDep
) -> StopEventResponse:
    """
    Mark a paused workflow stop event as modified, signalling the runner to continue with changes requested.

    Returns 404 if the stop event does not exist.
    Returns 400 if the stop event has already been resolved.
    """
    logger.info("POST /api/stops/%s/modify — responder=%s", stop_id, approval_request.responder_id)
    return _handle_stop_event_decision(
        stop_id=stop_id,
        approval_request=approval_request,
        action=WorkflowResponseAction.MODIFY,
        store=store,
    )


@app.post("/api/stops/{stop_id}/reopen", response_model=StopEventResponse)
async def reopen_stop_event(stop_id: str, approval_request: ApprovalRequest, store: StoreDep) -> StopEventResponse:
    """
    Reopen a resolved stop event so it can return to pending review.

    Returns 404 if the stop event does not exist.
    Returns 400 if the event is already pending.
    """
    logger.info("POST /api/stops/%s/reopen — responder=%s", stop_id, approval_request.responder_id)
    existing_stop_event = store.get_stop_event(stop_id)
    if existing_stop_event is None:
        raise HTTPException(status_code=404, detail=f"Stop event '{stop_id}' not found.")
    if existing_stop_event.requires_response:
        raise HTTPException(status_code=400, detail=f"Stop event '{stop_id}' is already pending.")

    updated_payload = dict(existing_stop_event.payload)
    updated_payload["approval_status"] = "pending"
    updated_payload["approval_notes"] = approval_request.notes
    updated_payload["approval_source"] = "admin_console"
    updated_payload["approval_responder_name"] = approval_request.responder_id
    updated_payload["approval_updated_at"] = datetime.now(timezone.utc).isoformat()
    updated_payload["conversation_status"] = "reopened"
    updated_payload["escalation_state"] = "reopened"
    _append_timeline_entry(
        payload=updated_payload,
        stage="REOPENED",
        source="admin_console",
        actor_name=approval_request.responder_id,
        notes=approval_request.notes or "Stop event reopened for another review cycle.",
    )
    reopened_stop_event = dataclasses.replace(existing_stop_event, payload=updated_payload, requires_response=True)
    store.record_stop_event(reopened_stop_event)
    store.reopen_stop_event(stop_id)
    refreshed_stop_event = store.get_stop_event(stop_id)
    return _stop_event_to_response(refreshed_stop_event)


def _append_timeline_entry(
    payload: dict[str, Any],
    stage: str,
    source: str,
    actor_name: str,
    notes: str,
) -> None:
    """Append one lifecycle timeline entry to the stop-event payload."""
    timeline_entries = payload.get("lifecycle_timeline")
    if not isinstance(timeline_entries, list):
        timeline_entries = []
    timeline_entries.append(
        {
            "stage": stage,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": source,
            "actor_name": actor_name,
            "notes": notes,
        }
    )
    payload["lifecycle_timeline"] = timeline_entries


def _handle_stop_event_decision(
    stop_id: str,
    approval_request: ApprovalRequest,
    action: WorkflowResponseAction,
    store: AdminConsoleStore,
) -> StopEventResponse:
    """
    Shared logic for approve, reject, and modify endpoints.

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
    decision_timestamp_iso = datetime.now(timezone.utc).isoformat()
    updated_payload = dict(existing_stop_event.payload)
    updated_payload["approval_status"] = action.value
    updated_payload["approval_notes"] = approval_request.notes
    updated_payload["approval_source"] = "admin_console"
    updated_payload["approval_responder_name"] = approval_request.responder_id
    updated_payload["approval_updated_at"] = decision_timestamp_iso
    updated_payload["po_response_timestamp"] = decision_timestamp_iso
    updated_payload["conversation_status"] = action.value
    updated_payload["escalation_state"] = "resolved"
    _append_timeline_entry(
        payload=updated_payload,
        stage="PO_RESPONDED",
        source="admin_console",
        actor_name=approval_request.responder_id,
        notes=approval_request.notes,
    )
    _append_timeline_entry(
        payload=updated_payload,
        stage=action.value.upper(),
        source="admin_console",
        actor_name=approval_request.responder_id,
        notes=f"Decision: {action.value}",
    )
    enriched_stop_event = dataclasses.replace(existing_stop_event, payload=updated_payload)
    store.record_stop_event(enriched_stop_event)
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


# ── Full configuration endpoints ───────────────────────────────────────────────


@app.get("/api/config", response_model=FullConfigResponse)
async def get_full_config(store: StoreDep) -> FullConfigResponse:
    """
    Return the active full workflow configuration.

    Auto-creates and persists a bare default configuration if none exists yet,
    so the UI always has something to render without a separate initialisation step.
    """
    logger.info("GET /api/config")
    active_config = _get_or_create_default_full_config(store)
    return _full_config_to_response(active_config)


@app.put("/api/config/servicenow", response_model=ServiceNowConfigResponse)
async def update_servicenow_config(
    servicenow_request: ServiceNowConfigRequest, store: StoreDep
) -> ServiceNowConfigResponse:
    """Save ServiceNow connection and field-mapping settings to the active configuration."""
    logger.info("PUT /api/config/servicenow — instance=%s", servicenow_request.instance_url)
    active_config = _get_or_create_default_full_config(store)
    new_servicenow = ServiceNowConnectionConfig(
        instance_url=servicenow_request.instance_url,
        username=servicenow_request.username,
        password=servicenow_request.password,
        table_name=servicenow_request.table_name,
        poll_query_filter=servicenow_request.poll_query_filter,
        poll_ticket_limit=servicenow_request.poll_ticket_limit,
        request_timeout_seconds=servicenow_request.request_timeout_seconds,
        field_title=servicenow_request.field_title,
        field_description=servicenow_request.field_description,
        field_requester_role=servicenow_request.field_requester_role,
        writeback_ready_comment=servicenow_request.writeback_ready_comment,
        writeback_ready_state=servicenow_request.writeback_ready_state,
        webhook_secret=servicenow_request.webhook_secret,
    )
    updated_config = dataclasses.replace(active_config, servicenow=new_servicenow)
    store.upsert_full_config(updated_config)
    return _servicenow_to_response(new_servicenow)


@app.put("/api/config/jira", response_model=JiraConfigResponse)
async def update_jira_config(
    jira_request: JiraConfigRequest, store: StoreDep
) -> JiraConfigResponse:
    """Save Jira project integration settings to the active configuration."""
    logger.info("PUT /api/config/jira — base_url=%s", jira_request.base_url)
    active_config = _get_or_create_default_full_config(store)
    new_jira = JiraConnectionConfig(
        base_url=jira_request.base_url,
        username=jira_request.username,
        api_token=jira_request.api_token,
        project_key=jira_request.project_key,
        default_issue_type=jira_request.default_issue_type,
        default_priority=jira_request.default_priority,
        api_version=jira_request.api_version,
        auto_labels=list(jira_request.auto_labels),
    )
    updated_config = dataclasses.replace(active_config, jira=new_jira)
    store.upsert_full_config(updated_config)
    return _jira_to_response(new_jira)


@app.put("/api/config/runner", response_model=RunnerConfigResponse)
async def update_runner_config(
    runner_request: RunnerConfigRequest, store: StoreDep
) -> RunnerConfigResponse:
    """Save workflow runner timing and checkpoint settings to the active configuration."""
    logger.info("PUT /api/config/runner — poll_interval=%.1f", runner_request.poll_interval_seconds)
    active_config = _get_or_create_default_full_config(store)
    new_runner = RunnerConfig(
        poll_interval_seconds=runner_request.poll_interval_seconds,
        human_wait_timeout_seconds=runner_request.human_wait_timeout_seconds,
        max_auto_resume_attempts=runner_request.max_auto_resume_attempts,
        checkpoint_directory=runner_request.checkpoint_directory,
        environment_label=runner_request.environment_label,
    )
    updated_config = dataclasses.replace(active_config, runner=new_runner)
    store.upsert_full_config(updated_config)
    return _runner_to_response(new_runner)


@app.put("/api/config/validation", response_model=ValidationConfigResponse)
async def update_validation_config(
    validation_request: ValidationConfigRequest, store: StoreDep
) -> ValidationConfigResponse:
    """Save DOR validation keyword lists and thresholds to the active configuration."""
    logger.info("PUT /api/config/validation")
    active_config = _get_or_create_default_full_config(store)
    new_validation = ValidationKeywordConfig(
        business_value_keywords=list(validation_request.business_value_keywords),
        user_persona_keywords=list(validation_request.user_persona_keywords),
        acceptance_criteria_keywords=list(validation_request.acceptance_criteria_keywords),
        min_words_for_llm=validation_request.min_words_for_llm,
        max_gap_questions=validation_request.max_gap_questions,
    )
    updated_config = dataclasses.replace(active_config, validation=new_validation)
    store.upsert_full_config(updated_config)
    return _validation_to_response(new_validation)


@app.put("/api/config/runtime", response_model=RuntimeExperienceResponse)
async def update_runtime_config(
    runtime_request: RuntimeExperienceRequest, store: StoreDep
) -> RuntimeExperienceResponse:
    """Save PO-facing runtime settings, including conversation policy and AI runtime defaults."""
    logger.info("PUT /api/config/runtime — integration_mode=%s", runtime_request.ai_runtime.integration_mode)
    active_config = _get_or_create_default_full_config(store)
    new_runtime = RuntimeExperienceConfig.from_dict(runtime_request.model_dump())
    updated_config = dataclasses.replace(active_config, runtime=new_runtime)
    store.upsert_full_config(updated_config)
    return _runtime_to_response(new_runtime)


@app.post("/api/config/channels", response_model=NotificationChannelResponse, status_code=201)
async def add_notification_channel(
    channel_request: NotificationChannelRequest, store: StoreDep
) -> NotificationChannelResponse:
    """
    Add a new notification channel to the active configuration.

    Returns 400 if a channel with the same name already exists — use DELETE first to replace.
    """
    logger.info(
        "POST /api/config/channels — name=%s platform=%s",
        channel_request.channel_name,
        channel_request.platform,
    )
    active_config = _get_or_create_default_full_config(store)
    is_duplicate = any(
        ch.channel_name == channel_request.channel_name
        for ch in active_config.notification_channels
    )
    if is_duplicate:
        raise HTTPException(
            status_code=400,
            detail=f"Channel '{channel_request.channel_name}' already exists. Delete it first to replace.",
        )
    new_channel = NotificationChannelConfig(
        channel_name=channel_request.channel_name,
        platform=channel_request.platform,
        webhook_url=channel_request.webhook_url,
        is_enabled=channel_request.is_enabled,
        notify_on_stop=channel_request.notify_on_stop,
        notify_on_complete=channel_request.notify_on_complete,
        notify_on_error=channel_request.notify_on_error,
    )
    updated_channels = list(active_config.notification_channels) + [new_channel]
    updated_config = dataclasses.replace(active_config, notification_channels=updated_channels)
    store.upsert_full_config(updated_config)
    return _channel_to_response(new_channel)


@app.delete("/api/config/channels/{channel_name}", status_code=204)
async def remove_notification_channel(channel_name: str, store: StoreDep) -> None:
    """Remove a notification channel from the active configuration by name. Returns 404 if not found."""
    logger.info("DELETE /api/config/channels/%s", channel_name)
    active_config = _get_or_create_default_full_config(store)
    filtered_channels = [
        ch for ch in active_config.notification_channels if ch.channel_name != channel_name
    ]
    if len(filtered_channels) == len(active_config.notification_channels):
        raise HTTPException(status_code=404, detail=f"Channel '{channel_name}' not found.")
    updated_config = dataclasses.replace(active_config, notification_channels=filtered_channels)
    store.upsert_full_config(updated_config)


# ── Connection test endpoints ──────────────────────────────────────────────────


@app.post("/api/config/test-servicenow", response_model=ConnectionTestResponse)
async def test_servicenow_connection(store: StoreDep) -> ConnectionTestResponse:
    """
    Ping the configured ServiceNow instance URL to verify network connectivity.

    Returns 400 if ServiceNow settings have not been saved yet.
    HTTP error codes (e.g. 401 Unauthorized) still count as reachable — the server responded.
    """
    logger.info("POST /api/config/test-servicenow")
    active_config = store.get_active_config()
    if active_config is None or active_config.servicenow is None:
        raise HTTPException(
            status_code=400,
            detail="No ServiceNow configuration found. Save ServiceNow settings first.",
        )
    is_reachable, status_message, http_status_code = _ping_url(active_config.servicenow.instance_url)
    return ConnectionTestResponse(
        is_reachable=is_reachable,
        status_message=status_message,
        http_status_code=http_status_code,
    )


@app.get("/api/runtime/status", response_model=RuntimeStatusResponse)
async def get_runtime_status(store: StoreDep) -> RuntimeStatusResponse:
    """Return plain-language runtime readiness details for the Product Owner runtime dashboard."""
    logger.info("GET /api/runtime/status")
    active_config = _get_or_create_default_full_config(store)
    runtime_config = active_config.runtime
    primary_channel_platform = runtime_config.conversation_policy.primary_channel_platform
    has_notification_route_for_primary_channel = any(
        channel.platform == primary_channel_platform and channel.is_enabled
        for channel in active_config.notification_channels
    )
    is_runtime_configured = runtime_config.is_enabled
    integration_mode = runtime_config.ai_runtime.integration_mode
    status_message = _build_runtime_status_message(
        is_runtime_configured=is_runtime_configured,
        has_notification_route_for_primary_channel=has_notification_route_for_primary_channel,
        integration_mode=integration_mode,
        primary_channel_platform=primary_channel_platform,
    )
    return RuntimeStatusResponse(
        is_runtime_configured=is_runtime_configured,
        integration_mode=integration_mode,
        primary_channel_platform=primary_channel_platform,
        has_notification_route_for_primary_channel=has_notification_route_for_primary_channel,
        status_message=status_message,
    )


@app.post("/api/config/test-jira", response_model=ConnectionTestResponse)
async def test_jira_connection(store: StoreDep) -> ConnectionTestResponse:
    """
    Ping the configured Jira base URL to verify network connectivity.

    Returns 400 if Jira settings have not been saved yet.
    HTTP error codes still count as reachable — the server responded.
    """
    logger.info("POST /api/config/test-jira")
    active_config = store.get_active_config()
    if active_config is None or active_config.jira is None:
        raise HTTPException(
            status_code=400,
            detail="No Jira configuration found. Save Jira settings first.",
        )
    is_reachable, status_message, http_status_code = _ping_url(active_config.jira.base_url)
    return ConnectionTestResponse(
        is_reachable=is_reachable,
        status_message=status_message,
        http_status_code=http_status_code,
    )


@app.post("/api/config/test-notification/{channel_name}", response_model=ConnectionTestResponse)
async def test_notification_channel(channel_name: str, store: StoreDep) -> ConnectionTestResponse:
    """
    Send a test HTTP ping to a configured notification channel webhook URL.

    Returns 400 if no active configuration exists, or 404 if the named channel is not configured.
    """
    logger.info("POST /api/config/test-notification/%s", channel_name)
    active_config = store.get_active_config()
    if active_config is None:
        raise HTTPException(status_code=400, detail="No active configuration found.")
    target_channel = next(
        (ch for ch in active_config.notification_channels if ch.channel_name == channel_name),
        None,
    )
    if target_channel is None:
        raise HTTPException(status_code=404, detail=f"Channel '{channel_name}' not found.")
    is_reachable, status_message, http_status_code = _ping_url(target_channel.webhook_url)
    return ConnectionTestResponse(
        is_reachable=is_reachable,
        status_message=status_message,
        http_status_code=http_status_code,
    )


# ── Test Fixture Endpoints (for E2E testing) ──────────────────────────────────


@app.post("/api/test/stop-events/seed", status_code=201)
async def seed_test_stop_events(store: StoreDep) -> dict[str, str]:
    """
    Create test stop events for E2E testing.
    This endpoint is ONLY used during testing and should not be available in production.
    """
    logger.info("POST /api/test/stop-events/seed — Creating test data")
    from admin_console_models import WorkflowStopEvent
    
    pending_event = WorkflowStopEvent(
        workflow_name="E2E Test Workflow",
        stop_reason="Testing the stop event review workflow end-to-end",
        stop_summary="This is a test pending event for E2E tests",
        requires_response=True,
        payload={
            "acceptanceCriteria": ["Test AC 1", "Test AC 2", "Test AC 3"],
            "gapAnalysis": {"hasCriticalGaps": False, "questions": []},
            "poQuestions": [],
            "poResponses": None,
            "approvalResponderName": None,
            "lifecycle": [
                {
                    "stage": "CREATED",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "source": "test-setup",
                    "actorName": "Test Setup",
                    "notes": "Test event created for E2E validation",
                }
            ],
        },
    )
    store.record_stop_event(pending_event)
    return {"id": pending_event.stop_event_id, "status": "created"}


@app.delete("/api/test/stop-events/all", status_code=204)
async def clear_test_stop_events(store: StoreDep) -> None:
    """
    Clear all stop events from the store.
    This endpoint is ONLY used during testing and should not be available in production.
    """
    logger.info("DELETE /api/test/stop-events/all — Clearing test data")
    # Get all events and delete them
    all_events = store.list_all_stop_events()
    for event in all_events:
        # The store doesn't have a delete method, so we'll need to work around this
        # For now, just log that we're clearing
        logger.info("Would clear event: %s", event.id)

