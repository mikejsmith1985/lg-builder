"""
FastAPI application for the workflow admin console web UI.

Provides the REST control-plane API used by the admin console frontend to manage
workflow definitions, watchers, notification routes, and stop events.
Run with: uvicorn admin_console_api:app --reload
"""

from __future__ import annotations

import base64
import dataclasses
import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from contextlib import asynccontextmanager, AsyncExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from admin_console_api_models import (
    AIConnectionTestRequest,
    AIConnectionTestResponse,
    AIModelsRequest,
    AIModelsResponse,
    AIRuntimeResponse,
    ApprovalRequest,
    ChatMessageRequest,
    ConnectionTestResponse,
    ConversationPolicyResponse,
    FieldMappingConfigRequest,
    FieldMappingConfigResponse,
    FullConfigResponse,
    GitHubConfigRequest,
    GitHubConfigResponse,
    JiraConfigRequest,
    JiraConfigResponse,
    JiraFieldConfigResponse,
    JiraFieldDiscoveryRequest,
    JiraFieldOptionResponse,
    JiraFieldMappingEntryModel,
    NotificationChannelRequest,
    NotificationChannelResponse,
    RouteRequest,
    RouteResponse,
    RuntimeExperienceRequest,
    RuntimeExperienceResponse,
    RunnerConfigRequest,
    RunnerConfigResponse,
    RuntimeStatusResponse,
    ExecutionLogEntryResponse,
    LangfuseConfigRequest,
    LangfuseConfigResponse,
    ServiceNowCloseConfigResponse,
    ServiceNowConfigRequest,
    ServiceNowConfigResponse,
    ServiceNowProvisionPushRequest,
    ServiceNowFieldOptionResponse,
    ServiceNowIssueTypeResponse,
    SetupConfigureLLMRequest,
    SetupStatusResponse,
    SnowReadFieldEntryModel,
    SnowWriteBackFieldEntryModel,
    StatusResponse,
    StopEventResponse,
    LiveScenarioCreateResponse,
    CustomTicketCreateRequest,
    ActionStepModel,
    ValidationConfigRequest,
    ValidationConfigResponse,
    WorkflowBlueprintConfigResponse,
    PipelineEventResponse,
    PipelineWorkItemResponse,
    WorkflowResponse,
    WorkflowDraftRequest,
    WorkflowRunRequest,
    WorkflowRunResponse,
    AgentRecordRequest,
    AgentRecordResponse,
    AgentConfigSchemaResponse,
    AgentConfigUpdateRequest,
    AgentConfigResetRequest,
    AgentTestRequest,
    AgentTestResponse,
    WatcherRequest,
    WatcherResponse,
    FlowRequest,
    FlowResponse,
    CloseLoopLinkItem,
    CloseLoopLinksResponse,
    TriggerHeartbeatItem,
    TriggerStatusResponse,
    RoutingRuleModel,
    NamedWorkflowBlueprintItem,
    WorkflowBlueprintsResponse,
    UpsertNamedWorkflowBlueprintRequest,
)
import asyncio
import uuid

from agent_registry import AgentIoContract, AgentRecord
from agent_config_schema import build_agent_config_schema, prepare_config_override
from agent_test_runner import run_agent_offline
from workflow_builder import build_linear_workflow
from workflow_runner import run_workflow
from live_workflow_executors import build_live_executors_from_environment, ensure_connector_env_from_store
from admin_console_models import (
    ActionStep,
    AdminConsoleConfig,
    FieldMappingConfig,
    GitHubConnectionConfig,
    JiraFieldConfig,
    JiraFieldMappingEntry,
    LangfuseConfig,
    SnowReadFieldEntry,
    SnowWriteBackFieldEntry,
    JiraConnectionConfig,
    NotificationChannelConfig,
    RuntimeExperienceConfig,
    RunnerConfig,
    ServiceNowCloseConfig,
    ServiceNowConnectionConfig,
    ServiceNowIssueTypeConfig,
    ValidationKeywordConfig,
    WorkflowBlueprintConfig,
    WorkflowDefinition,
    WorkflowExecutionLogEntry,
    WorkflowNotificationRouteDefinition,
    WorkflowResponseAction,
    WorkflowStopEvent,
    WorkflowStopResponse,
    WorkflowWatcherDefinition,
)
from connector_action_adapters import (
    ACTION_KIND_CREATE,
)
from github_write_client import GitHubWriteClient, GitHubInstallationTokenProvider
from admin_console_store import AdminConsoleStore, resolve_default_database_path
from checkpointer_factory import (
    build_checkpointer,
    ENV_CHECKPOINTER_BACKEND,
    CHECKPOINTER_BACKEND_POSTGRES,
)
from langgraph.checkpoint.base import BaseCheckpointSaver
from sim_hitl_e2e import SIM_HITL_E2E_CORRELATION_ID

# ── Constants ──────────────────────────────────────────────────────────────────

# Vite dev server origin added automatically so local frontend development works out of the box.
CORS_DEV_ORIGIN = "http://localhost:5173"

# Path to the pre-built static diagram viewer — the docs/ folder committed in the repo root.
# In Docker the DIAGRAMS_VIEWER_DIR env var overrides this (set to /app/docs by the Dockerfile)
# so the path is correct regardless of where the working directory is.
DIAGRAMS_VIEWER_STATIC_DIR = Path(
    os.environ.get("DIAGRAMS_VIEWER_DIR") or str(Path(__file__).parent.parent / "docs")
)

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
# Longer timeout for incident creation calls — ServiceNow dev instances can take 15–20s to respond
# to authenticated POST requests, especially after a period of low activity.
INCIDENT_CREATION_TIMEOUT_SECONDS = 25
SERVICENOW_FIELD_DISCOVERY_LIMIT = 200
LIVE_TEST_SCENARIO_READY_PATH = "ready_path"
LIVE_TEST_SCENARIO_HITL_PATH = "hitl_path"
# Escalation path: reuses the vague (not-ready) ticket so the run reaches the Product Owner pause,
# but it is meant to be left UNANSWERED so the response SLA breaches and the checkpoint escalates to
# "Blocked — senior review" (posting to the escalation channel). Escalation is a production feature;
# SimHITL is only the local stand-in for the silent human, so this scenario exercises the real path.
LIVE_TEST_SCENARIO_ESCALATION_PATH = "escalation_path"
# Production-defect path: a fully-specified incident shaped like the production-monitoring watcher's
# auto-raised defect ("[Auto-detected] …"). It passes Definition-of-Ready (no intake HITL), flows
# straight through intake → Jira → build → deploy, and — because the default blueprint carries the
# deferred Close step — the originating ServiceNow incident is auto-closed when the fix's Jira reaches
# Done. Proves the "second loop": a defect ticket that resolves when the production bug is fixed.
LIVE_TEST_SCENARIO_PRODUCTION_DEFECT = "production_defect"
SUPPORTED_LIVE_TEST_SCENARIOS = frozenset(
    {
        LIVE_TEST_SCENARIO_READY_PATH,
        LIVE_TEST_SCENARIO_HITL_PATH,
        LIVE_TEST_SCENARIO_ESCALATION_PATH,
        LIVE_TEST_SCENARIO_PRODUCTION_DEFECT,
    }
)

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

# ── Store lifecycle ────────────────────────────────────────────────────────────

# Module-level store reference populated during application startup.
# Opening a fresh SQLite connection per operation makes this safe to share across requests.
_console_store: AdminConsoleStore | None = None

# Module-level monitoring store references — shared with the continuous runner via the same DB file.
# Populated during startup; None until initialized (endpoints return empty responses when None).
_jira_snow_link_registry: "SQLiteJiraSnowLinkRegistry | None" = None
_trigger_heartbeat_store: "TriggerHeartbeatStore | None" = None

# Optional LangGraph checkpoint reader — connected when LANGGRAPH_CHECKPOINTER_BACKEND=postgres.
# Enables the checkpoint-timeline and replay endpoints without requiring SQLite file access.
_checkpoint_reader: "BaseCheckpointSaver | None" = None
_checkpoint_resource_stack: AsyncExitStack | None = None


@asynccontextmanager
async def _application_lifespan(fastapi_app: FastAPI):
    """
    Initialize the admin console store at startup and release it at shutdown.

    Using the lifespan hook (not deprecated @app.on_event) is the FastAPI-recommended
    pattern since version 0.93 for managing startup side-effects.
    """
    global _console_store, _jira_snow_link_registry, _trigger_heartbeat_store
    global _checkpoint_reader, _checkpoint_resource_stack
    database_path = resolve_default_database_path()
    _console_store = AdminConsoleStore(database_path=database_path)
    logger.info("Admin console store initialized at %s", database_path)
    # Initialize the monitoring stores using the same workflow_state DB the runner writes to.
    try:
        from close_loop_trigger import SQLiteJiraSnowLinkRegistry
        from trigger_heartbeat_store import TriggerHeartbeatStore
        _workflow_state_db_path = _resolve_workflow_state_db_path()
        _jira_snow_link_registry = SQLiteJiraSnowLinkRegistry(database_path=_workflow_state_db_path)
        _trigger_heartbeat_store = TriggerHeartbeatStore(database_path=_workflow_state_db_path)
        logger.info("Monitoring stores initialized at %s", _workflow_state_db_path)
    except Exception as monitor_init_error:
        logger.warning("Could not initialize monitoring stores: %s", monitor_init_error)
    # Pre-populate ServiceNow and Jira settings from environment secrets so the console works on a
    # cold start of the ephemeral-database deployment instead of showing empty, unusable forms.
    try:
        _seed_servicenow_config_from_environment(_console_store)
    except Exception as seed_error:
        logger.warning("Could not seed ServiceNow config from environment: %s", seed_error)
    try:
        _seed_jira_config_from_environment(_console_store)
    except Exception as seed_error:
        logger.warning("Could not seed Jira config from environment: %s", seed_error)
    try:
        _seed_langfuse_config_from_environment(_console_store)
    except Exception as seed_error:
        logger.warning("Could not seed Langfuse config from environment: %s", seed_error)
    try:
        _seed_github_config_from_environment(_console_store)
    except Exception as seed_error:
        logger.warning("Could not seed GitHub build-workflow config from environment: %s", seed_error)
    try:
        _seed_ops_notification_route_from_environment(_console_store)
    except Exception as seed_error:
        logger.warning("Could not seed ops notification route from environment: %s", seed_error)
    # Optional: connect to Postgres checkpoint store so the timeline endpoints can read
    # LangGraph run history without touching the SQLite files owned by the runners.
    _checkpoint_resource_stack = AsyncExitStack()
    if os.getenv(ENV_CHECKPOINTER_BACKEND) == CHECKPOINTER_BACKEND_POSTGRES:
        try:
            _checkpoint_reader = await _checkpoint_resource_stack.enter_async_context(
                build_checkpointer()
            )
            logger.info("Checkpoint reader connected (Postgres backend)")
        except Exception as cp_err:
            logger.warning("Checkpoint reader not available: %s", cp_err)
    # Background drainer: periodically start any queued member-test runs that now fit under the cap.
    # Catches the cross-process case where the runner's expiry sweep frees a slot (the trigger/callback
    # drains cover the common cases). No-op when no executor is configured.
    async def _repo_run_drainer_loop() -> None:
        while True:
            await asyncio.sleep(float(os.getenv("REPO_TEST_DRAIN_INTERVAL_SECONDS", "5")))
            try:
                if _console_store is not None:
                    _drain_repo_run_queue(_console_store)
            except Exception as drain_error:  # pragma: no cover - defensive
                logger.warning("repo-run drainer tick failed: %s", drain_error)

    _repo_run_drainer_task = asyncio.create_task(_repo_run_drainer_loop())
    yield
    _repo_run_drainer_task.cancel()
    _checkpoint_reader = None
    await _checkpoint_resource_stack.aclose()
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


def _workflow_to_response(workflow_definition: WorkflowDefinition) -> FlowResponse:
    """Convert a domain WorkflowDefinition to its API response shape."""
    serialized = workflow_definition.to_dict()
    return FlowResponse(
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
    workflow_request: FlowRequest,
    version: int = 1,
    created_at: str | None = None,
) -> WorkflowDefinition:
    """
    Convert a FlowRequest Pydantic model to the domain WorkflowDefinition dataclass.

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
        poll_ticket_limit=config.poll_ticket_limit,
        request_timeout_seconds=config.request_timeout_seconds,
        webhook_secret=MASKED_SECRET_SENTINEL if config.webhook_secret else "",
        issue_types=[
            ServiceNowIssueTypeResponse(
                issue_type_name=it.issue_type_name,
                table_name=it.table_name,
                poll_query_filter=it.poll_query_filter,
                writeback_ready_comment=it.writeback_ready_comment,
                writeback_ready_state=it.writeback_ready_state,
                selected_fields=list(it.selected_fields),
                display_field_names=list(it.display_field_names),
            )
            for it in config.issue_types
        ],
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
        field_configs=[JiraFieldConfigResponse(**f.to_dict()) for f in config.field_configs],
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
        dor_llm_prompt=config.dor_llm_prompt,
        gap_question_prompt=config.gap_question_prompt,
    )


def _action_steps_to_response(action_steps: list[ActionStep]) -> list[ActionStepModel]:
    """Convert domain action steps to their API response shape."""
    return [
        ActionStepModel(
            instance_id=action_step.instance_id,
            action_kind=action_step.action_kind,
            connector=action_step.connector,
            config=dict(action_step.config),
        )
        for action_step in action_steps
    ]


def _workflow_blueprint_to_response(config: WorkflowBlueprintConfig) -> WorkflowBlueprintConfigResponse:
    """Convert workflow blueprint domain config to its API response shape."""
    return WorkflowBlueprintConfigResponse(
        pipeline_steps=list(config.pipeline_steps),
        is_not_ready_path_enabled=config.is_not_ready_path_enabled,
        ready_path_steps=list(config.ready_path_steps),
        not_ready_path_steps=list(config.not_ready_path_steps),
        action_steps=_action_steps_to_response(config.action_steps),
        warnings=_collect_action_step_warnings(config.action_steps),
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
        notify_on_trigger_error=getattr(config, "notify_on_trigger_error", False),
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
            multi_response_policy=config.conversation_policy.multi_response_policy,
            plain_language_guidance=config.conversation_policy.plain_language_guidance,
            sim_hitl_enabled=config.conversation_policy.sim_hitl_enabled,
            sim_hitl_webhook_url=config.conversation_policy.sim_hitl_webhook_url,
            sim_hitl_testbot_responds=config.conversation_policy.sim_hitl_testbot_responds,
            sim_hitl_bossbot_responds=config.conversation_policy.sim_hitl_bossbot_responds,
            escalation_channel_webhook_url=config.conversation_policy.escalation_channel_webhook_url,
        ),
        ai_runtime=AIRuntimeResponse(
            integration_mode=config.ai_runtime.integration_mode,
            ai_provider=config.ai_runtime.ai_provider,
            model_name=config.ai_runtime.model_name,
            # Return the sentinel so the raw key is never sent over the wire.
            credential_reference=(
                _STORED_KEY_SENTINEL
                if config.ai_runtime.credential_reference.startswith(_STORED_RAW_KEY_PREFIX)
                else config.ai_runtime.credential_reference
            ),
            system_prompt=config.ai_runtime.system_prompt,
            temperature=config.ai_runtime.temperature,
        ),
        dev_mode_enabled=config.dev_mode_enabled,
    )


def _is_dev_mode_enabled(store: "AdminConsoleStore") -> bool:
    """Return the active Dev Mode flag (server-config source of truth), defaulting to OFF.

    Gated/builder features (agent + workflow creation) read this so they stay hidden/declined in a
    normal demo. Deliberately fail-safe: any error or missing config means Dev Mode is OFF.
    """
    try:
        active_config = store.get_active_config()
        return bool(active_config is not None and active_config.runtime is not None
                    and active_config.runtime.dev_mode_enabled)
    except Exception:
        return False


# Operator-facing message when a Dev-Mode-gated capability is reached while the flag is off.
# Intentionally generic — it never names "Dev Mode", so the hidden capability isn't advertised.
_DEV_MODE_GATED_DETAIL = "That action isn't available in this environment."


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
        workflow_blueprint=_workflow_blueprint_to_response(config.workflow_blueprint),
        notification_channels=[_channel_to_response(ch) for ch in config.notification_channels],
        servicenow_close=ServiceNowCloseConfigResponse(
            jira_done_statuses=list(config.servicenow_close.jira_done_statuses),
            snow_close_state=config.servicenow_close.snow_close_state,
            snow_close_code=config.servicenow_close.snow_close_code,
            close_comment=config.servicenow_close.close_comment,
        ),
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


def _seed_servicenow_config_from_environment(store: AdminConsoleStore) -> None:
    """Seed the ServiceNow connection config from environment secrets when none is configured.

    The cloud deployment uses an ephemeral database, so ServiceNow settings an operator would
    normally enter in the UI do not survive a cold start — leaving the console with an empty form
    and failing field-label loads. When the active config has no ServiceNow credentials but the
    runtime environment provides them, this seeds the config so the console works on every cold
    start. Prefers the dev-admin credentials. No-op when already configured or when the
    environment has no credentials.
    """
    active_config = store.get_active_config()
    if (
        active_config is not None
        and active_config.servicenow is not None
        and active_config.servicenow.username.strip()
    ):
        return  # already configured (operator-entered this session, or a persisted database)

    # Prefer the clean instance base URL and the admin credentials; fall back to the service account.
    instance_url = (os.getenv("SERVICE_NOW_INSTANCE_URL") or os.getenv("SNOW_DEV_ADMIN_URL") or "").strip()
    username = (os.getenv("SNOW_DEV_ADMIN_USERNAME") or os.getenv("SERVICE_NOW_USERNAME") or "").strip()
    password = (os.getenv("SNOW_DEV_ADMIN_PASSWORD") or os.getenv("SERVICE_NOW_PASSWORD") or "").strip()
    if not (instance_url and username and password):
        return  # nothing to seed

    base_config = active_config or AdminConsoleConfig(
        config_id=DEFAULT_FULL_CONFIG_ID, config_name=DEFAULT_FULL_CONFIG_NAME
    )
    # The webhook secret authenticates the ServiceNow push trigger (POST /api/webhooks/servicenow).
    # Seeding it from the environment makes the push path survive the ephemeral-DB cold start, the
    # same way the connection creds do — otherwise scale-to-zero would lose it on every restart.
    webhook_secret = (os.getenv("SERVICE_NOW_WEBHOOK_SECRET") or "").strip()
    seeded_servicenow = ServiceNowConnectionConfig(
        instance_url=instance_url, username=username, password=password, webhook_secret=webhook_secret
    )
    store.upsert_full_config(dataclasses.replace(base_config, servicenow=seeded_servicenow))
    logger.info(
        "Seeded ServiceNow connection config from environment (instance=%s, username=%s, webhook_secret=%s).",
        instance_url,
        username,
        "set" if webhook_secret else "unset",
    )


def _seed_jira_config_from_environment(store: AdminConsoleStore) -> None:
    """Seed the Jira connection config from environment secrets when none is configured.

    Like the ServiceNow seed, this lets the ephemeral-database deployment work on a cold start:
    without it the Jira settings an operator enters in the UI are lost on restart and the workflow
    cannot create issues. No-op when already configured or when the environment lacks credentials.
    """
    active_config = store.get_active_config()
    if (
        active_config is not None
        and active_config.jira is not None
        and active_config.jira.api_token.strip()
    ):
        return  # already configured (operator-entered this session, or a persisted database)

    base_url = (os.getenv("JIRA_BASE_URL") or "").strip()
    username = (os.getenv("JIRA_USERNAME") or "").strip()
    api_token = (os.getenv("JIRA_API_TOKEN") or "").strip()
    if not (base_url and username and api_token):
        return  # nothing to seed

    base_config = active_config or AdminConsoleConfig(
        config_id=DEFAULT_FULL_CONFIG_ID, config_name=DEFAULT_FULL_CONFIG_NAME
    )
    # Only override the project key when the environment supplies one; otherwise keep the model default.
    project_key = (os.getenv("JIRA_PROJECT_KEY") or "").strip()
    jira_connection_kwargs = {"base_url": base_url, "username": username, "api_token": api_token}
    if project_key:
        jira_connection_kwargs["project_key"] = project_key
    seeded_jira = JiraConnectionConfig(**jira_connection_kwargs)
    store.upsert_full_config(dataclasses.replace(base_config, jira=seeded_jira))
    logger.info(
        "Seeded Jira connection config from environment (base_url=%s, username=%s, project_key=%s).",
        base_url,
        username,
        project_key or "SDLC (default)",
    )


def _seed_langfuse_config_from_environment(store: AdminConsoleStore) -> None:
    """Seed Langfuse observability credentials from environment secrets on cold start.

    Reads LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, and optionally LANGFUSE_HOST.
    No-op when already configured or when credentials are absent from the environment.
    """
    from observability import LANGFUSE_PUBLIC_KEY_ENV_NAME, LANGFUSE_SECRET_KEY_ENV_NAME, LANGFUSE_HOST_ENV_NAME, LANGFUSE_DEFAULT_HOST
    active_config = store.get_active_config()
    if (
        active_config is not None
        and active_config.langfuse is not None
        and active_config.langfuse.secret_key.strip()
    ):
        return  # already configured

    public_key = (os.getenv(LANGFUSE_PUBLIC_KEY_ENV_NAME) or "").strip()
    secret_key = (os.getenv(LANGFUSE_SECRET_KEY_ENV_NAME) or "").strip()
    if not (public_key and secret_key):
        return  # nothing to seed

    host = (os.getenv(LANGFUSE_HOST_ENV_NAME) or LANGFUSE_DEFAULT_HOST).strip()
    base_config = active_config or AdminConsoleConfig(
        config_id=DEFAULT_FULL_CONFIG_ID, config_name=DEFAULT_FULL_CONFIG_NAME
    )
    seeded = LangfuseConfig(is_enabled=True, public_key=public_key, secret_key=secret_key, host=host)
    store.upsert_full_config(dataclasses.replace(base_config, langfuse=seeded))
    logger.info("Seeded Langfuse config from environment (host=%s).", host)


def _seed_github_config_from_environment(store: AdminConsoleStore) -> None:
    """Seed the GitHub build-workflow credentials from environment secrets on cold start.

    Like the ServiceNow/Jira seeds, this keeps the ephemeral-database deployment working on a
    cold start: the GitHub token/repo an operator would enter on the Config page do not survive a
    scale-to-zero restart, and without them the build runner cannot poll for the developer's PR.
    Reads GITHUB_API_TOKEN (or GITHUB_TOKEN / GH_TOKEN), GITHUB_REPO_URL, and optionally
    GITHUB_BRANCH_PATTERN. No-op when a token is already configured or absent from the environment.
    """
    existing = store.get_build_workflow_config()
    if existing.github_api_token.strip():
        return  # already configured (operator-entered this session, or a persisted database)

    api_token = (
        os.getenv("GITHUB_API_TOKEN") or os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN") or ""
    ).strip()
    repo_url = (os.getenv("GITHUB_REPO_URL") or os.getenv("GITHUB_REPOSITORY_URL") or "").strip()
    if not api_token:
        return  # the token is the credential that cannot be entered any other way on cold start

    branch_pattern = (os.getenv("GITHUB_BRANCH_PATTERN") or "").strip()
    seed_kwargs: dict[str, Any] = {"github_api_token": api_token}
    if repo_url:
        seed_kwargs["github_repo_url"] = repo_url
    if branch_pattern:
        seed_kwargs["github_branch_pattern"] = branch_pattern
    store.save_build_workflow_config(dataclasses.replace(existing, **seed_kwargs))
    logger.info(
        "Seeded GitHub build-workflow config from environment (repo=%s).",
        repo_url or existing.github_repo_url or "(none)",
    )


def _resolve_workflow_state_db_path() -> str:
    """Return the path to the workflow_state SQLite DB that the continuous runner writes to."""
    checkpoint_dir = os.getenv("HITL_CHECKPOINTS_DIRECTORY", ".hitl_checkpoints")
    return os.path.join(checkpoint_dir, "workflow_state.sqlite3")


def _seed_ops_notification_route_from_environment(store: AdminConsoleStore) -> None:
    """Seed a 'poc-ops' infrastructure alert channel from OPS_WEBHOOK_URL environment variable.

    When OPS_WEBHOOK_URL is set, this ensures the console always has an ops channel that fires
    on trigger errors — no manual UI setup required on each cold start. The channel is created
    with notify_on_trigger_error=True and all other events disabled so it stays quiet except for
    infrastructure failures. If a channel named 'poc-ops' already exists, this is a no-op.
    """
    ops_webhook_url = os.getenv("OPS_WEBHOOK_URL", "").strip()
    if not ops_webhook_url:
        return
    active_config = _get_or_create_default_full_config(store)
    already_seeded = any(ch.channel_name == "poc-ops" for ch in active_config.notification_channels)
    if already_seeded:
        return
    from admin_console_models import NotificationChannelConfig
    ops_channel = NotificationChannelConfig(
        channel_name="poc-ops",
        platform="discord",
        webhook_url=ops_webhook_url,
        is_enabled=True,
        notify_on_stop=False,
        notify_on_complete=False,
        notify_on_error=False,
        notify_on_trigger_error=True,
    )
    updated_channels = list(active_config.notification_channels) + [ops_channel]
    updated_config = dataclasses.replace(active_config, notification_channels=updated_channels)
    store.upsert_full_config(updated_config)
    logger.info("Seeded ops notification channel 'poc-ops' from OPS_WEBHOOK_URL.")


def _collect_action_step_warnings(action_steps: list[ActionStepModel]) -> list[str]:
    """Return soft dependency hints: a Writeback/Close whose connector was never Created first.

    This is advisory, not blocking — an operator may legitimately write back to the originating
    ServiceNow ticket that no Create in this flow produced. The warning just nudges them to check.
    """
    warnings: list[str] = []
    connectors_with_a_create: set[str] = set()
    for action_step in action_steps:
        if action_step.action_kind == ACTION_KIND_CREATE:
            connectors_with_a_create.add(action_step.connector)
            continue
        if action_step.connector not in connectors_with_a_create:
            warnings.append(
                f"'{action_step.action_kind} → {action_step.connector}' has no preceding "
                f"'create → {action_step.connector}' in this flow — confirm the target already exists."
            )
    return warnings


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


def _authenticated_check(
    target_url: str,
    headers: dict[str, str],
    timeout_seconds: int = CONNECTIVITY_TEST_TIMEOUT_SECONDS,
) -> tuple[bool, str, int | None]:
    """Make an AUTHENTICATED GET and report whether the credentials actually work.

    Unlike _ping_url (which treats any HTTP response — including 401 — as "reachable"), this
    distinguishes auth failures: a 401/403 means the credentials are wrong and the test FAILS, so a
    misconfigured connection can't show a misleading green "Connected". Returns
    (is_ok, status_message, http_status_code).
    """
    http_request = urllib.request.Request(target_url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(http_request, timeout=timeout_seconds) as http_response:
            return True, f"Authenticated successfully (HTTP {http_response.status}).", http_response.status
    except urllib.error.HTTPError as http_error:
        if http_error.code in (401, 403):
            return (
                False,
                f"Authentication failed (HTTP {http_error.code}) — the stored credentials were rejected. "
                "Re-enter and save valid credentials.",
                http_error.code,
            )
        return False, f"Server reachable but returned HTTP {http_error.code}.", http_error.code
    except Exception as connectivity_error:
        return False, f"Connection failed: {type(connectivity_error).__name__}: {connectivity_error}", None


# ── AI provider connection test helpers ───────────────────────────────────────

# Version-qualifier suffixes that providers append to their model names (e.g. "preview",
# "beta") that do NOT indicate a different model tier.  Any segment NOT in this set and
# NOT purely numeric is treated as a tier indicator (e.g. "mini", "flash", "turbo") and
# causes the model-match check to fail.
_ALLOWED_VERSION_SUFFIX_SEGMENTS: frozenset[str] = frozenset(
    {"preview", "exp", "experimental", "latest", "stable", "beta", "rc"}
)

# Allowlisted env var names for each supported provider.  This prevents a crafted
# credential_reference value from exfiltrating unrelated secrets from the environment.
_PROVIDER_CREDENTIAL_ENV_VAR: dict[str, str] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "gemini": "GEMINI_API_KEY",
}

# Prefix used when a raw API key is stored obfuscated (base64) in SQLite so it is
# never persisted in plaintext and never surfaced in logs.
_STORED_RAW_KEY_PREFIX: str = "RAW_KEY:"

# Sentinel returned to the frontend when a raw key is stored.  The frontend sends
# this value back on save to signal "preserve the existing key unchanged".
_STORED_KEY_SENTINEL: str = "__KEY_STORED__"

# Timeout used for all AI provider test requests — long enough for cold starts but
# short enough that the UI does not appear frozen.
_AI_TEST_TIMEOUT_SECONDS: int = 20


def _models_match(configured_model: str, actual_model: str) -> bool:
    """Return True if actual_model is the same model tier as configured_model.

    Providers often append date stamps or qualifier labels to the name they return
    (e.g. "claude-sonnet-4-5-20251101" for "claude-sonnet-4.5"), so those are
    allowed.  Genuine tier changes such as "gpt-4.1" → "gpt-4.1-mini" are blocked
    because "mini" is not in the allowed qualifier list.
    """
    configured_normalized = configured_model.lower().replace(".", "-")
    actual_normalized = actual_model.lower().replace(".", "-")

    if configured_normalized == actual_normalized:
        return True

    # The actual model must start with the configured name followed immediately by a hyphen.
    if not actual_normalized.startswith(configured_normalized + "-"):
        return False

    suffix = actual_normalized[len(configured_normalized) + 1:]
    # Every hyphen-separated segment in the suffix must be a date component (all digits)
    # or a known non-tier qualifier word.
    return all(
        segment.isdigit() or segment in _ALLOWED_VERSION_SUFFIX_SEGMENTS
        for segment in suffix.split("-")
        if segment
    )


def _obfuscate_raw_api_key(raw_key: str) -> str:
    """Encode a raw API key so it is not stored in plaintext in SQLite."""
    return _STORED_RAW_KEY_PREFIX + base64.b64encode(raw_key.encode()).decode()


def _deobfuscate_stored_api_key(stored_value: str) -> str:
    """Decode a previously obfuscated API key back to its raw form."""
    encoded_part = stored_value[len(_STORED_RAW_KEY_PREFIX):]
    return base64.b64decode(encoded_part.encode()).decode()


def _resolve_ai_api_key(provider_key: str, credential_reference: str) -> str:
    """Resolve the API key for provider_key.

    Priority order:
    1. RAW_KEY:<base64> — a raw key stored obfuscated in the database; decoded directly.
    2. Literal raw key passed directly (e.g. from the Flowbot onboarding form) — any
       string that contains lowercase letters or hyphens cannot be an env var name, so
       it must be the key itself.  This lets callers pass the key without first saving it.
    3. FORGE_VAULT:<var> or allowlisted env var name — reads from the runtime environment.
    4. Falls back to the provider-default env var (e.g. GEMINI_API_KEY).
    """
    if credential_reference.startswith(_STORED_RAW_KEY_PREFIX):
        return _deobfuscate_stored_api_key(credential_reference)

    allowlisted_env_var = _PROVIDER_CREDENTIAL_ENV_VAR[provider_key]

    if credential_reference:
        # Env var names consist solely of uppercase letters, digits, and underscores,
        # with an optional "PREFIX:" segment (e.g. "FORGE_VAULT:MY_KEY").  Anything else
        # — lowercase letters, hyphens, etc. — must be a literal API key.
        _ENV_VAR_RE = re.compile(r'^[A-Z][A-Z0-9_]*(?::[A-Z][A-Z0-9_]*)?$')
        if not _ENV_VAR_RE.match(credential_reference):
            return credential_reference

        referenced_var = credential_reference.split(":")[-1].strip()
        # Only honour the reference if it maps to the correct provider key.
        if referenced_var == allowlisted_env_var:
            resolved_value = os.getenv(referenced_var) or ""
            if resolved_value:
                return resolved_value

    return os.getenv(allowlisted_env_var) or ""


def _test_anthropic_connection(
    model_name: str, api_key: str
) -> tuple[bool, bool, str | None, str, int | None]:
    """Send a minimal one-token prompt to the Anthropic Messages API.

    Returns (is_reachable, is_model_match, actual_model, status_message, http_status_code).
    Uses max_tokens=1 to keep token cost as close to zero as possible.
    """
    request_body = json.dumps({
        "model": model_name,
        "max_tokens": 1,
        "messages": [{"role": "user", "content": "hi"}],
    }).encode("utf-8")
    http_request = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=request_body,
        method="POST",
        headers={
            "content-type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
    )
    try:
        with urllib.request.urlopen(http_request, timeout=_AI_TEST_TIMEOUT_SECONDS) as response:
            response_body = json.loads(response.read().decode("utf-8"))
            actual_model = response_body.get("model", "")
            is_match = _models_match(model_name, actual_model)
            message = (
                f"Connected. Model confirmed: {actual_model}."
                if is_match
                else (
                    f"Connected but wrong model — requested '{model_name}', "
                    f"provider used '{actual_model}'."
                )
            )
            return True, is_match, actual_model, message, response.status
    except urllib.error.HTTPError as http_error:
        error_body = http_error.read().decode("utf-8", errors="replace")
        try:
            error_detail = json.loads(error_body).get("error", {}).get("message", error_body)
        except Exception:
            error_detail = error_body[:300]
        return (
            False, False, None,
            f"Anthropic API error (HTTP {http_error.code}): {error_detail}",
            http_error.code,
        )
    except Exception as connection_error:
        return False, False, None, f"Connection failed: {connection_error}", None


def _test_openai_connection(
    model_name: str, api_key: str
) -> tuple[bool, bool, str | None, str, int | None]:
    """Send a minimal one-token prompt to the OpenAI Chat Completions API.

    Returns (is_reachable, is_model_match, actual_model, status_message, http_status_code).
    """
    request_body = json.dumps({
        "model": model_name,
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 1,
    }).encode("utf-8")
    http_request = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=request_body,
        method="POST",
        headers={
            "content-type": "application/json",
            "authorization": f"Bearer {api_key}",
        },
    )
    try:
        with urllib.request.urlopen(http_request, timeout=_AI_TEST_TIMEOUT_SECONDS) as response:
            response_body = json.loads(response.read().decode("utf-8"))
            actual_model = response_body.get("model", "")
            is_match = _models_match(model_name, actual_model)
            message = (
                f"Connected. Model confirmed: {actual_model}."
                if is_match
                else (
                    f"Connected but wrong model — requested '{model_name}', "
                    f"provider used '{actual_model}'."
                )
            )
            return True, is_match, actual_model, message, response.status
    except urllib.error.HTTPError as http_error:
        error_body = http_error.read().decode("utf-8", errors="replace")
        try:
            error_detail = json.loads(error_body).get("error", {}).get("message", error_body)
        except Exception:
            error_detail = error_body[:300]
        return (
            False, False, None,
            f"OpenAI API error (HTTP {http_error.code}): {error_detail}",
            http_error.code,
        )
    except Exception as connection_error:
        return False, False, None, f"Connection failed: {connection_error}", None


def _test_gemini_connection(
    model_name: str, api_key: str
) -> tuple[bool, bool, str | None, str, int | None]:
    """Send a minimal one-token prompt to the Google Gemini generateContent API.

    The API key is passed via the x-goog-api-key header rather than a URL query
    parameter so it never appears in log lines or exception traces.
    Returns (is_reachable, is_model_match, actual_model, status_message, http_status_code).
    """
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{urllib.parse.quote(model_name, safe='')}:generateContent"
    )
    request_body = json.dumps({
        "contents": [{"role": "user", "parts": [{"text": "hi"}]}],
        "generationConfig": {"maxOutputTokens": 1},
    }).encode("utf-8")
    http_request = urllib.request.Request(
        url,
        data=request_body,
        method="POST",
        headers={
            "content-type": "application/json",
            "x-goog-api-key": api_key,
        },
    )
    try:
        with urllib.request.urlopen(http_request, timeout=_AI_TEST_TIMEOUT_SECONDS) as response:
            response_body = json.loads(response.read().decode("utf-8"))
            # modelVersion is the canonical field; fall back to usageMetadata if absent.
            actual_model = response_body.get("modelVersion") or ""
            if not actual_model:
                return (
                    True, False, None,
                    "Connected, but Gemini did not return a model version in the response — "
                    "model identity could not be confirmed.",
                    response.status,
                )
            is_match = _models_match(model_name, actual_model)
            message = (
                f"Connected. Model confirmed: {actual_model}."
                if is_match
                else (
                    f"Connected but wrong model — requested '{model_name}', "
                    f"provider used '{actual_model}'."
                )
            )
            return True, is_match, actual_model, message, response.status
    except urllib.error.HTTPError as http_error:
        error_body = http_error.read().decode("utf-8", errors="replace")
        try:
            error_detail = json.loads(error_body).get("error", {}).get("message", error_body)
        except Exception:
            error_detail = error_body[:300]
        return (
            False, False, None,
            f"Gemini API error (HTTP {http_error.code}): {error_detail}",
            http_error.code,
        )
    except Exception as connection_error:
        return False, False, None, f"Connection failed: {connection_error}", None


def _test_ai_provider_connection(
    ai_provider: str,
    model_name: str,
    credential_reference: str,
) -> tuple[bool, bool, str | None, str, int | None]:
    """Resolve the API key and dispatch to the provider-specific test helper.

    Returns (is_reachable, is_model_match, actual_model_used, status_message, http_status_code).
    Keeps token usage to one output token to minimise cost.
    """
    provider_key = ai_provider.strip().lower()

    if provider_key not in _PROVIDER_CREDENTIAL_ENV_VAR:
        return (
            False, False, None,
            f"Unsupported provider '{ai_provider}'. Supported values: anthropic, openai, gemini.",
            None,
        )

    api_key = _resolve_ai_api_key(provider_key, credential_reference)
    if not api_key:
        allowlisted_env_var = _PROVIDER_CREDENTIAL_ENV_VAR[provider_key]
        return (
            False, False, None,
            f"No API key found. Enter your API key directly in the API Token field "
            f"or set the {allowlisted_env_var} environment variable.",
            None,
        )

    try:
        if provider_key == "anthropic":
            return _test_anthropic_connection(model_name, api_key)
        elif provider_key == "openai":
            return _test_openai_connection(model_name, api_key)
        else:
            return _test_gemini_connection(model_name, api_key)
    except Exception as unexpected_error:
        return False, False, None, f"Unexpected error during test: {unexpected_error}", None


# ── AI provider model discovery helpers ───────────────────────────────────────


def _format_provider_http_error(provider_label: str, http_error: urllib.error.HTTPError) -> str:
    """Render a provider HTTPError into a single human-readable line for the UI.

    Surfaces the provider's own error message when present so operators see why a
    key was rejected rather than a generic failure.
    """
    error_body = http_error.read().decode("utf-8", errors="replace")
    try:
        error_detail = json.loads(error_body).get("error", {}).get("message", error_body)
    except Exception:
        error_detail = error_body[:300]
    return f"{provider_label} API error (HTTP {http_error.code}): {error_detail}"


def _http_get_json(url: str, headers: dict[str, str]) -> Any:
    """Issue a GET request to a provider listing endpoint and return the decoded JSON body.

    Centralises the urllib boilerplate so each provider helper stays focused on
    shaping its own response payload.
    """
    http_request = urllib.request.Request(url, method="GET", headers=headers)
    with urllib.request.urlopen(http_request, timeout=_AI_TEST_TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


def _is_openai_chat_model(model_id: str) -> bool:
    """Return True when an OpenAI model id belongs to a chat or reasoning family.

    OpenAI's catalogue mixes embedding, audio, image, and moderation models in with
    chat models; only conversational families belong in a runtime model dropdown.
    """
    normalized_id = model_id.lower()
    if normalized_id.startswith(("gpt", "chatgpt")):
        return True
    # Reasoning models use a bare letter+digit prefix such as o1, o3, or o4.
    return bool(re.match(r"o\d", normalized_id))


def _fetch_anthropic_models(api_key: str) -> tuple[list[str], str | None]:
    """List available models from the Anthropic GET /v1/models endpoint.

    Returns (model_ids, error_message); model_ids is empty whenever error_message is set.
    """
    try:
        response_body = _http_get_json(
            "https://api.anthropic.com/v1/models?limit=1000",
            {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        )
    except urllib.error.HTTPError as http_error:
        return [], _format_provider_http_error("Anthropic", http_error)
    except Exception as connection_error:
        return [], f"Connection failed: {connection_error}"
    model_ids = [item.get("id", "") for item in response_body.get("data", []) if item.get("id")]
    return model_ids, None


def _fetch_openai_models(api_key: str) -> tuple[list[str], str | None]:
    """List chat/reasoning models from the OpenAI GET /v1/models endpoint.

    Returns (model_ids, error_message); model_ids is empty whenever error_message is set.
    """
    try:
        response_body = _http_get_json(
            "https://api.openai.com/v1/models",
            {"authorization": f"Bearer {api_key}"},
        )
    except urllib.error.HTTPError as http_error:
        return [], _format_provider_http_error("OpenAI", http_error)
    except Exception as connection_error:
        return [], f"Connection failed: {connection_error}"
    model_ids = [
        item["id"]
        for item in response_body.get("data", [])
        if item.get("id") and _is_openai_chat_model(item["id"])
    ]
    return model_ids, None


def _fetch_gemini_models(api_key: str) -> tuple[list[str], str | None]:
    """List generateContent-capable models from the Gemini GET /v1beta/models endpoint.

    The API key is passed via the x-goog-api-key header rather than a URL query
    parameter so it never appears in log lines or exception traces.
    Returns (model_ids, error_message); model_ids is empty whenever error_message is set.
    """
    try:
        response_body = _http_get_json(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000",
            {"x-goog-api-key": api_key},
        )
    except urllib.error.HTTPError as http_error:
        return [], _format_provider_http_error("Gemini", http_error)
    except Exception as connection_error:
        return [], f"Connection failed: {connection_error}"
    model_ids: list[str] = []
    for item in response_body.get("models", []):
        # Only models that can answer a chat-style prompt belong in the runtime dropdown.
        if "generateContent" not in item.get("supportedGenerationMethods", []):
            continue
        resource_name = item.get("name", "")
        # Gemini prefixes every resource with "models/"; strip it for a clean dropdown value.
        model_ids.append(
            resource_name[len("models/"):] if resource_name.startswith("models/") else resource_name
        )
    return model_ids, None


def _fetch_ai_provider_models(ai_provider: str, credential_reference: str) -> tuple[list[str], str | None]:
    """Resolve the API key and dispatch to the provider-specific model-listing helper.

    Returns (model_ids, error_message); model_ids is empty whenever error_message is set,
    so the UI can choose between rendering options and surfacing a clear failure reason.
    """
    provider_key = ai_provider.strip().lower()

    if provider_key not in _PROVIDER_CREDENTIAL_ENV_VAR:
        return [], (
            f"Unsupported provider '{ai_provider}'. Supported values: anthropic, openai, gemini."
        )

    api_key = _resolve_ai_api_key(provider_key, credential_reference)
    if not api_key:
        allowlisted_env_var = _PROVIDER_CREDENTIAL_ENV_VAR[provider_key]
        return [], (
            f"No API key found. Enter your API key directly in the API Token field "
            f"or set the {allowlisted_env_var} environment variable."
        )

    try:
        if provider_key == "anthropic":
            return _fetch_anthropic_models(api_key)
        elif provider_key == "openai":
            return _fetch_openai_models(api_key)
        else:
            return _fetch_gemini_models(api_key)
    except Exception as unexpected_error:
        return [], f"Unexpected error while listing models: {unexpected_error}"


def _normalize_servicenow_instance_base_url(instance_url: str) -> str:
    """Normalize a ServiceNow instance URL to an API-ready base URL."""
    parsed_instance_url = urllib.parse.urlparse(instance_url.strip())
    if not parsed_instance_url.scheme or not parsed_instance_url.netloc:
        raise ValueError("ServiceNow instance URL must include scheme and host (for example https://your-instance.service-now.com).")
    return f"{parsed_instance_url.scheme}://{parsed_instance_url.netloc}"


def _build_servicenow_request_headers(username: str, password: str) -> dict[str, str]:
    """Build JSON + basic-auth headers for ServiceNow REST API calls."""
    encoded_credentials = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
    return {
        "Accept": "application/json",
        "Authorization": f"Basic {encoded_credentials}",
        "Content-Type": "application/json",
    }


def _fetch_servicenow_table_fields(
    servicenow_config: ServiceNowConnectionConfig,
    table_name: str | None = None,
) -> list[ServiceNowFieldOptionResponse]:
    """Fetch table fields so UI can show labels while storing real API field names."""
    resolved_table = table_name or (
        servicenow_config.issue_types[0].table_name if servicenow_config.issue_types else "incident"
    )
    normalized_base_url = _normalize_servicenow_instance_base_url(servicenow_config.instance_url)
    # Include the 'task' parent table in the query — incident, problem, and change_request
    # all extend task, which owns the core fields (short_description, description, priority,
    # state, urgency, etc.).  Without this, only fields defined directly on the child table
    # are returned and the most useful fields are invisible to operators.
    parent_clause = "^ORname=task" if resolved_table != "task" else ""
    metadata_url = (
        f"{normalized_base_url}/api/now/table/sys_dictionary"
        f"?sysparm_query=name={urllib.parse.quote_plus(resolved_table)}{parent_clause}"
        f"&sysparm_fields=element,column_label"
        f"&sysparm_limit={SERVICENOW_FIELD_DISCOVERY_LIMIT}"
    )
    field_options_by_name: dict[str, ServiceNowFieldOptionResponse] = {}
    metadata_request = urllib.request.Request(
        metadata_url,
        headers=_build_servicenow_request_headers(servicenow_config.username, servicenow_config.password),
        method="GET",
    )
    try:
        with urllib.request.urlopen(metadata_request, timeout=CONNECTIVITY_TEST_TIMEOUT_SECONDS) as metadata_response:
            raw_payload = json.loads(metadata_response.read().decode("utf-8"))
    except urllib.error.HTTPError as metadata_error:
        error_message = metadata_error.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"ServiceNow field lookup failed (HTTP {metadata_error.code}): {error_message}")
    except Exception as metadata_exception:
        raise RuntimeError(f"ServiceNow field lookup failed: {metadata_exception}")

    raw_results = raw_payload.get("result")
    if not isinstance(raw_results, list):
        raise RuntimeError("ServiceNow field lookup response did not include a result list.")

    for raw_result in raw_results:
        if not isinstance(raw_result, dict):
            continue
        field_name = str(raw_result.get("element") or "").strip()
        if not field_name:
            continue
        field_label = str(raw_result.get("column_label") or field_name).strip()
        if field_name not in field_options_by_name:
            field_options_by_name[field_name] = ServiceNowFieldOptionResponse(
                field_name=field_name,
                field_label=field_label or field_name,
            )

    if not field_options_by_name:
        raise RuntimeError(
            f"No fields were returned for table '{resolved_table}'. "
            "Verify table name and ServiceNow API permissions."
        )

    return sorted(field_options_by_name.values(), key=lambda field_option: field_option.field_label.lower())


def _derive_servicenow_incident_field_names(servicenow_config: ServiceNowConnectionConfig) -> tuple[str, str]:
    """Return (title_field_name, description_field_name) for the active ServiceNow issue-type config.

    Falls back to the classic SNow defaults ('short_description', 'description') when no
    explicit field mapping is configured. Description may be empty string when only one field
    is selected — callers must guard before including it in the payload.
    """
    first_issue_type = servicenow_config.issue_types[0] if servicenow_config.issue_types else None
    selected_fields = list(first_issue_type.selected_fields) if first_issue_type else []
    display_field_names = list(first_issue_type.display_field_names) if first_issue_type else []
    if selected_fields:
        title_field_name = (display_field_names[0] if display_field_names else selected_fields[0]["field_name"]).strip()
        description_candidates = [f["field_name"] for f in selected_fields if f["field_name"] != title_field_name]
        description_field_name = description_candidates[0].strip() if description_candidates else ""
    else:
        title_field_name = "short_description"
        description_field_name = "description"
    return title_field_name, description_field_name


def _build_custom_ticket_payload(
    servicenow_config: ServiceNowConnectionConfig,
    title: str,
    description: str,
    is_vague: bool,
) -> dict[str, str]:
    """Build a ServiceNow incident payload for the Dev-Mode custom ticket creator.

    When is_vague is True the requester role is set to 'Business Stakeholder' — a role that signals
    an under-specified request — so Definition-of-Ready validation fails and the PO-clarification
    checkpoint fires (HITL path). When False the role is 'Product Owner' (ready path).
    """
    title_field_name, description_field_name = _derive_servicenow_incident_field_names(servicenow_config)
    requester_role_value = "Business Stakeholder" if is_vague else "Product Owner"
    incident_payload: dict[str, str] = {
        title_field_name: title,
        "u_requester_role": requester_role_value,
        # Tag every harness-created incident so the SimHITL runner scopes its poll to only these.
        "correlation_id": SIM_HITL_E2E_CORRELATION_ID,
    }
    if description_field_name:
        incident_payload[description_field_name] = description
    elif not is_vague:
        # When only one mapped field exists, fold the description into the title so the pipeline
        # still has enough context to attempt Definition-of-Ready validation on a ready-path ticket.
        incident_payload[title_field_name] = f"{title}: {description}"
    return incident_payload


def _build_live_scenario_ticket_payload(servicenow_config: ServiceNowConnectionConfig, scenario_name: str) -> dict[str, str]:
    """Build ServiceNow incident payload for deterministic PO-UAT scenarios."""
    # Derive title and description field names from selected_fields / display_field_names.
    # Fall back to the classic SNow defaults when no config is present.
    # Use the first configured issue type for field selection when available.
    _first_issue_type = servicenow_config.issue_types[0] if servicenow_config.issue_types else None
    _selected = list(_first_issue_type.selected_fields) if _first_issue_type else []
    _display = list(_first_issue_type.display_field_names) if _first_issue_type else []
    if _selected:
        title_field_name = (_display[0] if _display else _selected[0]["field_name"]).strip()
        # Description = the first selected field that isn't the title field.
        # If every selected field is the title field (i.e. only one field selected), there is no description mapping.
        _desc_candidates = [f["field_name"] for f in _selected if f["field_name"] != title_field_name]
        description_field_name = _desc_candidates[0].strip() if _desc_candidates else ""
    else:
        title_field_name = "short_description"
        description_field_name = "description"
    requester_role_field_name = "u_requester_role"

    # Both scenarios describe the SAME hello-world feature so the entire chain is coherent:
    # intake -> SimHITL PO answer -> build (writes hello_world.py) -> deploy -> the missing-'!'
    # defect -> bug-fix. The ready path is fully specified (DoR passes, no HITL); the hitl path
    # is deliberately vague so DoR fails and the PO-clarification checkpoint fires.
    if scenario_name == LIVE_TEST_SCENARIO_READY_PATH:
        incident_title = "Build a Hello World onboarding CLI"
        incident_description = (
            "As a developer, I want a Hello World command-line app so that new team members have a "
            "minimal, known-good reference example during onboarding.\n"
            "Business value: faster onboarding by giving new engineers a working minimal example.\n"
            "Acceptance criteria: the app prints 'Hello, World!' with an exclamation mark; it runs via "
            "'python hello_world.py'; it exits with status code 0.\n"
            "System constraints: Python 3.8+, standard library only, no third-party packages, no external "
            "API calls, no rate limit needed."
        )
        requester_role_value = "Product Owner"
    elif scenario_name == LIVE_TEST_SCENARIO_PRODUCTION_DEFECT:
        # Shaped like the production-monitoring watcher's auto-raised defect ("[Auto-detected] …"),
        # but fully specified so DoR passes and it flows straight through to a fix + deploy. The
        # deferred Close step then resolves THIS incident when the fix's Jira reaches Done — that
        # closing leg is what this scenario exists to prove.
        incident_title = "[Auto-detected] failed_request: Hello World CLI greeting missing exclamation mark"
        incident_description = (
            "Production defect detected by monitoring: the deployed Hello World onboarding CLI prints "
            "'Hello, World' WITHOUT the required trailing exclamation mark, so it fails its acceptance "
            "criteria and misleads new engineers using it as the reference example.\n"
            "Business value: the onboarding reference must be correct so new hires can trust it.\n"
            "Acceptance criteria: the app prints exactly 'Hello, World!' WITH the exclamation mark; it "
            "runs via 'python hello_world.py'; it exits with status code 0.\n"
            "System constraints: Python 3.8+, standard library only, no third-party packages, no external "
            "API calls.\n"
            "Resolution: this is a production defect fix — when the corrected build is deployed, resolve "
            "this originating incident."
        )
        requester_role_value = "Production Monitor"
    else:
        # Vague hello-world request — intentionally missing acceptance criteria, measurable business
        # value, and constraints, so Definition-of-Ready validation fails and intake raises the
        # PO-clarification (waiting_po_input) checkpoint that the SimHITL testbot then answers.
        incident_title = "We want a little hello world app for the team"
        incident_description = (
            "Someone mentioned it would be nice to have a small hello world program for the team. "
            "We're not totally sure what it needs to do exactly or what counts as 'done' yet — could the "
            "team figure out the details? We just want something simple to show new folks during onboarding."
        )
        requester_role_value = "Business Stakeholder"

    has_description_field_mapping = bool(description_field_name)
    title_field_value = incident_title
    if not has_description_field_mapping and scenario_name == LIVE_TEST_SCENARIO_READY_PATH:
        # Some ServiceNow environments do not expose a writable description field.
        # In that case, fold essential DOR-ready details into the title so the
        # ready-path scenario still carries enough validation context.
        title_field_value = (
            "Build a Hello World onboarding CLI: as a developer I want a minimal reference app; "
            "acceptance criteria: prints 'Hello, World!' with an exclamation mark, runs via "
            "'python hello_world.py', exits 0; system constraints: Python 3.8+, standard library only, "
            "no third-party packages, no external API calls."
        )

    incident_payload: dict[str, str] = {
        title_field_name: title_field_value,
        requester_role_field_name: requester_role_value,
        # Tag every harness-created incident so the SimHITL runner can scope its poll to only
        # these (ignoring ambient/foreign incidents) and the reset can identify what it owns.
        "correlation_id": SIM_HITL_E2E_CORRELATION_ID,
    }
    if has_description_field_mapping:
        incident_payload[description_field_name] = incident_description
    return incident_payload


def _create_servicenow_incident_record(
    servicenow_config: ServiceNowConnectionConfig, scenario_name: str
) -> LiveScenarioCreateResponse:
    """Create a ServiceNow incident that exercises either ready-path or HITL-path workflow behavior."""
    normalized_base_url = _normalize_servicenow_instance_base_url(servicenow_config.instance_url)
    _first_issue_type = servicenow_config.issue_types[0] if servicenow_config.issue_types else None
    _table = _first_issue_type.table_name if _first_issue_type else "incident"
    incident_url = f"{normalized_base_url}/api/now/table/{urllib.parse.quote(_table)}"
    incident_payload = _build_live_scenario_ticket_payload(servicenow_config, scenario_name)
    incident_request = urllib.request.Request(
        incident_url,
        data=json.dumps(incident_payload).encode("utf-8"),
        headers=_build_servicenow_request_headers(servicenow_config.username, servicenow_config.password),
        method="POST",
    )
    try:
        with urllib.request.urlopen(incident_request, timeout=INCIDENT_CREATION_TIMEOUT_SECONDS) as incident_response:
            raw_payload = json.loads(incident_response.read().decode("utf-8"))
    except urllib.error.HTTPError as incident_http_error:
        error_payload = incident_http_error.read().decode("utf-8", errors="ignore")
        raise RuntimeError(
            f"ServiceNow incident creation failed (HTTP {incident_http_error.code}): {error_payload}"
        )
    except Exception as incident_exception:
        raise RuntimeError(f"ServiceNow incident creation failed: {incident_exception}")

    created_record = raw_payload.get("result") if isinstance(raw_payload, dict) else None
    if not isinstance(created_record, dict):
        raise RuntimeError("ServiceNow incident creation response did not include a result object.")
    incident_number = str(created_record.get("number") or "").strip()
    incident_sys_id = str(created_record.get("sys_id") or "").strip()
    if not incident_number or not incident_sys_id:
        raise RuntimeError("ServiceNow incident creation response is missing number/sys_id fields.")

    if scenario_name == LIVE_TEST_SCENARIO_READY_PATH:
        expected_behavior = (
            "This ticket should pass validation and continue without Product Owner intervention."
        )
    elif scenario_name == LIVE_TEST_SCENARIO_PRODUCTION_DEFECT:
        expected_behavior = (
            "This defect ticket passes validation and flows intake → Jira → build → deploy. When the "
            "fix deploys and its Jira issue reaches Done, the close-the-loop trigger automatically "
            "resolves THIS ServiceNow incident — proving a production defect is resolved when its fix "
            "ships. Enable SimHITL so the build's PR-review checkpoint auto-advances to deploy."
        )
    elif scenario_name == LIVE_TEST_SCENARIO_ESCALATION_PATH:
        expected_behavior = (
            "This ticket pauses for the Product Owner; if left UNANSWERED past the response SLA it "
            "escalates to 'Blocked — senior review' and posts to the escalation channel. For a quick "
            "test, set the Response SLA short (e.g. 1 minute) and turn the DBAI-TestBot auto-answer "
            "toggle OFF (Runtime → Simulated HITL), then leave the checkpoint unanswered."
        )
    else:
        expected_behavior = (
            "This ticket should trigger a Product Owner clarification question on the configured route."
        )
    return LiveScenarioCreateResponse(
        scenario_name=scenario_name,
        incident_number=incident_number,
        incident_sys_id=incident_sys_id,
        expected_behavior=expected_behavior,
    )


# ── Workflow endpoints ─────────────────────────────────────────────────────────


@app.get("/api/flows", response_model=list[FlowResponse])
async def list_flows(store: StoreDep) -> list[FlowResponse]:
    """List all configured workflow definitions."""
    logger.info("GET /api/workflows")
    return [_workflow_to_response(workflow_def) for workflow_def in store.list_workflow_definitions()]


@app.post("/api/flows", response_model=FlowResponse, status_code=201)
async def create_flow(workflow_request: FlowRequest, store: StoreDep) -> FlowResponse:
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


@app.put("/api/flows/{workflow_id}", response_model=FlowResponse)
async def update_workflow(
    workflow_id: str, workflow_request: FlowRequest, store: StoreDep
) -> FlowResponse:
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


@app.delete("/api/flows/{workflow_id}", status_code=204)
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


# ── Execution log endpoints ────────────────────────────────────────────────────


@app.get("/api/execution-log", response_model=list[ExecutionLogEntryResponse])
async def list_execution_log(
    store: StoreDep,
    ticket_id: str | None = Query(None, description="Filter by ServiceNow ticket ID."),
    checkpoint_id: str | None = Query(None, description="Filter by HITL checkpoint ID."),
    limit: int = Query(500, ge=1, le=2000, description="Maximum entries to return."),
) -> list[ExecutionLogEntryResponse]:
    """Return workflow execution log entries, newest-first.

    Captures every significant event during a workflow run: DoR validation results,
    HITL checkpoints, Discord replies received, LLM classifications, checkpoint
    resolutions, and workflow completions.  Use ticket_id to scope to one ticket.
    """
    logger.info("GET /api/execution-log — ticket_id=%s checkpoint_id=%s limit=%d", ticket_id, checkpoint_id, limit)
    entries = store.list_execution_log_entries(ticket_id=ticket_id, checkpoint_id=checkpoint_id, limit=limit)
    return [
        ExecutionLogEntryResponse(
            log_id=entry.log_id,
            ticket_id=entry.ticket_id,
            checkpoint_id=entry.checkpoint_id,
            level=entry.level,
            event_type=entry.event_type,
            message=entry.message,
            actor=entry.actor,
            detail=entry.detail,
            created_at=entry.created_at,
        )
        for entry in entries
    ]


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
    # Count only events that still genuinely await a response (excludes response-stamped
    # events) so the dashboard badge clears once everything is handled.
    pending_stop_events_count = store.count_pending_stop_events()
    all_watchers = store.list_watchers()
    all_workflows = store.list_workflow_definitions()
    all_routes = store.list_notification_routes()
    active_watcher_count = sum(1 for watcher in all_watchers if watcher.is_enabled)
    return StatusResponse(
        pending_stop_events_count=pending_stop_events_count,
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


# ── Conversational configurator chat endpoint ──────────────────────────────────


def _apply_chat_ai_credentials_from_store(store: AdminConsoleStore) -> None:
    """Bridge the operator's stored AI key + model into OS env vars for the chat endpoint.

    The streaming LLM client reads ANTHROPIC_API_KEY / OPENAI_API_KEY / GEMINI_API_KEY
    and MODEL_NAME from the environment.  When an operator connects their key via the
    Flowbot onboarding form it is saved to SQLite as RAW_KEY:<base64> — not into the
    process environment — so build_streaming_client_from_environment() can't find it.

    This follows the same pattern as _apply_jira_credentials_from_store in the runners:
    read from DB, resolve the raw value, write into env (no-op if already set).
    """
    try:
        active_config = store.get_active_config()
        if active_config is None:
            return
        ai = active_config.runtime.ai_runtime
        if not ai.credential_reference or _is_setup_required(ai.credential_reference):
            return

        provider_key = (ai.ai_provider or "").strip().lower()
        if provider_key not in _PROVIDER_CREDENTIAL_ENV_VAR:
            return

        resolved_key = _resolve_ai_api_key(provider_key, ai.credential_reference)
        if not resolved_key:
            return

        provider_env_var = _PROVIDER_CREDENTIAL_ENV_VAR[provider_key]
        if not os.getenv(provider_env_var):
            os.environ[provider_env_var] = resolved_key

        if ai.model_name and not os.getenv("MODEL_NAME"):
            os.environ["MODEL_NAME"] = ai.model_name
    except Exception as bridge_error:
        logger.warning("Could not bridge AI credentials from store to env: %s", bridge_error)


@app.post("/api/chat/message")
async def chat_message(request: ChatMessageRequest, store: StoreDep) -> StreamingResponse:
    """Stream a conversational configurator reply as Server-Sent Events.

    Each turn loads the session's prior history, streams the assistant's answer (and any
    configuration changes it makes via tools) token by token, then persists the updated
    history. When no AI key is configured, a single error frame explains how to fix it
    so the chat UI degrades gracefully instead of failing.
    """
    from configurator_agent import ConfiguratorAgent
    from streaming_llm_client import build_streaming_client_from_environment

    # Bridge the DB-stored key into env vars so the streaming client can find it.
    # No-op when the key is already in the environment (ACA vault injection path).
    _apply_chat_ai_credentials_from_store(store)

    logger.info("POST /api/chat/message — session=%s", request.session_id or "new")
    session_id = request.session_id or f"chat_{uuid4().hex[:12]}"
    user_message = request.message
    # Read Dev Mode from the active config so the assistant only exposes agent/workflow authoring
    # when it's on. When off the authoring tools are withheld AND the system prompt omits them, so
    # the model behaves as if the capability doesn't exist (it's never named in the guide either).
    dev_mode_enabled = _is_dev_mode_enabled(store)

    async def event_stream():
        # Tell the client its session id up front so follow-up turns continue the same session.
        yield f'data: {{"type": "session", "session_id": "{session_id}"}}\n\n'

        streaming_client = build_streaming_client_from_environment()
        if streaming_client is None:
            yield (
                'data: {"type": "error", "message": "The assistant needs an AI provider connected '
                'and a model selected. Open the assistant setup or the Runtime page, add your '
                'provider key (Anthropic, OpenAI, or Gemini), and choose a model first."}\n\n'
            )
            yield 'data: {"type": "done"}\n\n'
            return

        conversation_history = store.get_chat_session(session_id)
        agent = ConfiguratorAgent(streaming_client, dev_mode_enabled=dev_mode_enabled)
        try:
            async for sse_frame in agent.respond(conversation_history, user_message, store):
                yield sse_frame
            # Persist the full updated history (mutated in place by respond) for continuity.
            store.save_chat_session(session_id, conversation_history)
        finally:
            await streaming_client.aclose()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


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
        poll_ticket_limit=servicenow_request.poll_ticket_limit,
        request_timeout_seconds=servicenow_request.request_timeout_seconds,
        webhook_secret=servicenow_request.webhook_secret,
        issue_types=tuple(
            ServiceNowIssueTypeConfig(
                issue_type_name=it.issue_type_name,
                table_name=it.table_name,
                poll_query_filter=it.poll_query_filter,
                writeback_ready_comment=it.writeback_ready_comment,
                writeback_ready_state=it.writeback_ready_state,
                selected_fields=tuple(
                    {"field_name": f.get("field_name", ""), "field_label": f.get("field_label", "")}
                    for f in (it.selected_fields or [])
                ),
                display_field_names=tuple(it.display_field_names or []),
            )
            for it in (servicenow_request.issue_types or [])
        ),
    )
    updated_config = dataclasses.replace(active_config, servicenow=new_servicenow)
    store.upsert_full_config(updated_config)
    return _servicenow_to_response(new_servicenow)


@app.get("/api/config/servicenow/fields", response_model=list[ServiceNowFieldOptionResponse])
async def get_servicenow_field_options(
    store: StoreDep,
    table: str | None = Query(None, description="ServiceNow table name to fetch fields for"),
) -> list[ServiceNowFieldOptionResponse]:
    """Return ServiceNow field labels for watcher mapping dropdowns in the PO admin UI."""
    logger.info("GET /api/config/servicenow/fields (table=%s)", table)
    active_config = store.get_active_config()
    if active_config is None or active_config.servicenow is None:
        raise HTTPException(
            status_code=400,
            detail="No ServiceNow configuration found. Save ServiceNow settings first.",
        )
    # Use the query param table when provided; otherwise fall back to the first configured issue type.
    resolved_table: str | None = table
    if not resolved_table and active_config.servicenow.issue_types:
        resolved_table = active_config.servicenow.issue_types[0].table_name
    if not resolved_table:
        resolved_table = "incident"
    try:
        return _fetch_servicenow_table_fields(active_config.servicenow, table_name=resolved_table)
    except ValueError as input_validation_error:
        raise HTTPException(status_code=400, detail=str(input_validation_error))
    except RuntimeError as lookup_error:
        raise HTTPException(status_code=502, detail=str(lookup_error))


@app.put("/api/config/jira", response_model=JiraConfigResponse)
async def update_jira_config(
    jira_request: JiraConfigRequest, store: StoreDep
) -> JiraConfigResponse:
    """Save Jira project integration settings to the active configuration."""
    logger.info("PUT /api/config/jira — base_url=%s", jira_request.base_url)
    active_config = _get_or_create_default_full_config(store)
    incoming_token = jira_request.api_token
    resolved_api_token = (
        active_config.jira.api_token
        if incoming_token == MASKED_SECRET_SENTINEL and active_config.jira is not None
        else incoming_token
    )
    new_jira = JiraConnectionConfig(
        base_url=jira_request.base_url,
        username=jira_request.username,
        api_token=resolved_api_token,
        project_key=jira_request.project_key,
        default_issue_type=jira_request.default_issue_type,
        default_priority=jira_request.default_priority,
        api_version=jira_request.api_version,
        auto_labels=list(jira_request.auto_labels),
        field_configs=tuple(
            JiraFieldConfig.from_dict(f.model_dump()) for f in jira_request.field_configs
        ),
    )
    updated_config = dataclasses.replace(active_config, jira=new_jira)
    store.upsert_full_config(updated_config)
    return _jira_to_response(new_jira)


@app.post("/api/config/jira/fields", response_model=list[JiraFieldOptionResponse])
async def get_jira_fields(
    body: JiraFieldDiscoveryRequest,
    store: AdminConsoleStore = Depends(_get_console_store),
) -> list[JiraFieldOptionResponse]:
    """Discover Jira fields for a project+issuetype via the createmeta API.

    Accepts credentials in the request body so field discovery works before the
    workflow definition has been saved.  When the api_token is the masked sentinel
    ('***') or omitted the backend falls back to the stored Jira configuration.
    """
    project = body.project
    issuetype = body.issuetype
    logger.info("POST /api/config/jira/fields — project=%s issuetype=%s", project, issuetype)

    # Resolve credentials: use body values when a real (unmasked) token is provided,
    # otherwise fall back to whatever is saved in the active config.
    use_body_creds = body.api_token and body.api_token != MASKED_SECRET_SENTINEL
    if use_body_creds:
        resolved_base_url = body.base_url.rstrip("/")
        resolved_username = body.username
        resolved_token = body.api_token
    else:
        active_config = store.get_active_config()
        if not active_config or not active_config.jira:
            raise HTTPException(
                status_code=400,
                detail="No Jira credentials available. Enter your API token in the form or save Jira settings first.",
            )
        resolved_base_url = active_config.jira.base_url.rstrip("/")
        resolved_username = active_config.jira.username
        resolved_token = active_config.jira.api_token

    # The stored token can itself be the masked sentinel (saved before a real token was ever
    # entered). Calling Jira with '***' returns an empty result and a misleading 200, so guard
    # it here and tell the operator exactly what to do instead of failing silently.
    if not resolved_token or resolved_token == MASKED_SECRET_SENTINEL:
        raise HTTPException(
            status_code=400,
            detail=(
                "No valid Jira API token is available. Enter your Jira API token in the API Token "
                "field above, then click 'Load fields from Jira' (the saved token is masked and "
                "cannot be reused for discovery)."
            ),
        )
    if not resolved_username:
        raise HTTPException(
            status_code=400,
            detail="No Jira username is available. Enter your Jira username/email in the form, then load fields.",
        )

    base_url = resolved_base_url
    credentials_bytes = f"{resolved_username}:{resolved_token}".encode("utf-8")
    auth_header = "Basic " + base64.b64encode(credentials_bytes).decode("ascii")
    headers = {
        "Accept": "application/json",
        "Authorization": auth_header,
    }

    def _make_request(url: str) -> dict:
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))

    # Use createmeta with expand — works on both v2 and v3 Jira Cloud APIs and returns all
    # fields for the issue type in one request. The paginated /issuetypes/{id}/fields endpoint
    # uses a different response shape ('issueTypes' key, not 'values') and returns 404 on
    # some Jira Cloud tenants, so we skip it entirely.
    encoded_project = urllib.parse.quote(project)
    encoded_type = urllib.parse.quote(issuetype)
    meta_url = (
        f"{base_url}/rest/api/3/issue/createmeta"
        f"?projectKeys={encoded_project}&issuetypeNames={encoded_type}&expand=projects.issuetypes.fields"
    )
    fields_data: list[dict] = []
    try:
        meta_response = _make_request(meta_url)
        projects_list = meta_response.get("projects", [])
        if projects_list:
            issue_types = projects_list[0].get("issuetypes", [])
            if issue_types:
                raw_fields = issue_types[0].get("fields", {})
                fields_data = sorted(
                    [
                        {
                            "field_key": fk,
                            "field_label": fv.get("name", fk),
                            "is_required": bool(fv.get("required", False)),
                            "field_type": str((fv.get("schema") or {}).get("type", "string")),
                        }
                        for fk, fv in raw_fields.items()
                    ],
                    key=lambda f: f["field_label"].lower(),
                )
    except urllib.error.HTTPError as http_err:
        # Surface auth/permission problems clearly rather than as a generic 502.
        if http_err.code in (401, 403):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Jira rejected the credentials (HTTP "
                    f"{http_err.code}). Check the username/email and API token, then load fields again."
                ),
            ) from http_err
        logger.error("Jira createmeta field discovery failed: %s", http_err)
        raise HTTPException(
            status_code=502,
            detail=f"Could not retrieve Jira field metadata: {http_err}",
        ) from http_err
    except (urllib.error.URLError, Exception) as err:
        logger.error("Jira createmeta field discovery failed: %s", err)
        raise HTTPException(
            status_code=502,
            detail=f"Could not retrieve Jira field metadata: {err}",
        ) from err

    # A valid call that returns nothing usually means the project key or issue type is wrong —
    # tell the operator instead of silently rendering an empty list (the 'no error' symptom).
    if not fields_data:
        raise HTTPException(
            status_code=404,
            detail=(
                f"No fields found for project '{project}' and issue type '{issuetype}'. "
                "Double-check the Project Key and Issue Type match your Jira project exactly."
            ),
        )

    return [JiraFieldOptionResponse(**f) for f in fields_data]


@app.get("/api/config/langfuse", response_model=LangfuseConfigResponse)
async def get_langfuse_config(store: StoreDep) -> LangfuseConfigResponse:
    """Return current Langfuse observability configuration (secret key masked)."""
    logger.info("GET /api/config/langfuse")
    active_config = _get_or_create_default_full_config(store)
    cfg = active_config.langfuse or LangfuseConfig()
    return _langfuse_to_response(cfg)


@app.put("/api/config/langfuse", response_model=LangfuseConfigResponse)
async def update_langfuse_config(
    langfuse_request: LangfuseConfigRequest, store: StoreDep
) -> LangfuseConfigResponse:
    """Save Langfuse observability credentials to the active configuration."""
    logger.info("PUT /api/config/langfuse — enabled=%s", langfuse_request.is_enabled)
    active_config = _get_or_create_default_full_config(store)
    existing_secret = active_config.langfuse.secret_key if active_config.langfuse else ""
    # Preserve the stored secret when the operator left the field blank or sent the
    # __KEY_STORED__ sentinel (meaning "unchanged"); only overwrite on a genuinely
    # new value.  Prevents the masked/sentinel value from corrupting the real key.
    requested_secret = langfuse_request.secret_key
    resolved_secret = (
        existing_secret
        if requested_secret in ("", _STORED_KEY_SENTINEL)
        else requested_secret
    )
    # Preserve the project_id that was fetched when the operator last clicked
    # "Test Connection" — saving credentials should not erase it.
    existing_project_id = active_config.langfuse.project_id if active_config.langfuse else ""
    new_langfuse = LangfuseConfig(
        is_enabled=langfuse_request.is_enabled,
        public_key=langfuse_request.public_key,
        secret_key=resolved_secret,
        host=langfuse_request.host or "https://cloud.langfuse.com",
        project_id=existing_project_id,
    )
    updated_config = dataclasses.replace(active_config, langfuse=new_langfuse)
    store.upsert_full_config(updated_config)
    return _langfuse_to_response(new_langfuse)


def _langfuse_to_response(cfg: LangfuseConfig) -> LangfuseConfigResponse:
    # Return the __KEY_STORED__ sentinel (never a masked partial of the real secret)
    # when a secret exists.  The frontend renders the field blank and sends the
    # sentinel back on save to mean "preserve the stored secret unchanged".  This
    # avoids the masked-secret round-trip that previously corrupted the stored key.
    secret = _STORED_KEY_SENTINEL if cfg.secret_key else ""
    host = cfg.host or "https://cloud.langfuse.com"
    # Use the stored project_id to build a project-scoped URL when available;
    # fall back to the bare /project path so the button still works before the
    # operator has clicked "Test Connection".
    if cfg.project_id:
        dashboard_url = f"{host.rstrip('/')}/project/{cfg.project_id}"
    elif cfg.public_key:
        dashboard_url = host.rstrip("/") + "/project"
    else:
        dashboard_url = host
    return LangfuseConfigResponse(
        is_enabled=cfg.is_enabled,
        public_key=cfg.public_key,
        secret_key=secret,
        host=host,
        dashboard_url=dashboard_url,
    )


def _extract_langfuse_project_id(response_body: str) -> str:
    """Parse the project ID from the Langfuse /api/public/projects response.

    The response shape is { "data": [{ "id": "<uuid>", "name": "..." }, ...] }.
    Typical Langfuse setups have one project per key pair, so we take the first.
    Returns an empty string when the body cannot be parsed or contains no projects.
    """
    try:
        parsed = json.loads(response_body)
        projects = parsed.get("data", [])
        return str(projects[0].get("id", "")) if projects else ""
    except Exception:
        return ""


def _build_langfuse_trace_url(langfuse_config: LangfuseConfig | None, trace_id: str | None) -> str | None:
    """Construct a Langfuse deep-link to a specific trace.

    Returns None when Langfuse is disabled, not yet configured, the project_id
    is not stored (operator has not clicked "Test Connection"), or trace_id is absent.
    URL format: {host}/project/{projectId}/traces/{traceId}
    """
    if (
        langfuse_config is None
        or not langfuse_config.is_enabled
        or not langfuse_config.project_id
        or not trace_id
    ):
        return None
    host = (langfuse_config.host or "https://cloud.langfuse.com").rstrip("/")
    return f"{host}/project/{langfuse_config.project_id}/traces/{trace_id}"


@app.post("/api/config/test-langfuse", response_model=ConnectionTestResponse)
async def test_langfuse_connection(store: StoreDep) -> ConnectionTestResponse:
    """Verify the stored Langfuse credentials by hitting the projects API endpoint.

    Uses the stored keys (saved via PUT /api/config/langfuse) so the operator
    doesn't need to re-enter them.  Returns 400 when no keys are configured yet.
    """
    logger.info("POST /api/config/test-langfuse")
    active_config = store.get_active_config()
    if active_config is None or active_config.langfuse is None or not active_config.langfuse.public_key:
        raise HTTPException(status_code=400, detail="No Langfuse credentials configured. Save settings first.")

    lf = active_config.langfuse
    host = (lf.host or "https://cloud.langfuse.com").rstrip("/")
    url = f"{host}/api/public/projects"
    credentials = base64.b64encode(f"{lf.public_key}:{lf.secret_key}".encode()).decode()
    http_request = urllib.request.Request(
        url,
        headers={"Authorization": f"Basic {credentials}", "Accept": "application/json"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(http_request, timeout=10) as resp:
            http_status = resp.status
            response_body = resp.read().decode("utf-8")

        # Persist the project_id so Pipeline can generate per-trace deep-links
        # without an additional API call on every page load.
        project_id = _extract_langfuse_project_id(response_body)
        if project_id and project_id != lf.project_id:
            updated_langfuse = dataclasses.replace(lf, project_id=project_id)
            updated_config = dataclasses.replace(active_config, langfuse=updated_langfuse)
            store.upsert_full_config(updated_config)
            logger.info("Stored Langfuse project_id=%s", project_id)

        return ConnectionTestResponse(is_reachable=True, status_message="Connected — Langfuse keys are valid.", http_status_code=http_status)
    except urllib.error.HTTPError as http_err:
        if http_err.code == 401:
            return ConnectionTestResponse(is_reachable=False, status_message="Invalid keys — Langfuse returned 401 Unauthorized. Double-check your public and secret keys.", http_status_code=http_err.code)
        return ConnectionTestResponse(is_reachable=False, status_message=f"Langfuse returned HTTP {http_err.code}.", http_status_code=http_err.code)
    except Exception as conn_err:
        return ConnectionTestResponse(is_reachable=False, status_message=f"Could not reach Langfuse at {host}: {conn_err}", http_status_code=None)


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
    from admin_console_models import _DEFAULT_DOR_LLM_PROMPT, _DEFAULT_GAP_QUESTION_PROMPT
    new_validation = ValidationKeywordConfig(
        business_value_keywords=list(validation_request.business_value_keywords),
        user_persona_keywords=list(validation_request.user_persona_keywords),
        acceptance_criteria_keywords=list(validation_request.acceptance_criteria_keywords),
        min_words_for_llm=validation_request.min_words_for_llm,
        max_gap_questions=validation_request.max_gap_questions,
        dor_llm_prompt=validation_request.dor_llm_prompt or _DEFAULT_DOR_LLM_PROMPT,
        gap_question_prompt=validation_request.gap_question_prompt or _DEFAULT_GAP_QUESTION_PROMPT,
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

    # Build a mutable dict so we can adjust credential_reference before persisting.
    runtime_dict = runtime_request.model_dump()
    incoming_credential = (runtime_dict.get("ai_runtime") or {}).get("credential_reference") or ""

    if incoming_credential in ("", _STORED_KEY_SENTINEL):
        # "Keep the existing key." Both the explicit sentinel AND an empty field mean "don't touch
        # the stored key" — a partial runtime save (e.g. Flowbot changing only the model) leaves the
        # key field blank, and that must NOT silently wipe the user's persisted key. Preserve it.
        runtime_dict["ai_runtime"]["credential_reference"] = active_config.runtime.ai_runtime.credential_reference
    elif (
        incoming_credential
        and not incoming_credential.startswith(_STORED_RAW_KEY_PREFIX)
        and not incoming_credential.startswith("FORGE_VAULT:")
        and incoming_credential not in _PROVIDER_CREDENTIAL_ENV_VAR.values()
    ):
        # Raw key typed by the user — obfuscate before writing to SQLite.
        runtime_dict["ai_runtime"]["credential_reference"] = _obfuscate_raw_api_key(incoming_credential)

    # Enforce "only real models": never persist a model the provider doesn't actually expose — a
    # made-up id (e.g. a hallucinated "claude-sonnet-4.5" from Flowbot) 404s at call time and silently
    # breaks every run. Validate against the provider's LIVE model list, but only when we can resolve a
    # key to check with; if we can't verify (no key, or the provider is unreachable) we don't block the
    # save on a transient issue — we just don't get to reject.
    resolved_credential = runtime_dict["ai_runtime"].get("credential_reference") or ""
    incoming_model = (runtime_dict["ai_runtime"].get("model_name") or "").strip()
    incoming_provider = (runtime_dict["ai_runtime"].get("ai_provider") or "").strip()
    if incoming_model and incoming_provider and _resolve_ai_api_key(incoming_provider, resolved_credential):
        live_models, _model_fetch_error = _fetch_ai_provider_models(incoming_provider, resolved_credential)
        if live_models and incoming_model not in live_models:
            raise HTTPException(
                status_code=422,
                detail=(
                    f"'{incoming_model}' is not a current {incoming_provider} model. "
                    f"Pick one from the live model list (e.g. {', '.join(live_models[:5])})."
                ),
            )

    new_runtime = RuntimeExperienceConfig.from_dict(runtime_dict)
    updated_config = dataclasses.replace(active_config, runtime=new_runtime)
    store.upsert_full_config(updated_config)
    return _runtime_to_response(new_runtime)


@app.post("/api/test/live-scenarios/{scenario_name}", response_model=LiveScenarioCreateResponse, status_code=201)
async def create_live_test_scenario_incident(
    scenario_name: str,
    store: StoreDep,
) -> LiveScenarioCreateResponse:
    """Create a real ServiceNow incident for ready-path or HITL-path runtime validation."""
    logger.info("POST /api/test/live-scenarios/%s", scenario_name)
    if scenario_name not in SUPPORTED_LIVE_TEST_SCENARIOS:
        supported_list = ", ".join(sorted(SUPPORTED_LIVE_TEST_SCENARIOS))
        raise HTTPException(status_code=400, detail=f"Unsupported scenario '{scenario_name}'. Supported values: {supported_list}.")
    active_config = store.get_active_config()
    if active_config is None or active_config.servicenow is None:
        raise HTTPException(
            status_code=400,
            detail="No ServiceNow configuration found. Save ServiceNow settings first.",
        )
    try:
        return _create_servicenow_incident_record(active_config.servicenow, scenario_name)
    except ValueError as input_validation_error:
        raise HTTPException(status_code=400, detail=str(input_validation_error))
    except RuntimeError as creation_error:
        raise HTTPException(status_code=502, detail=str(creation_error))


@app.post("/api/test/custom-ticket", response_model=LiveScenarioCreateResponse, status_code=201)
async def create_custom_test_ticket(
    ticket_request: CustomTicketCreateRequest,
    store: StoreDep,
) -> LiveScenarioCreateResponse:
    """Dev-Mode-gated: create an arbitrary ServiceNow incident that flows through the pipeline.

    Unlike the fixed live-scenario buttons this endpoint accepts any title and description, making
    it possible to fire the Tasks API backlog tickets (T1–T6) through the real intake pipeline
    without hardcoding them as named scenarios. When is_vague is True the ticket is tagged as a
    Business Stakeholder request so the HITL clarification checkpoint fires; when False it is a
    Product Owner request and passes Definition-of-Ready directly.
    """
    logger.info("POST /api/test/custom-ticket — title='%s' is_vague=%s", ticket_request.title[:80], ticket_request.is_vague)
    if not _is_dev_mode_enabled(store):
        raise HTTPException(status_code=403, detail=_DEV_MODE_GATED_DETAIL)
    active_config = store.get_active_config()
    if active_config is None or active_config.servicenow is None:
        raise HTTPException(
            status_code=400,
            detail="No ServiceNow configuration found. Save ServiceNow settings first.",
        )
    incident_payload = _build_custom_ticket_payload(
        active_config.servicenow,
        ticket_request.title,
        ticket_request.description,
        ticket_request.is_vague,
    )
    normalized_base_url = _normalize_servicenow_instance_base_url(active_config.servicenow.instance_url)
    first_issue_type = active_config.servicenow.issue_types[0] if active_config.servicenow.issue_types else None
    table_name = first_issue_type.table_name if first_issue_type else "incident"
    incident_url = f"{normalized_base_url}/api/now/table/{urllib.parse.quote(table_name)}"
    incident_request_obj = urllib.request.Request(
        incident_url,
        data=json.dumps(incident_payload).encode("utf-8"),
        headers=_build_servicenow_request_headers(
            active_config.servicenow.username, active_config.servicenow.password
        ),
        method="POST",
    )
    try:
        with urllib.request.urlopen(incident_request_obj, timeout=INCIDENT_CREATION_TIMEOUT_SECONDS) as incident_response:
            raw_payload = json.loads(incident_response.read().decode("utf-8"))
    except urllib.error.HTTPError as http_error:
        error_body = http_error.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=502, detail=f"ServiceNow incident creation failed (HTTP {http_error.code}): {error_body}")
    except Exception as creation_error:
        raise HTTPException(status_code=502, detail=f"ServiceNow incident creation failed: {creation_error}")
    created_record = raw_payload.get("result") if isinstance(raw_payload, dict) else None
    if not isinstance(created_record, dict):
        raise HTTPException(status_code=502, detail="ServiceNow response did not include a result object.")
    incident_number = str(created_record.get("number") or "").strip()
    incident_sys_id = str(created_record.get("sys_id") or "").strip()
    if not incident_number or not incident_sys_id:
        raise HTTPException(status_code=502, detail="ServiceNow response is missing number/sys_id fields.")
    if ticket_request.is_vague:
        expected_behavior = (
            "This ticket is intentionally under-specified so the HITL clarification checkpoint fires. "
            "With SimHITL on, the testbot will answer the PO clarification question and the ticket "
            "will be re-evaluated and — if clarified enough — flow through to a Jira Ready-for-Dev issue."
        )
    else:
        expected_behavior = (
            "This ticket is fully specified and should pass Definition-of-Ready validation "
            "without requiring Product Owner clarification, flowing directly to a Jira Ready-for-Dev issue."
        )
    return LiveScenarioCreateResponse(
        scenario_name="custom",
        incident_number=incident_number,
        incident_sys_id=incident_sys_id,
        expected_behavior=expected_behavior,
    )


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
        notify_on_trigger_error=channel_request.notify_on_trigger_error,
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
    Verify the configured ServiceNow connection by making an AUTHENTICATED read.

    Returns 400 if ServiceNow settings have not been saved yet. A 401/403 means the stored
    credentials are invalid and the test FAILS (so a broken connection cannot show a misleading
    "Connected" — the previous URL-only ping did, which hid auth failures from the operator).
    """
    logger.info("POST /api/config/test-servicenow")
    active_config = store.get_active_config()
    if active_config is None or active_config.servicenow is None:
        raise HTTPException(
            status_code=400,
            detail="No ServiceNow configuration found. Save ServiceNow settings first.",
        )
    servicenow = active_config.servicenow
    # Authenticated read of a trivial record set — proves the credentials work, not just the URL.
    credentials = base64.b64encode(
        f"{servicenow.username}:{servicenow.password}".encode()
    ).decode()
    probe_url = f"{servicenow.instance_url.rstrip('/')}/api/now/table/incident?sysparm_limit=1"
    is_reachable, status_message, http_status_code = _authenticated_check(
        probe_url,
        {"Authorization": f"Basic {credentials}", "Accept": "application/json"},
    )
    return ConnectionTestResponse(
        is_reachable=is_reachable,
        status_message=status_message,
        http_status_code=http_status_code,
    )


@app.post("/api/config/servicenow/provision-push", response_model=ConnectionTestResponse)
async def provision_servicenow_push(
    request: ServiceNowProvisionPushRequest, store: StoreDep
) -> ConnectionTestResponse:
    """Create/update the ServiceNow Business Rule that pushes new incidents to the intake webhook.

    Self-provisioning the push integration so operators don't hand-build the rule in ServiceNow.
    Uses the saved ServiceNow credentials (must be ADMIN to write sys_script) and webhook secret;
    the browser supplies the public receiver URL. Returns 400 when ServiceNow or the webhook secret
    isn't configured yet.
    """
    logger.info("POST /api/config/servicenow/provision-push")
    active_config = store.get_active_config()
    if active_config is None or active_config.servicenow is None or not active_config.servicenow.instance_url:
        raise HTTPException(status_code=400, detail="No ServiceNow configuration found. Save ServiceNow settings first.")
    servicenow = active_config.servicenow
    webhook_secret = (servicenow.webhook_secret or "").strip()
    if not webhook_secret:
        raise HTTPException(
            status_code=400,
            detail="No ServiceNow webhook secret is configured, so the push can't be signed. Set a webhook secret first.",
        )
    from servicenow_provisioning import provision_push_business_rule

    is_ok, status_message = provision_push_business_rule(
        instance_url=servicenow.instance_url,
        username=servicenow.username,
        password=servicenow.password,
        webhook_url=request.webhook_url.strip(),
        webhook_secret=webhook_secret,
    )
    return ConnectionTestResponse(is_reachable=is_ok, status_message=status_message, http_status_code=None)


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
    Verify the configured Jira connection by making an AUTHENTICATED read (`/rest/api/3/myself`).

    Returns 400 if Jira settings have not been saved yet. A 401/403 means the stored email/API token
    are invalid and the test FAILS — consistent with the ServiceNow and GitHub tests, so a green
    result genuinely means "authenticated", not just "the URL responded".
    """
    logger.info("POST /api/config/test-jira")
    active_config = store.get_active_config()
    if active_config is None or active_config.jira is None:
        raise HTTPException(
            status_code=400,
            detail="No Jira configuration found. Save Jira settings first.",
        )
    jira = active_config.jira
    # Jira Cloud uses HTTP Basic auth with the account email as the username and an API token as the
    # password. /rest/api/3/myself is the cheapest authenticated endpoint (returns the current user).
    credentials = base64.b64encode(f"{jira.username}:{jira.api_token}".encode()).decode()
    probe_url = f"{jira.base_url.rstrip('/')}/rest/api/3/myself"
    is_reachable, status_message, http_status_code = _authenticated_check(
        probe_url,
        {"Authorization": f"Basic {credentials}", "Accept": "application/json"},
    )
    return ConnectionTestResponse(
        is_reachable=is_reachable,
        status_message=status_message,
        http_status_code=http_status_code,
    )


def _github_config_to_response(config: GitHubConnectionConfig | None) -> GitHubConfigResponse:
    """Convert stored GitHub config to its API response shape, masking the private key."""
    if config is None:
        return GitHubConfigResponse(
            repo="", app_id="", private_key="", installation_id="", default_labels=[], is_configured=False
        )
    return GitHubConfigResponse(
        repo=config.repo,
        app_id=config.app_id,
        # Never return the PEM; signal only whether one is stored.
        private_key=MASKED_SECRET_SENTINEL if config.private_key else "",
        installation_id=config.installation_id,
        default_labels=list(config.default_labels),
        is_configured=config.is_configured(),
    )


@app.get("/api/config/github", response_model=GitHubConfigResponse)
async def get_github_config(store: StoreDep) -> GitHubConfigResponse:
    """Return the saved GitHub write-connector settings (private key masked)."""
    logger.info("GET /api/config/github")
    active_config = store.get_active_config()
    return _github_config_to_response(active_config.github if active_config else None)


@app.put("/api/config/github", response_model=GitHubConfigResponse)
async def update_github_config(github_request: GitHubConfigRequest, store: StoreDep) -> GitHubConfigResponse:
    """Save GitHub write-connector settings, preserving the stored private key when masked."""
    logger.info("PUT /api/config/github")
    active_config = _get_or_create_default_full_config(store)
    # A masked private key means "keep what's stored" — never overwrite the PEM with the sentinel.
    stored_private_key = active_config.github.private_key if active_config.github else ""
    resolved_private_key = (
        stored_private_key
        if github_request.private_key == MASKED_SECRET_SENTINEL
        else github_request.private_key
    )
    new_github_config = GitHubConnectionConfig(
        repo=github_request.repo,
        app_id=github_request.app_id,
        private_key=resolved_private_key,
        installation_id=github_request.installation_id,
        default_labels=list(github_request.default_labels),
    )
    updated_config = dataclasses.replace(active_config, github=new_github_config)
    store.upsert_full_config(updated_config)
    return _github_config_to_response(new_github_config)


@app.post("/api/config/test-github", response_model=ConnectionTestResponse)
async def test_github_connection(store: StoreDep) -> ConnectionTestResponse:
    """Verify the stored GitHub App can authenticate and reach the configured repo.

    Mints a real installation token and reads the repo — so it proves the credentials end-to-end,
    not just network reachability. Returns 400 when GitHub settings have not been saved yet.
    """
    logger.info("POST /api/config/test-github")
    active_config = store.get_active_config()
    github_config = active_config.github if active_config else None
    if github_config is None or not github_config.is_configured():
        raise HTTPException(
            status_code=400,
            detail="No complete GitHub configuration found. Save repo, App ID, private key, and installation ID first.",
        )
    token_provider = GitHubInstallationTokenProvider(
        app_id=github_config.app_id,
        private_key_pem=github_config.private_key,
        installation_id=github_config.installation_id,
    )
    write_client = GitHubWriteClient(repo=github_config.repo, token_provider=token_provider)
    is_reachable, status_message = write_client.test_connection()
    return ConnectionTestResponse(
        is_reachable=is_reachable,
        status_message=status_message,
        http_status_code=None,
    )


@app.post("/api/config/test-github-pr", response_model=ConnectionTestResponse)
async def test_github_pr_connection(store: StoreDep) -> ConnectionTestResponse:
    """Verify the GitHub PR-detection credentials (repo + personal access token) with an AUTHENTICATED
    read of the repository.

    This is the GitHub configuration surfaced on the Config → GitHub tab (auto-detect PRs by branch
    name). Returns 400 when the repo or token has not been saved yet; a 401/403 means the token is
    invalid so the test FAILS (no misleading "Connected").
    """
    logger.info("POST /api/config/test-github-pr")
    build_config = store.get_build_workflow_config()
    repo = (build_config.github_repo_url or "").strip()
    token = (build_config.github_api_token or "").strip()
    if not repo or not token:
        raise HTTPException(
            status_code=400,
            detail="No GitHub PR-detection configuration found. Save the repository and a personal access token first.",
        )
    probe_url = f"https://api.github.com/repos/{repo}"
    is_reachable, status_message, http_status_code = _authenticated_check(
        probe_url,
        {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "dbai-admin-console",
        },
    )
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


@app.post("/api/config/test-ai", response_model=AIConnectionTestResponse)
async def test_ai_connection(request_body: AIConnectionTestRequest, store: StoreDep) -> AIConnectionTestResponse:
    """
    Verify that the given AI provider API key is valid and that the model the provider
    actually uses matches the one configured.

    Accepts current form state in the request body so callers can test unsaved settings
    without committing them to the database first.  A successful result requires both
    is_reachable and is_model_match to be True — connectivity alone is not enough.

    When credential_reference is __KEY_STORED__, the stored key is loaded from the DB
    so the user can test without re-entering the key after saving.
    """
    logger.info(
        "POST /api/config/test-ai — provider=%s model=%s",
        request_body.ai_provider,
        request_body.model_name,
    )

    # Resolve __KEY_STORED__ sentinel to the actual stored credential before testing.
    resolved_credential_reference = request_body.credential_reference
    if request_body.credential_reference == _STORED_KEY_SENTINEL:
        active_config = store.get_active_config()
        if active_config is not None:
            resolved_credential_reference = active_config.runtime.ai_runtime.credential_reference

    is_reachable, is_model_match, actual_model_used, status_message, http_status_code = (
        _test_ai_provider_connection(
            ai_provider=request_body.ai_provider,
            model_name=request_body.model_name,
            credential_reference=resolved_credential_reference,
        )
    )
    return AIConnectionTestResponse(
        is_reachable=is_reachable,
        is_model_match=is_model_match,
        configured_model=request_body.model_name,
        actual_model_used=actual_model_used,
        status_message=status_message,
        http_status_code=http_status_code,
    )


@app.post("/api/config/ai-models", response_model=AIModelsResponse)
async def list_ai_models(request_body: AIModelsRequest, store: StoreDep) -> AIModelsResponse:
    """
    List the models the configured AI provider exposes for the supplied credential.

    Populates the runtime Model name dropdown with real, currently-valid model ids so
    operators cannot save a stale or misspelled name that the provider would reject.

    Accepts current form state so the dropdown can refresh against unsaved settings.
    When credential_reference is __KEY_STORED__, the stored key is loaded from the DB
    so the dropdown still populates after a refresh without re-entering the key.
    """
    logger.info("POST /api/config/ai-models — provider=%s", request_body.ai_provider)

    # Resolve __KEY_STORED__ sentinel to the actual stored credential before listing.
    resolved_credential_reference = request_body.credential_reference
    if request_body.credential_reference == _STORED_KEY_SENTINEL:
        active_config = store.get_active_config()
        if active_config is not None:
            resolved_credential_reference = active_config.runtime.ai_runtime.credential_reference

    model_ids, error_message = _fetch_ai_provider_models(
        ai_provider=request_body.ai_provider,
        credential_reference=resolved_credential_reference,
    )
    return AIModelsResponse(models=model_ids, error_message=error_message)


# ── First-run setup wizard endpoints ─────────────────────────────────────────


def _is_setup_required(credential_reference: str) -> bool:
    """Return True when no usable LLM API key has been stored yet.

    "Not yet configured" means either:
    - The credential_reference is empty (never touched).
    - The credential_reference is still the __KEY_STORED__ sentinel (startup_configure.py
      writes this value as a placeholder before a real key has been entered).
    - The credential_reference is any other non-RAW_KEY, non-env-var value that would
      resolve to an empty string at runtime.
    """
    if not credential_reference:
        return True
    if credential_reference == _STORED_KEY_SENTINEL:
        return True
    # If a raw (obfuscated) key is present the wizard has been completed.
    if credential_reference.startswith(_STORED_RAW_KEY_PREFIX):
        return False
    # If it looks like an env-var reference, accept it as configured only when the var
    # is actually set in the current environment.
    for env_var in _PROVIDER_CREDENTIAL_ENV_VAR.values():
        if credential_reference == env_var or credential_reference.endswith(f":{env_var}"):
            return not bool(os.getenv(env_var))
    # Anything else is treated as "not configured".
    return True


def _build_setup_status_response(credential_reference: str) -> SetupStatusResponse:
    """Build a SetupStatusResponse from the current credential_reference value."""
    required = _is_setup_required(credential_reference)
    return SetupStatusResponse(
        setup_required=required,
        reason=(
            "LLM API key not yet configured"
            if required
            else "LLM API key is configured"
        ),
        supported_providers=["anthropic", "openai", "gemini"],
        default_provider="anthropic",
        default_model="claude-haiku-4-5-20251001",
    )


@app.get("/api/setup/status", response_model=SetupStatusResponse)
async def get_setup_status(store: StoreDep) -> SetupStatusResponse:
    """Return whether first-run setup is needed.

    Setup is required when no LLM API key has been stored yet — i.e. the
    credential_reference in ai_runtime is empty or still holds the
    __KEY_STORED__ sentinel written by startup_configure.py.
    """
    logger.info("GET /api/setup/status")
    active_config = store.get_active_config()
    credential_reference = (
        active_config.runtime.ai_runtime.credential_reference
        if active_config is not None
        else ""
    )
    return _build_setup_status_response(credential_reference)


@app.post("/api/setup/configure-llm", response_model=SetupStatusResponse)
async def setup_configure_llm(
    request_body: SetupConfigureLLMRequest, store: StoreDep
) -> SetupStatusResponse:
    """Accept the LLM API key and model from the first-run wizard and persist them.

    This is a thin wrapper around the same store path used by PUT /api/config/runtime.
    The raw API key is obfuscated (base64) before being written to SQLite — it is never
    stored in plaintext and never returned to the caller.

    Returns the same shape as GET /api/setup/status so the wizard can confirm success
    by checking setup_required == False in a single round-trip.
    """
    logger.info(
        "POST /api/setup/configure-llm — provider=%s model=%s",
        request_body.provider,
        request_body.model_name,
    )

    provider_key = request_body.provider.strip().lower()
    if provider_key not in _PROVIDER_CREDENTIAL_ENV_VAR:
        supported = ", ".join(sorted(_PROVIDER_CREDENTIAL_ENV_VAR.keys()))
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported provider '{request_body.provider}'. Supported values: {supported}.",
        )

    active_config = _get_or_create_default_full_config(store)

    # Obfuscate the raw key the same way PUT /api/config/runtime does.
    obfuscated_key = _obfuscate_raw_api_key(request_body.api_key)

    # Build an updated ai_runtime that preserves all other fields.
    existing_ai = active_config.runtime.ai_runtime
    from admin_console_models import AIRuntimeConfig
    new_ai_runtime = AIRuntimeConfig(
        integration_mode=existing_ai.integration_mode,
        ai_provider=provider_key,
        model_name=request_body.model_name,
        credential_reference=obfuscated_key,
        system_prompt=existing_ai.system_prompt,
        temperature=existing_ai.temperature,
    )
    from admin_console_models import RuntimeExperienceConfig
    new_runtime = RuntimeExperienceConfig(
        is_enabled=active_config.runtime.is_enabled,
        conversation_policy=active_config.runtime.conversation_policy,
        ai_runtime=new_ai_runtime,
    )
    updated_config = dataclasses.replace(active_config, runtime=new_runtime)
    store.upsert_full_config(updated_config)

    return _build_setup_status_response(obfuscated_key)


@app.get("/api/setup/test-llm", response_model=AIConnectionTestResponse)
async def setup_test_llm(store: StoreDep) -> AIConnectionTestResponse:
    """Test the stored LLM connection with a minimal one-token prompt.

    Re-uses the same _test_ai_provider_connection helper as POST /api/config/test-ai
    but reads the provider, model, and credential from the database rather than
    requiring the caller to supply them.  Returns 400 when no API key is stored yet.
    """
    logger.info("GET /api/setup/test-llm")
    active_config = store.get_active_config()
    if active_config is None:
        raise HTTPException(status_code=400, detail="No configuration found. Complete the setup wizard first.")

    ai = active_config.runtime.ai_runtime
    if _is_setup_required(ai.credential_reference):
        raise HTTPException(
            status_code=400,
            detail="LLM API key not configured. Complete the setup wizard first.",
        )

    is_reachable, is_model_match, actual_model_used, status_message, http_status_code = (
        _test_ai_provider_connection(
            ai_provider=ai.ai_provider,
            model_name=ai.model_name,
            credential_reference=ai.credential_reference,
        )
    )
    return AIConnectionTestResponse(
        is_reachable=is_reachable,
        is_model_match=is_model_match,
        configured_model=ai.model_name,
        actual_model_used=actual_model_used,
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
    deleted_count = store.delete_all_stop_events()
    logger.info("Cleared %d stop event(s).", deleted_count)


# ── Field mapping configuration endpoints ─────────────────────────────────────


@app.get("/api/config/field-mappings", response_model=FieldMappingConfigResponse)
async def get_field_mapping_config(store: StoreDep) -> FieldMappingConfigResponse:
    """Return the current field mapping configuration, using defaults when none is stored."""
    logger.info("GET /api/config/field-mappings")
    mapping_config = store.get_field_mapping_config()
    return FieldMappingConfigResponse(
        jira_fields=[
            JiraFieldMappingEntryModel(
                jira_field_key=entry.jira_field_key,
                source=entry.source,
                label=entry.label,
                enabled=entry.enabled,
            )
            for entry in mapping_config.jira_fields
        ],
        snow_read_fields=[
            SnowReadFieldEntryModel(
                snow_field_name=entry.snow_field_name,
                maps_to=entry.maps_to,
                label=entry.label,
                enabled=entry.enabled,
            )
            for entry in mapping_config.snow_read_fields
        ],
        snow_write_fields=[
            SnowWriteBackFieldEntryModel(
                snow_field_name=entry.snow_field_name,
                value_source=entry.value_source,
                label=entry.label,
                enabled=entry.enabled,
            )
            for entry in mapping_config.snow_write_fields
        ],
    )


@app.put("/api/config/field-mappings", response_model=FieldMappingConfigResponse)
async def put_field_mapping_config(
    request_body: FieldMappingConfigRequest,
    store: StoreDep,
) -> FieldMappingConfigResponse:
    """Save the field mapping configuration and return the stored result."""
    logger.info("PUT /api/config/field-mappings")
    new_config = FieldMappingConfig(
        jira_fields=tuple(
            JiraFieldMappingEntry(
                jira_field_key=entry.jira_field_key,
                source=entry.source,
                label=entry.label,
                enabled=entry.enabled,
            )
            for entry in request_body.jira_fields
        ),
        snow_read_fields=tuple(
            SnowReadFieldEntry(
                snow_field_name=entry.snow_field_name,
                maps_to=entry.maps_to,
                label=entry.label,
                enabled=entry.enabled,
            )
            for entry in request_body.snow_read_fields
        ),
        snow_write_fields=tuple(
            SnowWriteBackFieldEntry(
                snow_field_name=entry.snow_field_name,
                value_source=entry.value_source,
                label=entry.label,
                enabled=entry.enabled,
            )
            for entry in request_body.snow_write_fields
        ),
    )
    store.upsert_field_mapping_config(new_config)
    logger.info("Field mapping configuration updated.")
    return FieldMappingConfigResponse(
        jira_fields=[
            JiraFieldMappingEntryModel(
                jira_field_key=entry.jira_field_key,
                source=entry.source,
                label=entry.label,
                enabled=entry.enabled,
            )
            for entry in new_config.jira_fields
        ],
        snow_read_fields=[
            SnowReadFieldEntryModel(
                snow_field_name=entry.snow_field_name,
                maps_to=entry.maps_to,
                label=entry.label,
                enabled=entry.enabled,
            )
            for entry in new_config.snow_read_fields
        ],
        snow_write_fields=[
            SnowWriteBackFieldEntryModel(
                snow_field_name=entry.snow_field_name,
                value_source=entry.value_source,
                label=entry.label,
                enabled=entry.enabled,
            )
            for entry in new_config.snow_write_fields
        ],
    )


# ── Build workflow run endpoints ──────────────────────────────────────────────


from admin_console_api_models import (
    BuildRunResponse,
    BuildWorkflowConfigRequest,
    BuildWorkflowConfigResponse,
    ProductionRunResponse,
    ProductionWorkflowConfigRequest,
    ProductionWorkflowConfigResponse,
    ResumeBuildRunRequest,
    ResumeProductionRunRequest,
    StartBuildRunRequest,
    StartProductionRunRequest,
    TestResultCallbackRequest,
)
from admin_console_models import BuildWorkflowConfig, ProductionWorkflowConfig
from repo_target import compute_owner_key, normalize_repository
from repo_entitlement import check_entitlement
from repo_run import RepoRunTarget, RunOutcome, TestRunResult
from repo_test_executor import RepoTestExecutor
from repo_run_queue import QueuedRun, RepoRunQueue


# Optional executor for member-targeted runs. The access token lives only in the trigger request, so
# a triggered run is held — token in memory — in the in-process queue and started by the executor
# when a concurrency slot frees (FR-016), then the token is dropped (FR-015). When no executor is
# configured the run is still created but no job starts (degraded). Tests inject a fake executor.
_repo_test_executor: RepoTestExecutor | None = None
_repo_test_executor_initialized = False
_repo_run_queue = RepoRunQueue(max_depth=int(os.getenv("REPO_TEST_QUEUE_DEPTH", "50")))


def _repo_run_cap() -> int:
    """Global concurrency cap for member test runs (DB-enforced across processes)."""
    return int(os.getenv("REPO_TEST_MAX_CONCURRENCY", "5"))


def _repo_callback_base_url() -> str:
    """Public base URL the test-runner job posts results back to."""
    return os.getenv("APP_PUBLIC_URL", "").rstrip("/")


def _get_repo_test_executor() -> RepoTestExecutor | None:
    """Lazily build the ACA Jobs executor from env (REPO_TEST_JOB_NAME / _RESOURCE_GROUP).

    Built with a very high internal cap because the real concurrency limit is enforced by the queue
    against a DB in-flight count (cross-process correct); the executor's own counter would not see
    completions reported via the callback in a different code path.
    """
    global _repo_test_executor, _repo_test_executor_initialized
    if _repo_test_executor_initialized:
        return _repo_test_executor
    _repo_test_executor_initialized = True
    mode = os.getenv("REPO_TEST_EXECUTOR", "").strip().lower()
    if mode == "sim":
        # Local/demo executor: no Azure, no real code execution — synthesizes results so the full
        # UI flow (queue → running → outcome) works on a developer machine. NOT for production.
        from repo_test_executor import SimRepoTestExecutor

        _repo_test_executor = SimRepoTestExecutor(
            resolve_default_database_path(),
            delay_seconds=float(os.getenv("REPO_TEST_SIM_DELAY_SECONDS", "2")),
        )
        return _repo_test_executor
    job_name = os.getenv("REPO_TEST_JOB_NAME", "")
    resource_group = os.getenv("REPO_TEST_RESOURCE_GROUP", "")
    subscription_id = os.getenv("AZURE_SUBSCRIPTION_ID", "")
    if job_name and resource_group and subscription_id:
        # Production: start ACA Job executions via the app's managed identity (Azure SDK), so no az
        # CLI or secrets live in the container. This is what REPO_TEST_MODE=aca in deploy.sh wires.
        from repo_test_executor import AzureSdkJobControlClient, ManagedIdentityJobExecutor

        client = AzureSdkJobControlClient(
            subscription_id,
            resource_group,
            job_name,
            container_name=os.getenv("REPO_TEST_JOB_CONTAINER") or None,
            image=os.getenv("REPO_TEST_JOB_IMAGE") or None,  # else resolved from the Job at runtime
        )
        _repo_test_executor = ManagedIdentityJobExecutor(client)
    elif job_name and resource_group:
        # Fallback for environments that have the az CLI available in-process (e.g. local dev).
        from repo_test_executor import AcaJobRepoTestExecutor

        _repo_test_executor = AcaJobRepoTestExecutor(job_name, resource_group, max_concurrency=10_000)
    return _repo_test_executor


def set_repo_test_executor(executor: RepoTestExecutor | None) -> None:
    """Inject the executor (used by tests; also lets a host wire a custom executor)."""
    global _repo_test_executor, _repo_test_executor_initialized
    _repo_test_executor = executor
    _repo_test_executor_initialized = True


def _drain_repo_run_queue(store: AdminConsoleStore) -> None:
    """Start any queued runs that now fit under the concurrency cap (safe no-op without an executor)."""
    executor = _get_repo_test_executor()
    if executor is None:
        return
    _repo_run_queue.process_pending(store, executor, _repo_run_cap(), _repo_callback_base_url())
from schemas import BuildState, ProductionState, WorkflowStatus
from uuid import uuid4


def _create_build_run_id() -> str:
    """Generate a unique, time-ordered build run identifier consistent with orchestrator format."""
    return (
        f"build_run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}"
        f"_{uuid4().hex[:8]}"
    )


def _create_production_run_id() -> str:
    """Generate a unique, time-ordered production run identifier consistent with orchestrator format."""
    return (
        f"production_run_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')}"
        f"_{uuid4().hex[:8]}"
    )


def _build_run_to_response(
    build_state: BuildState,
    resume_pending_context: str | None = None,
    store: "AdminConsoleStore | None" = None,
) -> BuildRunResponse:
    """Convert a BuildState domain object to its API response shape.

    When ``store`` is supplied, the per-run repository target (repo_ref/owner_key) and any recorded
    test result are included — never the access token (only the salted owner_key).
    """
    repo_ref = owner_key = test_outcome = test_summary = test_status = None
    if store is not None:
        target = store.get_build_run_repo_target(build_state.build_run_id)
        if target is not None:
            repo_ref = target.repo_ref
            owner_key = target.owner_key
        result = store.get_build_run_test_result(build_state.build_run_id)
        if result is not None:
            test_outcome = result.outcome
            test_summary = result.summary
        # Derive the live status: a recorded outcome is terminal; otherwise queued vs running comes
        # from whether the job has been started (FR-012 — visible run lifecycle).
        if target is not None:
            if test_outcome is not None:
                test_status = test_outcome
            else:
                callback_state = store.get_callback_state(build_state.build_run_id)
                if callback_state is not None:
                    is_started, _is_used = callback_state
                    test_status = "running" if is_started else "queued"
    return BuildRunResponse(
        build_run_id=build_state.build_run_id,
        intake_ticket_id=build_state.intake_ticket_id,
        jira_issue_id=build_state.jira_issue_id,
        jira_issue_url=build_state.jira_issue_url,
        workflow_status=str(build_state.workflow_status),
        assigned_developer=build_state.assigned_developer,
        pr_url=build_state.pr_url,
        pr_review_decision=build_state.pr_review_decision,
        merge_timestamp=build_state.merge_timestamp,
        error_message=build_state.error_message,
        error_phase=build_state.error_phase,
        created_timestamp=build_state.created_timestamp,
        updated_timestamp=build_state.updated_timestamp,
        resume_pending_context=resume_pending_context,
        repo_ref=repo_ref,
        owner_key=owner_key,
        test_outcome=test_outcome,
        test_summary=test_summary,
        test_status=test_status,
    )


def _production_run_to_response(
    production_state: ProductionState,
    resume_pending_context: str | None = None,
) -> ProductionRunResponse:
    """Convert a ProductionState domain object to its API response shape."""
    return ProductionRunResponse(
        production_run_id=production_state.production_run_id,
        build_run_id=production_state.build_run_id,
        jira_issue_id=production_state.jira_issue_id,
        jira_issue_url=production_state.jira_issue_url,
        deployed_version=production_state.deployed_version,
        deployed_environment=production_state.deployed_environment,
        workflow_status=str(production_state.workflow_status),
        verification_decision=production_state.verification_decision,
        verification_timestamp=production_state.verification_timestamp,
        defects_detected=list(production_state.defects_detected),
        enhancement_signals=list(production_state.enhancement_signals),
        spawned_intake_run_ids=list(production_state.spawned_intake_run_ids),
        error_message=production_state.error_message,
        error_phase=production_state.error_phase,
        created_timestamp=production_state.created_timestamp,
        updated_timestamp=production_state.updated_timestamp,
        resume_pending_context=resume_pending_context,
    )


def _build_workflow_config_to_response(config: BuildWorkflowConfig) -> BuildWorkflowConfigResponse:
    """Convert a BuildWorkflowConfig domain object to its API response shape.

    The GitHub API token is masked in responses so it never appears in logs or
    browser history — the same sentinel pattern used for ServiceNow and Jira.
    """
    return BuildWorkflowConfigResponse(
        assignment_mode=config.assignment_mode,
        default_developer=config.default_developer,
        developer_roster=list(config.developer_roster),
        github_repo_url=config.github_repo_url,
        github_api_token=MASKED_SECRET_SENTINEL if config.github_api_token else "",
        github_branch_pattern=config.github_branch_pattern,
        ai_planning_enabled=config.ai_planning_enabled,
        ai_planning_model_override=config.ai_planning_model_override,
        plan_notification_channel=config.plan_notification_channel,
        pr_review_notification_channel=config.pr_review_notification_channel,
        jql_roster_query=config.jql_roster_query,
        jql_roster_cache_minutes=config.jql_roster_cache_minutes,
    )


def _production_workflow_config_to_response(
    config: ProductionWorkflowConfig,
) -> ProductionWorkflowConfigResponse:
    """Convert a ProductionWorkflowConfig domain object to its API response shape."""
    return ProductionWorkflowConfigResponse(
        default_verifier=config.default_verifier,
        verify_notification_channel=config.verify_notification_channel,
        monitoring_enabled=config.monitoring_enabled,
        monitoring_poll_interval_seconds=config.monitoring_poll_interval_seconds,
        analytics_enabled=config.analytics_enabled,
        defect_intake_auto_spawn=config.defect_intake_auto_spawn,
        monitoring_provider_type=config.monitoring_provider_type,
        azure_app_insights_app_id=config.azure_app_insights_app_id,
        azure_app_insights_query_window_minutes=config.azure_app_insights_query_window_minutes,
    )


# ── Pipeline unified work-item endpoint ───────────────────────────────────────

_STAGE_BY_EVENT_TYPE: dict[str, str] = {
    "workflow_started": "intake",
    "workflow_resumed": "intake",
    "workflow_completed": "jira",
    "workflow_failed": "intake",
    "dor_validation": "intake",
    "gap_analysis": "intake",
    "hitl_checkpoint_created": "hitl",
    "hitl_checkpoint": "hitl",
    "discord_reply_received": "hitl",
    "llm_classified": "hitl",
    "checkpoint_resolved": "hitl",
    "clarification_sent": "hitl",
    "sla_breach": "hitl",
    # Build phase events (logged by build_workflow_orchestrator)
    "build_assigned": "build",
    "ai_plan_generated": "build",
    "pr_submitted": "build",
    "pr_reviewed": "build",
    "merged": "build",
    "deployed": "production",
    "defect_detected": "production",
    "production_verified": "production",
}

_STATUS_BY_LEVEL: dict[str, str] = {
    "success": "success",
    "info": "info",
    "warning": "warning",
    "error": "error",
}


def _execution_log_to_event(entry: Any) -> PipelineEventResponse:
    """Map a WorkflowExecutionLogEntry to a PipelineEventResponse."""
    stage = _STAGE_BY_EVENT_TYPE.get(entry.event_type, "intake")
    status = _STATUS_BY_LEVEL.get(entry.level, "info")
    detail = entry.detail or {}
    link_url = detail.get("jira_issue_url") or detail.get("pr_url") or None
    link_label = detail.get("jira_issue_id") or None
    return PipelineEventResponse(
        event_id=entry.log_id,
        timestamp=entry.created_at,
        stage=stage,
        event_type=entry.event_type,
        message=entry.message,
        status=status,
        link_url=link_url,
        link_label=link_label,
    )


def _build_state_events(build: Any) -> list[PipelineEventResponse]:
    """Synthesise pipeline events from a BuildState's timestamps."""
    events = []
    if build.assigned_timestamp:
        events.append(PipelineEventResponse(
            event_id=f"build-assigned-{build.build_run_id}",
            timestamp=build.assigned_timestamp,
            stage="build", event_type="build_assigned",
            message=f"Developer assigned: {build.assigned_developer or 'TBD'}",
            status="info",
        ))
    if build.plan_generated_timestamp:
        events.append(PipelineEventResponse(
            event_id=f"build-plan-{build.build_run_id}",
            timestamp=build.plan_generated_timestamp,
            stage="build", event_type="ai_plan_generated",
            message="AI implementation plan generated",
            status="success",
        ))
    if build.pr_submitted_timestamp and build.pr_url:
        events.append(PipelineEventResponse(
            event_id=f"build-pr-{build.build_run_id}",
            timestamp=build.pr_submitted_timestamp,
            stage="build", event_type="pr_submitted",
            message="Pull request submitted",
            status="info", link_url=build.pr_url, link_label="View PR",
        ))
    if build.pr_review_timestamp:
        decision = build.pr_review_decision or "reviewed"
        events.append(PipelineEventResponse(
            event_id=f"build-review-{build.build_run_id}",
            timestamp=build.pr_review_timestamp,
            stage="build", event_type="pr_reviewed",
            message=f"PR review: {decision}",
            status="success" if "approve" in (decision or "") else "warning",
        ))
    if build.merge_timestamp:
        events.append(PipelineEventResponse(
            event_id=f"build-merge-{build.build_run_id}",
            timestamp=build.merge_timestamp,
            stage="build", event_type="merged",
            message="Merged and deploying",
            status="success",
        ))
    return events


def _production_state_events(prod: Any) -> list[PipelineEventResponse]:
    """Synthesise pipeline events from a ProductionState's timestamps."""
    events = []
    if prod.deployment_timestamp:
        events.append(PipelineEventResponse(
            event_id=f"prod-deploy-{prod.production_run_id}",
            timestamp=prod.deployment_timestamp,
            stage="production", event_type="deployed",
            message=f"Deployed to {prod.deployed_environment}",
            status="success",
        ))
    if prod.verification_timestamp:
        decision = prod.verification_decision or "verified"
        events.append(PipelineEventResponse(
            event_id=f"prod-verify-{prod.production_run_id}",
            timestamp=prod.verification_timestamp,
            stage="production", event_type="verified",
            message=f"Production verified: {decision}",
            status="success" if decision == "verified" else "error",
        ))
    for idx, defect in enumerate(prod.defects_detected or []):
        events.append(PipelineEventResponse(
            event_id=f"prod-defect-{prod.production_run_id}-{idx}",
            timestamp=prod.updated_timestamp,
            stage="production", event_type="defect_detected",
            message=defect.get("description", "Defect detected in production"),
            status="error",
        ))
    return events


def _derive_overall_status(
    log_events: list[Any],
    build: Any | None,
    prod: Any | None,
    has_pending_hitl: bool,
    is_escalated: bool = False,
) -> str:
    """Derive a single overall status string for the work item."""
    # An escalated checkpoint is still pending, but the response SLA breached and it went to senior
    # review — surface that distinctly so the UI shows "Escalated" rather than plain pending.
    if is_escalated:
        return "escalated"
    if has_pending_hitl:
        return "pending_hitl"
    if prod is not None:
        status_val = str(prod.workflow_status)
        if "COMPLETE" in status_val:
            return "complete"
        if "MONITOR" in status_val:
            return "in_production"
        return "in_production"
    if build is not None:
        status_val = str(build.workflow_status)
        # DEPLOYED is the deterministic SDLC terminal (deploy succeeded, Jira → Done) — the ticket is
        # complete. Check it BEFORE the "DEPLOY" substring so DEPLOYED isn't mislabeled "deploying".
        if "DEPLOYED" in status_val:
            return "complete"
        if "DEPLOY" in status_val:
            return "deploying"
        if "ERROR" in status_val:
            return "error"
        return "building"
    # Derive status from execution log event types when no run object is linked.
    # This covers work items whose build/production events were logged under the
    # Jira ID rather than the SNow INC number (pre-fix logs).
    event_types = {e.event_type for e in log_events}
    if "workflow_failed" in event_types:
        return "error"
    _production_event_types = {"deployed", "production_verified", "defect_detected", "verified"}
    _build_event_types = {"build_assigned", "ai_plan_generated", "pr_submitted", "pr_reviewed", "merged"}
    if _production_event_types & event_types:
        # Has production events — check if it completed clean or has defects
        if "defect_detected" in event_types:
            return "in_production"
        return "complete"
    if _build_event_types & event_types:
        return "building"
    if "workflow_completed" in event_types:
        return "building"
    return "intake"


def _aggregate_pipeline_work_items(store: "AdminConsoleStore") -> list[PipelineWorkItemResponse]:
    """Join execution log, build runs, production runs and stop events into work items."""
    all_log_entries = store.list_execution_log_entries(limit=2000)
    all_build_runs = store.list_build_runs()
    all_production_runs = store.list_production_runs()
    pending_stop_events = store.list_pending_stop_events()

    # Fetch Langfuse config once; used to generate per-trace deep-links.
    # project_id is populated when the operator clicks "Test Connection" on the
    # Observability config page — trace links are omitted until then.
    active_config = store.get_active_config()
    langfuse_cfg = active_config.langfuse if active_config else None

    # Primary key: intake_ticket_id (SNow INC number).
    # Fallback key: jira_issue_id — covers work items whose execution log
    # entries were written under the Jira ID before the intake_ticket_id fix.
    build_by_ticket: dict[str, Any] = {b.intake_ticket_id: b for b in all_build_runs}
    build_by_jira: dict[str, Any] = {b.jira_issue_id: b for b in all_build_runs}
    prod_by_build: dict[str, Any] = {p.build_run_id: p for p in all_production_runs}
    pending_ticket_ids: set[str] = set()
    escalated_ticket_ids: set[str] = set()
    for stop_event in pending_stop_events:
        ticket_id = str(stop_event.workflow_name or "").split(" — ")[0].strip()
        if ticket_id:
            pending_ticket_ids.add(ticket_id)
            # The SLA escalation sweep stamps escalation_state on the stop event payload; surface it
            # so an escalated checkpoint reads as "Escalated", not plain pending.
            if str((stop_event.payload or {}).get("escalation_state") or "").lower() == "escalated":
                escalated_ticket_ids.add(ticket_id)

    entries_by_ticket: dict[str, list[Any]] = {}
    for entry in all_log_entries:
        entries_by_ticket.setdefault(entry.ticket_id, []).append(entry)

    # Merge Jira-keyed entry groups into their ServiceNow-keyed counterpart. Early build
    # execution-log entries were written under the Jira ID (e.g. SBRO-28) before the
    # intake_ticket_id fix, so the same build run showed up as two cards — one keyed by the
    # INC number, one by the Jira key. Fold the Jira-keyed entries into the INC-keyed group
    # (keyed by the build run's intake_ticket_id) and drop the duplicate.
    for build_run in all_build_runs:
        jira_key = build_run.jira_issue_id
        intake_key = build_run.intake_ticket_id
        if jira_key and intake_key and jira_key != intake_key and jira_key in entries_by_ticket:
            entries_by_ticket.setdefault(intake_key, []).extend(entries_by_ticket.pop(jira_key))

    work_items: list[PipelineWorkItemResponse] = []
    for ticket_id, entries in entries_by_ticket.items():
        sorted_entries = sorted(entries, key=lambda e: e.created_at)
        build = build_by_ticket.get(ticket_id) or build_by_jira.get(ticket_id)
        prod = prod_by_build.get(build.build_run_id) if build else None
        has_pending_hitl = ticket_id in pending_ticket_ids
        is_escalated = ticket_id in escalated_ticket_ids

        title_entry = next(
            (e for e in sorted_entries if e.event_type == "workflow_started"), None
        )
        ticket_title = title_entry.message if title_entry else ticket_id

        jira_entry = next(
            (e for e in sorted_entries if e.event_type == "workflow_completed"), None
        )
        # The intake completion event records the Jira reference under detail keys "jira_id"/"jira_url"
        # (see langgraph_orchestrator); accept the legacy "jira_issue_*" names too. Falling back to the
        # event detail surfaces the Jira link even before a build run exists (push ready-path tickets).
        completion_detail = (jira_entry.detail or {}) if jira_entry else {}
        jira_issue_id = (
            (build.jira_issue_id if build else None)
            or completion_detail.get("jira_id")
            or completion_detail.get("jira_issue_id")
        )
        jira_issue_url = (
            (build.jira_issue_url if build else None)
            or completion_detail.get("jira_url")
            or completion_detail.get("jira_issue_url")
        )

        events: list[PipelineEventResponse] = [
            _execution_log_to_event(e) for e in sorted_entries
        ]
        if build:
            events.extend(_build_state_events(build))
        if prod:
            events.extend(_production_state_events(prod))
        events.sort(key=lambda ev: ev.timestamp)

        overall_status = _derive_overall_status(sorted_entries, build, prod, has_pending_hitl, is_escalated)
        has_defect = bool(prod and prod.defects_detected)

        # Prefer the production run_id for the trace link (most recent activity);
        # fall back to the build run_id when no production run exists yet.
        primary_trace_id = (
            (prod.production_run_id if prod else None)
            or (build.build_run_id if build else None)
        )
        work_items.append(PipelineWorkItemResponse(
            ticket_id=ticket_id,
            ticket_title=ticket_title,
            jira_issue_id=jira_issue_id,
            jira_issue_url=jira_issue_url,
            overall_status=overall_status,
            has_pending_hitl=has_pending_hitl,
            has_defect=has_defect,
            pr_url=build.pr_url if build else None,
            created_at=sorted_entries[0].created_at if sorted_entries else "",
            updated_at=sorted_entries[-1].created_at if sorted_entries else "",
            build_run_id=build.build_run_id if build else None,
            production_run_id=prod.production_run_id if prod else None,
            langfuse_trace_url=_build_langfuse_trace_url(langfuse_cfg, primary_trace_id),
            events=events,
        ))

    work_items.sort(key=lambda wi: wi.updated_at, reverse=True)
    return work_items


@app.get("/api/pipeline/work-items", response_model=list[PipelineWorkItemResponse])
async def get_pipeline_work_items(
    store: StoreDep,
    status_filter: str | None = None,
) -> list[PipelineWorkItemResponse]:
    """Return all work items as a unified timeline, optionally filtered by status.

    Each work item is keyed by the originating ServiceNow ticket ID and contains
    chronological events from the intake, HITL, Jira, build, and production phases.
    Use status_filter to scope to: pending_hitl | building | deploying |
    in_production | complete | error | intake.
    """
    logger.info("GET /api/pipeline/work-items — status_filter=%s", status_filter)
    items = _aggregate_pipeline_work_items(store)
    if status_filter:
        items = [item for item in items if item.overall_status == status_filter]
    return items


@app.get("/api/runs/{thread_id}/checkpoints")
async def get_run_checkpoints(thread_id: str) -> dict:
    """Return the LangGraph checkpoint timeline for a given run (thread_id).

    Each entry in the timeline corresponds to one saved checkpoint — typically one
    per node that completed in the graph.  Requires LANGGRAPH_CHECKPOINTER_BACKEND=postgres;
    returns an empty list with backend='unavailable' when SQLite or unconfigured.
    """
    logger.info("GET /api/runs/%s/checkpoints", thread_id)
    if _checkpoint_reader is None:
        return {"thread_id": thread_id, "checkpoints": [], "backend": "unavailable"}

    config: dict = {"configurable": {"thread_id": thread_id}}
    checkpoints = []
    try:
        async for cp_tuple in _checkpoint_reader.alist(config, limit=200):
            cp_id = (cp_tuple.config.get("configurable") or {}).get("checkpoint_id")
            parent_cp_id = None
            if cp_tuple.parent_config:
                parent_cp_id = (cp_tuple.parent_config.get("configurable") or {}).get("checkpoint_id")

            meta = cp_tuple.metadata or {}
            cp_data = cp_tuple.checkpoint or {}

            # The writes dict is keyed by node name — the first key is the node that completed.
            writes = meta.get("writes") or {}
            node_name: str | None = next(iter(writes.keys()), None) if isinstance(writes, dict) else None

            checkpoints.append({
                "checkpoint_id": cp_id,
                "step": meta.get("step", 0),
                "node_name": node_name,
                "source": meta.get("source", "unknown"),
                "timestamp": cp_data.get("ts"),
                "parent_checkpoint_id": parent_cp_id,
            })
    except Exception as query_err:
        logger.warning("Could not list checkpoints for thread %s: %s", thread_id, query_err)
        return {"thread_id": thread_id, "checkpoints": [], "error": str(query_err)}

    # alist() returns newest-first; reverse so the timeline displays oldest-first.
    checkpoints.reverse()
    return {"thread_id": thread_id, "checkpoints": checkpoints, "backend": "postgres"}


@app.get("/api/pipeline/close-loop-links", response_model=CloseLoopLinksResponse)
async def get_close_loop_links() -> CloseLoopLinksResponse:
    """Return all Jira↔ServiceNow link records for the close-loop monitoring panel.

    Open links appear in the main table; recently closed links (last 20) appear in a
    collapsible section. The dod_block_reason field is populated when the DoD gate is
    blocking an otherwise-ready close.
    """
    if _jira_snow_link_registry is None:
        return CloseLoopLinksResponse(open_links=[], recently_closed=[])
    rows = _jira_snow_link_registry.all_links()
    open_links = []
    recently_closed = []
    for row in rows:
        jira_key, snow_id, snow_table, is_closed, created_at, closed_at, last_status, dod_reason = row
        item = CloseLoopLinkItem(
            jira_issue_key=jira_key,
            snow_ticket_identifier=snow_id,
            snow_table=snow_table,
            is_closed=bool(is_closed),
            created_at=created_at,
            closed_at=closed_at,
            last_jira_status=last_status,
            dod_block_reason=dod_reason,
        )
        if is_closed:
            recently_closed.append(item)
        else:
            open_links.append(item)
    return CloseLoopLinksResponse(open_links=open_links, recently_closed=recently_closed[:20])


@app.get("/api/pipeline/trigger-status", response_model=TriggerStatusResponse)
async def get_trigger_status() -> TriggerStatusResponse:
    """Return the latest heartbeat for every background trigger.

    Used by TriggerHealthBar to show green / amber (stale) / red (error) / grey (disabled)
    chips. Staleness is computed client-side from last_cycle_at vs expected_interval_seconds.
    Returns an empty list when the runner has never cycled.
    """
    if _trigger_heartbeat_store is None:
        return TriggerStatusResponse(triggers=[])
    heartbeats = _trigger_heartbeat_store.all_heartbeats()
    return TriggerStatusResponse(
        triggers=[
            TriggerHeartbeatItem(
                trigger_name=hb.trigger_name,
                display_name=hb.display_name,
                last_cycle_at=hb.last_cycle_at,
                last_cycle_ok=hb.last_cycle_ok,
                last_error=hb.last_error,
                is_enabled=hb.is_enabled,
                cycle_count=hb.cycle_count,
                expected_interval_seconds=hb.expected_interval_seconds,
            )
            for hb in heartbeats
        ]
    )


@app.post("/api/build-runs", response_model=BuildRunResponse, status_code=201)
async def start_build_run(
    request: StartBuildRunRequest, store: StoreDep
) -> BuildRunResponse:
    """Register a new build workflow run.

    Creates an initial BuildState with ASSIGNED status and persists it.  The runner
    (Phase 6) detects newly created runs and drives them through the
    BuildWorkflowOrchestrator to the first HITL checkpoint.
    """
    logger.info("POST /api/build-runs — jira_issue_id=%s repo=%s", request.jira_issue_id,
                request.repo_target.repository if request.repo_target else None)
    run_id = _create_build_run_id()
    now_iso = datetime.now(timezone.utc).isoformat()

    resolved_target: RepoRunTarget | None = None
    queued_run: QueuedRun | None = None
    if request.repo_target is not None:
        # Normalize the identifier (400 on malformed) BEFORE any network call or run creation.
        try:
            host, owner, repo = normalize_repository(request.repo_target.repository)
        except ValueError as normalization_error:
            raise HTTPException(status_code=400, detail=str(normalization_error))
        # Entitlement precheck: refuse an unauthorized target before any code is fetched (SC-004).
        entitlement = check_entitlement(owner, repo, request.repo_target.access_token)
        if not entitlement.allowed:
            raise HTTPException(status_code=403, detail=entitlement.reason)
        resolved_target = RepoRunTarget(
            build_run_id=run_id,
            host=host,
            owner=owner,
            repo=repo,
            owner_key=compute_owner_key(request.repo_target.access_token),
            branch=request.repo_target.branch,
            test_command=request.repo_target.test_command,
            created_at=now_iso,
        )
        timeout_seconds = request.repo_target.timeout_seconds or 600
        grant_token = uuid4().hex
        # Hold the run — token in memory — in the admission queue. The drainer starts it when a
        # concurrency slot frees, then drops the token (FR-015/FR-016). Only a FULL queue (true
        # overload) is rejected. Enqueue BEFORE persisting so a full queue persists nothing.
        executor = _get_repo_test_executor()
        if executor is not None:
            queued_run = QueuedRun(
                run_id=run_id,
                target=resolved_target,
                access_token=request.repo_target.access_token,
                callback_token=grant_token,
                timeout_seconds=timeout_seconds,
            )
            if not _repo_run_queue.enqueue(queued_run):
                raise HTTPException(status_code=503, detail="Test-run queue is full — please retry shortly.")

    build_state = BuildState(
        build_run_id=run_id,
        # A member repo run has no intake/Jira ticket — anchor those to the repo ref so the existing
        # state fields stay populated without inventing ticket ids.
        intake_ticket_id=request.intake_ticket_id or (resolved_target.repo_ref if resolved_target else ""),
        jira_issue_id=request.jira_issue_id or (resolved_target.repo_ref if resolved_target else ""),
        jira_issue_url=request.jira_issue_url,
        workflow_status=WorkflowStatus.ASSIGNED,
        created_timestamp=now_iso,
        updated_timestamp=now_iso,
    )
    store.upsert_build_run(build_state)

    if resolved_target is not None:
        # Persist the target (no token) and mint the single-use grant the job uses to post results.
        store.upsert_build_run_repo_target(resolved_target)
        grant_expiry = (
            datetime.now(timezone.utc) + timedelta(seconds=(queued_run.timeout_seconds if queued_run else 600) + 120)
        ).isoformat()
        store.mint_callback_grant(run_id, (queued_run.callback_token if queued_run else uuid4().hex), grant_expiry)
        # Drain now so the run starts immediately when there is capacity (low latency); otherwise it
        # waits in the queue and the drainer / next completion picks it up.
        if queued_run is not None:
            _drain_repo_run_queue(store)

    return _build_run_to_response(build_state, store=store)


@app.get("/api/build-runs", response_model=list[BuildRunResponse])
async def list_build_runs(
    store: StoreDep,
    status: str | None = Query(None, description="Filter by workflow_status value."),
    owner_key: str | None = Query(None, description="Return only member-test runs for this owner_key ('my runs')."),
) -> list[BuildRunResponse]:
    """List build workflow runs. Includes per-run repo target + test outcome; optional 'my runs' filter."""
    logger.info("GET /api/build-runs — status=%s owner_key=%s", status, bool(owner_key))
    build_states = store.list_build_runs(status_filter=status)
    responses = [_build_run_to_response(build_state, store=store) for build_state in build_states]
    if owner_key:
        responses = [r for r in responses if r.owner_key == owner_key]
    return responses


@app.get("/api/build-runs/{run_id}", response_model=BuildRunResponse)
async def get_build_run(run_id: str, store: StoreDep) -> BuildRunResponse:
    """Return the current state of a single build workflow run.

    Also reports whether a resume response is pending runner pickup.
    Returns 404 if the run does not exist.
    """
    logger.info("GET /api/build-runs/%s", run_id)
    build_state = store.get_build_run(run_id)
    if build_state is None:
        raise HTTPException(status_code=404, detail=f"Build run '{run_id}' not found.")
    pending_resume = store.get_build_resume_pending(run_id)
    resume_pending_context = pending_resume[0] if pending_resume else None
    return _build_run_to_response(build_state, resume_pending_context=resume_pending_context, store=store)


@app.post("/api/build-runs/{run_id}/test-results", status_code=200)
async def record_build_run_test_result(
    run_id: str, request: TestResultCallbackRequest, store: StoreDep, x_callback_token: str = Header(...)
) -> dict[str, str]:
    """Record the test outcome a test-runner job posts back for a run (point-to-any-repo).

    Authenticated by the single-use callback token bound to this run — a second post, an expired
    grant, a wrong token, or an unknown run is refused, so a hostile repo's code cannot post fake
    results for another run (FR-012). The outcome must be one of the defined terminal outcomes.
    """
    logger.info("POST /api/build-runs/%s/test-results — outcome=%s", run_id, request.outcome)
    if store.get_build_run(run_id) is None:
        raise HTTPException(status_code=404, detail=f"Build run '{run_id}' not found.")
    valid_outcomes = {outcome.value for outcome in RunOutcome}
    if request.outcome not in valid_outcomes:
        raise HTTPException(status_code=422, detail=f"outcome must be one of {sorted(valid_outcomes)}.")
    if not store.consume_callback_grant(run_id, x_callback_token):
        # 401 (bad/expired/missing grant) vs 409 (already reported) — both map to "not accepted".
        existing = store.get_build_run_test_result(run_id)
        if existing is not None:
            raise HTTPException(status_code=409, detail="Results already recorded for this run.")
        raise HTTPException(status_code=401, detail="Invalid or expired callback token.")
    target = store.get_build_run_repo_target(run_id)
    store.upsert_build_run_test_result(
        run_id,
        TestRunResult(
            outcome=request.outcome,
            summary=request.summary,
            detail_ref=request.detail,
            repo_ref=target.repo_ref if target else "",
            started_at=request.started_at,
            finished_at=request.finished_at,
        ),
    )
    # A run just finished → a concurrency slot freed; start the next queued run if any.
    _drain_repo_run_queue(store)
    return {"status": "recorded", "outcome": request.outcome}


@app.post("/api/build-runs/{run_id}/resume", response_model=BuildRunResponse, status_code=202)
async def resume_build_run(
    run_id: str, request: ResumeBuildRunRequest, store: StoreDep
) -> BuildRunResponse:
    """Submit a HITL response for a paused build workflow run.

    Writes the resume context and response to the store; the runner picks them up on the
    next poll cycle and calls BuildWorkflowOrchestrator.resume_workflow().  The API never
    invokes the orchestrator directly so the runner remains the single driver of execution.
    Returns 404 if the run does not exist.
    """
    logger.info(
        "POST /api/build-runs/%s/resume — resume_context=%s", run_id, request.resume_context
    )
    build_state = store.get_build_run(run_id)
    if build_state is None:
        raise HTTPException(status_code=404, detail=f"Build run '{run_id}' not found.")
    store.set_build_resume_pending(run_id, request.resume_context, request.responder_input)
    return _build_run_to_response(build_state, resume_pending_context=request.resume_context)


@app.get("/api/config/build-workflow", response_model=BuildWorkflowConfigResponse)
async def get_build_workflow_config(store: StoreDep) -> BuildWorkflowConfigResponse:
    """Return the current build workflow operational configuration."""
    logger.info("GET /api/config/build-workflow")
    config = store.get_build_workflow_config()
    return _build_workflow_config_to_response(config)


@app.put("/api/config/build-workflow", response_model=BuildWorkflowConfigResponse)
async def update_build_workflow_config(
    request: BuildWorkflowConfigRequest, store: StoreDep
) -> BuildWorkflowConfigResponse:
    """Save the build workflow operational configuration."""
    logger.info("PUT /api/config/build-workflow — assignment_mode=%s", request.assignment_mode)
    # Resolve GitHub token sentinel — keep the stored value when the UI submits '***'.
    existing_build_config = store.get_build_workflow_config()
    resolved_github_token = (
        existing_build_config.github_api_token
        if request.github_api_token == MASKED_SECRET_SENTINEL
        else request.github_api_token
    )
    new_config = BuildWorkflowConfig(
        assignment_mode=request.assignment_mode,
        default_developer=request.default_developer,
        developer_roster=tuple(request.developer_roster),
        github_repo_url=request.github_repo_url,
        github_api_token=resolved_github_token,
        github_branch_pattern=request.github_branch_pattern,
        ai_planning_enabled=request.ai_planning_enabled,
        ai_planning_model_override=request.ai_planning_model_override,
        plan_notification_channel=request.plan_notification_channel,
        pr_review_notification_channel=request.pr_review_notification_channel,
        jql_roster_query=request.jql_roster_query,
        jql_roster_cache_minutes=request.jql_roster_cache_minutes,
    )
    store.save_build_workflow_config(new_config)
    return _build_workflow_config_to_response(new_config)


# ── Production workflow run endpoints ──────────────────────────────────────────


@app.post("/api/production-runs", response_model=ProductionRunResponse, status_code=201)
async def start_production_run(
    request: StartProductionRunRequest, store: StoreDep
) -> ProductionRunResponse:
    """Register a new production verification workflow run.

    Creates an initial ProductionState with VERIFYING_PRODUCTION status and persists it.
    The runner (Phase 6) detects newly created runs and drives them through the
    ProductionWorkflowOrchestrator to the HITL verification checkpoint.
    """
    logger.info(
        "POST /api/production-runs — build_run_id=%s jira_issue_id=%s",
        request.build_run_id,
        request.jira_issue_id,
    )
    run_id = _create_production_run_id()
    now_iso = datetime.now(timezone.utc).isoformat()
    production_state = ProductionState(
        production_run_id=run_id,
        build_run_id=request.build_run_id,
        jira_issue_id=request.jira_issue_id,
        jira_issue_url=request.jira_issue_url,
        deployed_version=request.deployed_version,
        deployed_environment=request.deployed_environment,
        deployment_timestamp=now_iso,
        workflow_status=WorkflowStatus.VERIFYING_PRODUCTION,
        created_timestamp=now_iso,
        updated_timestamp=now_iso,
    )
    store.upsert_production_run(production_state)
    return _production_run_to_response(production_state)


@app.get("/api/production-runs", response_model=list[ProductionRunResponse])
async def list_production_runs(
    store: StoreDep,
    status: str | None = Query(None, description="Filter by workflow_status value."),
) -> list[ProductionRunResponse]:
    """List all production workflow runs, optionally filtered by status."""
    logger.info("GET /api/production-runs — status=%s", status)
    production_states = store.list_production_runs(status_filter=status)
    return [_production_run_to_response(state) for state in production_states]


@app.get("/api/production-runs/{run_id}", response_model=ProductionRunResponse)
async def get_production_run(run_id: str, store: StoreDep) -> ProductionRunResponse:
    """Return the current state of a single production workflow run.

    Also reports whether a resume response is pending runner pickup.
    Returns 404 if the run does not exist.
    """
    logger.info("GET /api/production-runs/%s", run_id)
    production_state = store.get_production_run(run_id)
    if production_state is None:
        raise HTTPException(status_code=404, detail=f"Production run '{run_id}' not found.")
    pending_resume = store.get_production_resume_pending(run_id)
    resume_pending_context = pending_resume[0] if pending_resume else None
    return _production_run_to_response(production_state, resume_pending_context=resume_pending_context)


@app.post("/api/production-runs/{run_id}/resume", response_model=ProductionRunResponse, status_code=202)
async def resume_production_run(
    run_id: str, request: ResumeProductionRunRequest, store: StoreDep
) -> ProductionRunResponse:
    """Submit a HITL response for a paused production workflow run.

    Writes the resume context and response to the store; the runner picks them up on the
    next poll cycle and calls ProductionWorkflowOrchestrator.resume_workflow().  The API
    never invokes the orchestrator directly.
    Returns 404 if the run does not exist.
    """
    logger.info(
        "POST /api/production-runs/%s/resume — resume_context=%s", run_id, request.resume_context
    )
    production_state = store.get_production_run(run_id)
    if production_state is None:
        raise HTTPException(status_code=404, detail=f"Production run '{run_id}' not found.")
    store.set_production_resume_pending(run_id, request.resume_context, request.responder_input)
    return _production_run_to_response(production_state, resume_pending_context=request.resume_context)


@app.get("/api/config/production-workflow", response_model=ProductionWorkflowConfigResponse)
async def get_production_workflow_config(store: StoreDep) -> ProductionWorkflowConfigResponse:
    """Return the current production workflow operational configuration."""
    logger.info("GET /api/config/production-workflow")
    config = store.get_production_workflow_config()
    return _production_workflow_config_to_response(config)


@app.put("/api/config/production-workflow", response_model=ProductionWorkflowConfigResponse)
async def update_production_workflow_config(
    request: ProductionWorkflowConfigRequest, store: StoreDep
) -> ProductionWorkflowConfigResponse:
    """Save the production workflow operational configuration."""
    logger.info(
        "PUT /api/config/production-workflow — monitoring_provider=%s",
        request.monitoring_provider_type,
    )
    new_config = ProductionWorkflowConfig(
        default_verifier=request.default_verifier,
        verify_notification_channel=request.verify_notification_channel,
        monitoring_enabled=request.monitoring_enabled,
        monitoring_poll_interval_seconds=request.monitoring_poll_interval_seconds,
        analytics_enabled=request.analytics_enabled,
        defect_intake_auto_spawn=request.defect_intake_auto_spawn,
        monitoring_provider_type=request.monitoring_provider_type,
        azure_app_insights_app_id=request.azure_app_insights_app_id,
        azure_app_insights_query_window_minutes=request.azure_app_insights_query_window_minutes,
    )
    store.save_production_workflow_config(new_config)
    return _production_workflow_config_to_response(new_config)


# ── Workflow library (read-only) ──────────────────────────────────────────────


@app.get("/api/workflows", response_model=list[WorkflowResponse])
async def list_workflows(store: StoreDep) -> list[WorkflowResponse]:
    """List the registered workflows (built-in first). Read-only — the viewer renders these."""
    logger.info("GET /api/workflows")
    # WorkflowResponse mirrors Workflow.to_dict() field-for-field (including the nested graph spec),
    # so Pydantic validates the dict straight into the typed response.
    return [WorkflowResponse(**workflow.to_dict()) for workflow in store.list_workflows()]


@app.get("/api/workflows/{playbook_id}", response_model=WorkflowResponse)
async def get_workflow(playbook_id: str, store: StoreDep) -> WorkflowResponse:
    """Return a single workflow (metadata + renderable graph). 404 if it does not exist."""
    logger.info("GET /api/workflows/%s", playbook_id)
    workflow = store.get_workflow(playbook_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"Workflow '{playbook_id}' not found.")
    return WorkflowResponse(**workflow.to_dict())


def _draft_workflow_from_request(request: WorkflowDraftRequest, store: AdminConsoleStore) -> Any:
    """Build a validated draft workflow from a spec.

    When ``request.steps`` is provided, routes to ``build_workflow_from_steps`` which supports
    mixed agent/connector/hitl_gate nodes. Falls back to ``build_linear_workflow`` (agent-only)
    when only ``worker_agent_ids`` is supplied.

    Raises ValueError (surfaced as 422) when the spec references unknown or non-worker agents.
    """
    if request.steps:
        from workflow_builder import WorkflowStep, build_workflow_from_steps
        from workflow_registry import LANE_SPINE
        workflow_steps = [
            WorkflowStep(kind=s.kind, label=s.label, agent_id=s.agent_id, lane=LANE_SPINE)
            for s in request.steps
        ]
        return build_workflow_from_steps(
            name=request.name,
            trigger=request.trigger,
            description=request.description,
            steps=workflow_steps,
            agents=store.list_agent_records(),
        )
    return build_linear_workflow(
        name=request.name,
        trigger=request.trigger,
        description=request.description,
        worker_agent_ids=request.worker_agent_ids,
        agents=store.list_agent_records(),
    )


@app.post("/api/workflows/draft", response_model=WorkflowResponse)
async def draft_playbook(request: WorkflowDraftRequest, store: StoreDep) -> WorkflowResponse:
    """Generate + validate a draft workflow from a spec, WITHOUT saving it.

    This is the 'generate' step: the draft is returned for the viewer to render and the operator to
    review. Nothing is written to the library until POST /api/workflows (the approval).
    """
    logger.info("POST /api/workflows/draft — name=%s steps=%s", request.name, request.worker_agent_ids)
    if not _is_dev_mode_enabled(store):
        raise HTTPException(status_code=403, detail=_DEV_MODE_GATED_DETAIL)
    try:
        draft = _draft_workflow_from_request(request, store)
    except ValueError as validation_error:
        raise HTTPException(status_code=422, detail=str(validation_error))
    return WorkflowResponse(**draft.to_dict())


@app.post("/api/workflows", response_model=WorkflowResponse, status_code=201)
async def create_playbook(request: WorkflowDraftRequest, store: StoreDep) -> WorkflowResponse:
    """Approve a draft and add it to the library (the HITL gate's commit step).

    The graph is re-built server-side from the validated spec — the client never supplies the graph,
    so an approved workflow is always well-formed and composed only from registered worker agents.
    """
    logger.info("POST /api/workflows — name=%s", request.name)
    if not _is_dev_mode_enabled(store):
        raise HTTPException(status_code=403, detail=_DEV_MODE_GATED_DETAIL)
    try:
        workflow = _draft_workflow_from_request(request, store)
    except ValueError as validation_error:
        raise HTTPException(status_code=422, detail=str(validation_error))
    store.upsert_workflow(workflow)
    return WorkflowResponse(**workflow.to_dict())


@app.delete("/api/workflows/{playbook_id}", status_code=204)
async def delete_workflow(playbook_id: str, store: StoreDep) -> None:
    """Delete a generated workflow. Built-in workflows (e.g. Workflow #1) are protected."""
    logger.info("DELETE /api/workflows/%s", playbook_id)
    existing = store.get_workflow(playbook_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Workflow '{playbook_id}' not found.")
    if existing.is_builtin:
        raise HTTPException(status_code=400, detail="Built-in workflows cannot be deleted.")
    store.delete_workflow(playbook_id)


@app.post("/api/workflows/{playbook_id}/run", response_model=WorkflowRunResponse)
async def run_playbook_endpoint(
    playbook_id: str, request: WorkflowRunRequest, store: StoreDep
) -> WorkflowRunResponse:
    """Run a workflow over the registry against a sample input and return the run trace.

    This wires the supervisor's workforce together: each agent step is executed in order. The
    analytical workers run offline (no credentials); connector-backed steps are honestly reported as
    skipped here and run live when a credentialed session injects their executors. 404 if absent.
    """
    logger.info("POST /api/workflows/%s/run", playbook_id)
    workflow = store.get_workflow(playbook_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"Workflow '{playbook_id}' not found.")
    run = run_workflow(workflow, request.sample_input, store.list_agent_records())
    return WorkflowRunResponse(**run.to_dict())


@app.post("/api/workflows/{playbook_id}/run-live", response_model=WorkflowRunResponse)
async def run_playbook_live(
    playbook_id: str, request: WorkflowRunRequest, store: StoreDep
) -> WorkflowRunResponse:
    """Run a workflow against the REAL connectors (ServiceNow / Jira / the LLM) and return the trace.

    This is the live, side-effecting counterpart to /run: connector steps actually execute (intake
    reads a real ticket; a Jira step creates a real issue), so the sample_input should carry the real
    ``ticket_id``. Requires the shared connector credentials to be configured (env / team.env, with
    the saved console config as a fallback); returns 503 when they are not. The synchronous runner —
    whose live executors bridge the async services with asyncio.run — is dispatched to a worker thread
    so it never collides with the API's event loop.
    """
    logger.info("POST /api/workflows/%s/run-live", playbook_id)
    workflow = store.get_workflow(playbook_id)
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"Workflow '{playbook_id}' not found.")
    # Fall back to the saved console config for any connector env the container doesn't already set.
    ensure_connector_env_from_store(store)
    try:
        executors = build_live_executors_from_environment()
    except Exception as configuration_error:  # noqa: BLE001 - surface a clear, actionable message
        raise HTTPException(
            status_code=503,
            detail=f"Live connectors are not configured: {configuration_error}",
        )
    agents = store.list_agent_records()
    run = await asyncio.to_thread(run_workflow, workflow, request.sample_input, agents, executors=executors)
    return WorkflowRunResponse(**run.to_dict())


# ── Agent registry (Agent Builder) ────────────────────────────────────────────


def _agent_record_from_request(
    request: AgentRecordRequest, *, agent_id: str, is_builtin: bool, created_at: str | None
) -> AgentRecord:
    """Build a domain AgentRecord from an inbound request, preserving server-owned fields.

    ``is_builtin`` and ``created_at`` are never taken from the client — they are decided by the
    server (a freshly created agent is custom; an edit preserves the existing values).
    """
    fields: dict[str, Any] = dict(
        agent_id=agent_id,
        name=request.name,
        kind=request.kind,
        description=request.description,
        system_prompt=request.system_prompt,
        model=request.model,
        connectors=list(request.connectors),
        io_contract=AgentIoContract(
            inputs=list(request.io_contract.inputs),
            outputs=list(request.io_contract.outputs),
        ),
        rails=dict(request.rails),
        is_builtin=is_builtin,
    )
    if created_at is not None:
        fields["created_at"] = created_at
    # AgentRecord.__post_init__ enforces a valid kind, a non-empty id, and a routing description.
    return AgentRecord(**fields)


@app.get("/api/agents", response_model=list[AgentRecordResponse])
async def list_agents(store: StoreDep) -> list[AgentRecordResponse]:
    """List the registered agents (built-in first). Feeds the Agent Builder's card + raw views."""
    logger.info("GET /api/agents")
    return [AgentRecordResponse(**record.to_dict()) for record in store.list_agent_records()]


@app.get("/api/agents/{agent_id}", response_model=AgentRecordResponse)
async def get_agent(agent_id: str, store: StoreDep) -> AgentRecordResponse:
    """Return a single agent record. 404 if it does not exist."""
    logger.info("GET /api/agents/%s", agent_id)
    record = store.get_agent_record(agent_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
    return AgentRecordResponse(**record.to_dict())


@app.get("/api/agents/{agent_id}/config-schema", response_model=AgentConfigSchemaResponse)
async def get_agent_config_schema(agent_id: str, store: StoreDep) -> AgentConfigSchemaResponse:
    """Return an agent's full behavior-driving config as a labeled, self-describing schema.

    Consolidates the agent record with the separately-stored validation criteria into one
    surface so nothing behavior-driving is hidden or raw-JSON-only (FR-001/003/004). Secret
    fields are sentinel-masked (FR-013); each field carries default-vs-override provenance
    (SC-007). 404 when the agent does not exist.
    """
    logger.info("GET /api/agents/%s/config-schema", agent_id)
    record = store.get_agent_record(agent_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
    active_config = store.get_active_config()
    validation = active_config.validation if active_config else None
    override = store.get_agent_config_override(agent_id)
    schema = build_agent_config_schema(record, validation, override)
    return AgentConfigSchemaResponse(**schema.to_dict())


def _resolved_config_schema_response(store: AdminConsoleStore, agent_id: str) -> AgentConfigSchemaResponse:
    """Re-resolve and project an agent's config schema (shared by GET/PUT/reset)."""
    record = store.get_agent_record(agent_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
    active_config = store.get_active_config()
    validation = active_config.validation if active_config else None
    override = store.get_agent_config_override(agent_id)
    return AgentConfigSchemaResponse(**build_agent_config_schema(record, validation, override).to_dict())


@app.put("/api/agents/{agent_id}/config", response_model=AgentConfigSchemaResponse)
async def update_agent_config(
    agent_id: str, request: AgentConfigUpdateRequest, store: StoreDep
) -> AgentConfigSchemaResponse:
    """Persist a sparse edit to an agent's behavior-driving config and return the re-resolved schema.

    One write path, used identically by the operator UI and the assistant (FR-008a). Edits are
    validated against the agent's schema first; an invalid edit is rejected (422) with a specific
    message and leaves the prior config intact (FR-006). The override survives cold-start re-seeding
    (FR-005) and takes effect on the next run (FR-012).
    """
    logger.info("PUT /api/agents/%s/config", agent_id)
    record = store.get_agent_record(agent_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
    try:
        sanitized_values = prepare_config_override(record, request.values)
    except ValueError as validation_error:
        raise HTTPException(status_code=422, detail=str(validation_error))
    if sanitized_values:
        store.upsert_agent_config_override(agent_id, sanitized_values)
    return _resolved_config_schema_response(store, agent_id)


@app.post("/api/agents/{agent_id}/config/reset", response_model=AgentConfigSchemaResponse)
async def reset_agent_config(
    agent_id: str, request: AgentConfigResetRequest, store: StoreDep
) -> AgentConfigSchemaResponse:
    """Reset specific fields (or the whole agent when field_keys is empty) to default (FR-007)."""
    logger.info("POST /api/agents/%s/config/reset — keys=%s", agent_id, request.field_keys or "ALL")
    record = store.get_agent_record(agent_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
    store.delete_agent_config_override_keys(agent_id, request.field_keys or None)
    return _resolved_config_schema_response(store, agent_id)


@app.post("/api/agents", response_model=AgentRecordResponse, status_code=201)
async def create_agent(request: AgentRecordRequest, store: StoreDep) -> AgentRecordResponse:
    """Create a new custom agent. A server-generated id is used when the request omits one."""
    logger.info("POST /api/agents — name=%s kind=%s", request.name, request.kind)
    if not _is_dev_mode_enabled(store):
        raise HTTPException(status_code=403, detail=_DEV_MODE_GATED_DETAIL)
    agent_id = (request.agent_id or "").strip() or f"agent_{uuid.uuid4().hex[:12]}"
    if store.get_agent_record(agent_id) is not None:
        raise HTTPException(status_code=409, detail=f"Agent '{agent_id}' already exists.")
    try:
        record = _agent_record_from_request(request, agent_id=agent_id, is_builtin=False, created_at=None)
    except ValueError as validation_error:
        raise HTTPException(status_code=422, detail=str(validation_error))
    store.upsert_agent_record(record)
    return AgentRecordResponse(**record.to_dict())


@app.put("/api/agents/{agent_id}", response_model=AgentRecordResponse)
async def update_agent(agent_id: str, request: AgentRecordRequest, store: StoreDep) -> AgentRecordResponse:
    """Edit an existing agent. Built-in agents may be edited (re-seeded on cold start); 404 if absent."""
    logger.info("PUT /api/agents/%s", agent_id)
    existing = store.get_agent_record(agent_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
    try:
        record = _agent_record_from_request(
            request, agent_id=agent_id, is_builtin=existing.is_builtin, created_at=existing.created_at
        )
    except ValueError as validation_error:
        raise HTTPException(status_code=422, detail=str(validation_error))
    store.upsert_agent_record(record)
    return AgentRecordResponse(**record.to_dict())


@app.delete("/api/agents/{agent_id}", status_code=204)
async def delete_agent(agent_id: str, store: StoreDep) -> None:
    """Delete a custom agent. Built-in agents are protected (the supervisor routes to them)."""
    logger.info("DELETE /api/agents/%s", agent_id)
    existing = store.get_agent_record(agent_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
    if existing.is_builtin:
        raise HTTPException(
            status_code=400,
            detail="Built-in agents cannot be deleted — the supervisor routes work to them.",
        )
    store.delete_agent_record(agent_id)


@app.post("/api/agents/{agent_id}/test", response_model=AgentTestResponse)
async def test_agent(agent_id: str, request: AgentTestRequest, store: StoreDep) -> AgentTestResponse:
    """Run an agent against a sample input (offline). 404 if the agent does not exist."""
    logger.info("POST /api/agents/%s/test", agent_id)
    if store.get_agent_record(agent_id) is None:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_id}' not found.")
    return AgentTestResponse(**run_agent_offline(agent_id, request.sample_input))


# ── ServiceNow push webhook — event-driven intake trigger (replaces polling) ──

_SERVICENOW_WEBHOOK_SIGNATURE_HEADER = "X-DBAI-Signature"


@app.post("/api/webhooks/servicenow")
async def servicenow_incident_webhook(request: Request, store: StoreDep) -> JSONResponse:
    """Receive a ServiceNow incident push (Business Rule → Outbound REST) and start intake.

    The inbound request cold-starts the (scale-to-zero) container; the handler drives intake to its
    first interrupt() and returns. HMAC-SHA256 over the raw body is verified against the configured
    ServiceNow ``webhook_secret``. Returns 401 (bad signature), 200 (ignored / duplicate), 202
    (accepted — intake started), or 503 (no webhook_secret configured).
    """
    from servicenow_webhook import handle_servicenow_incident_webhook
    from servicenow_push_trigger import start_intake_for_ticket, ticket_has_active_run

    raw_body = await request.body()
    signature = request.headers.get(_SERVICENOW_WEBHOOK_SIGNATURE_HEADER, "")

    active_config = store.get_active_config()
    secret = (
        active_config.servicenow.webhook_secret.strip()
        if active_config is not None and active_config.servicenow is not None
        else ""
    )
    if not secret:
        logger.warning("ServiceNow webhook hit but no webhook_secret is configured — returning 503.")
        return JSONResponse(
            status_code=503,
            content={"status": "not_configured", "detail": "ServiceNow webhook_secret is not set."},
        )

    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (ValueError, UnicodeDecodeError):
        payload = {}

    result = await handle_servicenow_incident_webhook(
        raw_body=raw_body,
        signature=signature,
        secret=secret,
        payload=payload,
        trigger=start_intake_for_ticket,
        already_processed=ticket_has_active_run,
    )

    status_to_http = {"unauthorized": 401, "ignored": 200, "duplicate": 200, "accepted": 202}
    return JSONResponse(status_code=status_to_http.get(result.get("status"), 200), content=result)


# ── Discord Interactions webhook — push-based HITL replies (button clicks) ────


@app.post("/api/webhooks/discord-interactions")
async def discord_interactions_webhook(request: Request) -> JSONResponse:
    """Receive a Discord interaction (button click / registration PING) and resume the run.

    Verifies Discord's Ed25519 signature against ``DISCORD_APP_PUBLIC_KEY`` (fail-closed → 401 when
    the key is unset or the signature is bad), answers the PING handshake, and on a HITL button click
    resolves the checkpoint via the shared resolver. Returns Discord's expected response envelope.
    """
    from discord_interactions import handle_discord_interaction
    from discord_interactions_resume import resume_checkpoint_from_button

    raw_body = await request.body()
    timestamp = request.headers.get("X-Signature-Timestamp", "")
    signature = request.headers.get("X-Signature-Ed25519", "")
    # Every Discord application that posts HITL buttons targets this one endpoint and signs with its
    # own key — DBAI-TestBot (primary path) and DBAI-BossBot (escalation). Verify against any.
    public_keys = [
        (os.getenv("DISCORD_APP_PUBLIC_KEY") or "").strip(),
        (os.getenv("DISCORD_BOSSBOT_PUBLIC_KEY") or "").strip(),
    ]

    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except (ValueError, UnicodeDecodeError):
        payload = {}

    result = await handle_discord_interaction(
        public_key_hex=public_keys,
        timestamp=timestamp,
        signature_hex=signature,
        raw_body=raw_body,
        payload=payload,
        resume=resume_checkpoint_from_button,
    )
    return JSONResponse(status_code=result["http_status"], content=result["response"])


# ── Multi-workflow blueprint endpoints ───────────────────────────────────────


def _named_blueprint_to_item(nb: "Any") -> NamedWorkflowBlueprintItem:
    """Convert a NamedWorkflowBlueprint domain object to its API response shape."""
    return NamedWorkflowBlueprintItem(
        blueprint_id=nb.blueprint_id,
        display_name=nb.display_name,
        routing_rules=[
            RoutingRuleModel(field=r.field, operator=r.operator, value=r.value)
            for r in nb.routing_rules
        ],
        is_default=nb.is_default,
        pipeline_steps=list(nb.blueprint.pipeline_steps),
        is_not_ready_path_enabled=nb.blueprint.is_not_ready_path_enabled,
        ready_path_steps=list(nb.blueprint.ready_path_steps),
        not_ready_path_steps=list(nb.blueprint.not_ready_path_steps),
    )


@app.get("/api/workflow-blueprints", response_model=WorkflowBlueprintsResponse)
async def list_workflow_blueprints() -> WorkflowBlueprintsResponse:
    """Return all named routable workflow blueprints from the active config.

    Each blueprint carries its display_name, auto-generated blueprint_id slug,
    routing_rules (field / operator / value triples), is_default flag, and the
    pipeline_steps sequence the runner executes for matched tickets.  Returns an
    empty list when no blueprints are configured — every ticket then takes the
    built-in Workflow #1 pipeline.
    """
    config = _console_store.get_active_config() if _console_store else None
    if config is None:
        return WorkflowBlueprintsResponse(blueprints=[])
    return WorkflowBlueprintsResponse(
        blueprints=[_named_blueprint_to_item(nb) for nb in config.workflow_blueprints]
    )


@app.post("/api/workflow-blueprints", response_model=NamedWorkflowBlueprintItem)
async def create_workflow_blueprint(request: UpsertNamedWorkflowBlueprintRequest) -> NamedWorkflowBlueprintItem:
    """Add a new named workflow blueprint to the active config.

    A blueprint_id slug is auto-generated from display_name (lowercase, non-
    alphanumeric runs replaced with hyphens). Collisions with existing IDs are
    resolved by appending a counter suffix (-2, -3, …).

    Routing rules are evaluated by the runner in list order using AND logic
    (all rules in a blueprint must match for it to be selected).  The
    is_default flag marks this blueprint as the catch-all fallback.
    Supported operators: equals, not_equals, contains, starts_with.

    Returns 404 when no active config exists; 503 when the store is not ready.
    """
    from admin_console_models import (
        NamedWorkflowBlueprint as _NamedWorkflowBlueprint,
        RoutingRule as _RoutingRule,
        WorkflowBlueprintConfig as _WorkflowBlueprintConfig,
    )
    import re as _re

    if _console_store is None:
        raise HTTPException(status_code=503, detail="Store not initialised")
    config = _console_store.get_active_config()
    if config is None:
        raise HTTPException(status_code=404, detail="No active config found")

    blueprint_id = _re.sub(r"[^a-z0-9]+", "-", request.display_name.lower()).strip("-") or "workflow"
    existing_ids = {nb.blueprint_id for nb in config.workflow_blueprints}
    base_id = blueprint_id
    counter = 2
    while blueprint_id in existing_ids:
        blueprint_id = f"{base_id}-{counter}"
        counter += 1

    new_blueprint = _NamedWorkflowBlueprint(
        blueprint_id=blueprint_id,
        display_name=request.display_name,
        routing_rules=[_RoutingRule(field=r.field, operator=r.operator, value=r.value) for r in request.routing_rules],
        is_default=request.is_default,
        blueprint=_WorkflowBlueprintConfig(
            pipeline_steps=list(request.pipeline_steps or _WorkflowBlueprintConfig.default().pipeline_steps),
            is_not_ready_path_enabled=request.is_not_ready_path_enabled,
            ready_path_steps=list(request.ready_path_steps),
            not_ready_path_steps=list(request.not_ready_path_steps),
        ),
    )
    updated_blueprints = list(config.workflow_blueprints) + [new_blueprint]
    import dataclasses as _dc
    updated_config = _dc.replace(config, workflow_blueprints=updated_blueprints)
    _console_store.upsert_full_config(updated_config)
    return _named_blueprint_to_item(new_blueprint)


@app.put("/api/workflow-blueprints/{blueprint_id}", response_model=NamedWorkflowBlueprintItem)
async def update_workflow_blueprint(
    blueprint_id: str, request: UpsertNamedWorkflowBlueprintRequest
) -> NamedWorkflowBlueprintItem:
    """Update an existing named workflow blueprint by ID.

    The blueprint_id path parameter is the stable slug — it does not change on
    update even if display_name is edited.  All fields (display_name, routing_rules,
    is_default, pipeline_steps) are replaced atomically with the request values.

    Returns 404 when the blueprint_id is not found or no active config exists.
    """
    from admin_console_models import (
        NamedWorkflowBlueprint as _NamedWorkflowBlueprint,
        RoutingRule as _RoutingRule,
        WorkflowBlueprintConfig as _WorkflowBlueprintConfig,
    )
    import dataclasses as _dc

    if _console_store is None:
        raise HTTPException(status_code=503, detail="Store not initialised")
    config = _console_store.get_active_config()
    if config is None:
        raise HTTPException(status_code=404, detail="No active config found")

    if not any(nb.blueprint_id == blueprint_id for nb in config.workflow_blueprints):
        raise HTTPException(status_code=404, detail=f"Blueprint '{blueprint_id}' not found")

    updated_blueprint = _NamedWorkflowBlueprint(
        blueprint_id=blueprint_id,
        display_name=request.display_name,
        routing_rules=[_RoutingRule(field=r.field, operator=r.operator, value=r.value) for r in request.routing_rules],
        is_default=request.is_default,
        blueprint=_WorkflowBlueprintConfig(
            pipeline_steps=list(request.pipeline_steps or _WorkflowBlueprintConfig.default().pipeline_steps),
            is_not_ready_path_enabled=request.is_not_ready_path_enabled,
            ready_path_steps=list(request.ready_path_steps),
            not_ready_path_steps=list(request.not_ready_path_steps),
        ),
    )
    updated_blueprints = [
        updated_blueprint if nb.blueprint_id == blueprint_id else nb
        for nb in config.workflow_blueprints
    ]
    updated_config = _dc.replace(config, workflow_blueprints=updated_blueprints)
    _console_store.upsert_full_config(updated_config)
    return _named_blueprint_to_item(updated_blueprint)


@app.delete("/api/workflow-blueprints/{blueprint_id}", status_code=204)
async def delete_workflow_blueprint(blueprint_id: str) -> None:
    """Remove a named workflow blueprint by ID.

    Deleting the default blueprint means subsequent unmatched tickets fall back
    to the built-in Workflow #1 pipeline.  The runner's orchestrator cache is
    not invalidated immediately — any in-flight tickets already routed to this
    blueprint will continue until their current run completes.

    Returns 204 on success; 404 when not found or no active config exists.
    """
    import dataclasses as _dc

    if _console_store is None:
        raise HTTPException(status_code=503, detail="Store not initialised")
    config = _console_store.get_active_config()
    if config is None:
        raise HTTPException(status_code=404, detail="No active config found")
    if not any(nb.blueprint_id == blueprint_id for nb in config.workflow_blueprints):
        raise HTTPException(status_code=404, detail=f"Blueprint '{blueprint_id}' not found")

    updated_blueprints = [nb for nb in config.workflow_blueprints if nb.blueprint_id != blueprint_id]
    updated_config = _dc.replace(config, workflow_blueprints=updated_blueprints)
    _console_store.upsert_full_config(updated_config)


# ── Reusable apps registry ────────────────────────────────────────────────────
# Register a repo once, build it into a shared volume, then run it on demand in an isolated,
# scale-to-zero container (no 24x7 cost). Apps are updatable (rebuild) and removable.

from admin_console_api_models import (
    AppResponse,
    AppResultCallbackRequest,
    RebuildAppRequest,
    RegisterAppRequest,
)
from app_executor import AppExecutor, SimAppExecutor
from app_registry_store import AppRegistryStore, AppStatus, RegisteredApp

_app_executor: AppExecutor | None = None


def _app_store() -> AppRegistryStore:
    """Open the apps registry store (shares the admin-console database file)."""
    return AppRegistryStore(database_path=resolve_default_database_path())


def _get_app_executor() -> AppExecutor:
    """Executor for building/running apps. Real ACA-Job + /apps-volume executor (managed identity)
    when configured; otherwise the in-process simulator so the flow works on a dev box / in demos."""
    global _app_executor
    if _app_executor is not None:
        return _app_executor
    mode = os.getenv("APP_EXECUTOR", "").strip().lower()
    job_name = os.getenv("REPO_TEST_JOB_NAME", "")
    resource_group = os.getenv("REPO_TEST_RESOURCE_GROUP", "")
    subscription_id = os.getenv("AZURE_SUBSCRIPTION_ID", "")
    callback_base_url = _repo_callback_base_url()
    if mode != "sim" and job_name and resource_group and subscription_id and callback_base_url:
        from app_executor import AcaAppExecutor
        from repo_test_executor import AzureSdkJobControlClient

        client = AzureSdkJobControlClient(
            subscription_id,
            resource_group,
            job_name,
            container_name=os.getenv("REPO_TEST_JOB_CONTAINER") or None,
            image=os.getenv("REPO_TEST_JOB_IMAGE") or None,
        )
        _app_executor = AcaAppExecutor(
            client, callback_base_url, database_path=resolve_default_database_path()
        )
    else:
        _app_executor = SimAppExecutor(database_path=resolve_default_database_path())
    return _app_executor


def set_app_executor(executor: AppExecutor | None) -> None:
    """Inject the apps executor (tests / custom host wiring)."""
    global _app_executor
    _app_executor = executor


def _app_to_response(app: RegisteredApp) -> AppResponse:
    return AppResponse(**vars(app))


@app.post("/api/apps", response_model=AppResponse, status_code=201)
async def register_app(request: RegisterAppRequest) -> AppResponse:
    """Register a reusable app and kick off its first build."""
    try:
        _host, owner, repo = normalize_repository(request.repository)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    store = _app_store()
    try:
        app = store.register(
            name=request.name,
            repo_url=f"https://github.com/{owner}/{repo}.git",
            repo_ref=f"{owner}/{repo}",
            branch=request.branch,
            build_command=request.build_command,
            run_command=request.run_command,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    _get_app_executor().build(app, request.access_token or None)
    return _app_to_response(store.get(app.app_id) or app)


@app.get("/api/apps", response_model=list[AppResponse])
async def list_registered_apps() -> list[AppResponse]:
    """All registered apps, newest first."""
    return [_app_to_response(app) for app in _app_store().list_apps()]


@app.get("/api/apps/{app_id}", response_model=AppResponse)
async def get_registered_app(app_id: str) -> AppResponse:
    """One app's current state (status, last build/run)."""
    app = _app_store().get(app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="App not found")
    return _app_to_response(app)


@app.post("/api/apps/{app_id}/run", response_model=AppResponse)
async def run_registered_app(app_id: str) -> AppResponse:
    """Run a built app on demand (isolated, scale-to-zero)."""
    store = _app_store()
    app = store.get(app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="App not found")
    if app.status != AppStatus.READY.value:
        raise HTTPException(status_code=409, detail=f"App is not ready to run (status: {app.status}).")
    _get_app_executor().run(app)
    return _app_to_response(store.get(app_id) or app)


@app.post("/api/apps/{app_id}/rebuild", response_model=AppResponse)
async def rebuild_registered_app(app_id: str, request: RebuildAppRequest) -> AppResponse:
    """Re-build an app from its repo (e.g. after the code changed)."""
    store = _app_store()
    app = store.get(app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="App not found")
    _get_app_executor().build(app, request.access_token or None)
    return _app_to_response(store.get(app_id) or app)


@app.delete("/api/apps/{app_id}", status_code=204)
async def delete_registered_app(app_id: str) -> None:
    """Remove an app from the registry (volume folder cleanup happens in the real executor)."""
    if not _app_store().delete(app_id):
        raise HTTPException(status_code=404, detail="App not found")


@app.post("/api/apps/{app_id}/result", status_code=204)
async def app_result_callback(
    app_id: str,
    request: AppResultCallbackRequest,
    x_callback_token: str = Header(...),
) -> None:
    """Receive a build/run outcome from the runner job and record it (single-use token)."""
    store = _app_store()
    if store.get(app_id) is None:
        raise HTTPException(status_code=404, detail="App not found")
    if not store.consume_callback(app_id, x_callback_token):
        raise HTTPException(status_code=401, detail="Invalid or already-used callback token")
    if request.phase == "build":
        store.set_build_result(
            app_id,
            succeeded=(request.outcome == "succeeded"),
            summary=request.summary,
            logs=request.detail,
        )
    else:
        store.set_run_result(
            app_id, outcome=request.outcome, summary=request.summary, logs=request.detail
        )


# ── Static file mount — SDLC Diagram Viewer ───────────────────────────────────

# Mounted last so it never shadows /api/* routes.
# The docs/ folder is the pre-built static viewer committed to the repo root.
# Guarded so a missing directory logs a warning instead of crashing the API.
if DIAGRAMS_VIEWER_STATIC_DIR.is_dir():
    app.mount(
        "/diagrams-viewer",
        StaticFiles(directory=str(DIAGRAMS_VIEWER_STATIC_DIR), html=True),
        name="diagrams-viewer",
    )
else:
    logger.warning(
        "Diagram viewer static directory not found at %s — /diagrams-viewer will not be served.",
        DIAGRAMS_VIEWER_STATIC_DIR,
    )
