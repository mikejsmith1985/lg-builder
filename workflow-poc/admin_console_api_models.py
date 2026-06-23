"""
Pydantic request and response models for the admin console REST API.

These models validate all inbound data and shape all outbound responses, keeping
the HTTP layer decoupled from the domain dataclasses in admin_console_models.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


# ── Request models ─────────────────────────────────────────────────────────────


class FlowRequest(BaseModel):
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


class ChatMessageRequest(BaseModel):
    """Inbound payload for one turn of the conversational workflow configurator.

    The response is streamed back as Server-Sent Events, so there is no response model —
    see POST /api/chat/message.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    message: str = Field(..., min_length=1, description="The operator's plain-English message.")
    session_id: str | None = Field(
        None,
        description="Existing chat session id to continue, or null to start a new session.",
    )


# ── Response models ────────────────────────────────────────────────────────────


class FlowResponse(BaseModel):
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
    # Explicit final decision so UIs can distinguish approved vs modified vs rejected.
    resolved_action: str | None = None
    created_at: str
    # Resolution timestamp for timeline and audit display when the event is no longer pending.
    resolved_at: str | None = None
    payload: dict[str, Any]


class ExecutionLogEntryResponse(BaseModel):
    """One event from the workflow execution log, returned by GET /api/execution-log."""

    log_id: str
    ticket_id: str
    checkpoint_id: str | None
    level: str
    event_type: str
    message: str
    actor: str | None
    detail: dict[str, Any]
    created_at: str


class StatusResponse(BaseModel):
    """Summary of current admin console health for dashboard display."""

    pending_stop_events_count: int
    active_watchers_count: int
    total_workflows_count: int
    total_routes_count: int


# ── Supported notification platforms ─────────────────────────────────────────

# Restricts notification channel creation to messaging platforms that the runner
# actively supports — prevents silent misconfiguration with unsupported webhook formats.
NotificationPlatform = Literal["discord", "teams", "slack", "webex"]
WorkflowStepId = Literal[
    "intake",
    "validation",
    "gap_analysis",
    "hitl_pause",
    "jira_create",
    "servicenow_writeback",
    "servicenow_close",
    "definition_of_done",
]


# ── ServiceNow request / response models ──────────────────────────────────────


class ServiceNowIssueTypeRequest(BaseModel):
    """Inbound payload for one ServiceNow issue type (table + per-type settings)."""

    issue_type_name: str = Field("Incident", min_length=1)
    table_name: str = Field("incident", min_length=1)
    poll_query_filter: str = Field("active=true")
    writeback_ready_comment: str = Field("DOR Met, proceed to dev")
    writeback_ready_state: str = Field("2")
    selected_fields: list[dict[str, str]] = Field(default_factory=list)
    display_field_names: list[str] = Field(default_factory=list)


class ServiceNowIssueTypeResponse(BaseModel):
    """One issue type configuration returned by the API."""

    issue_type_name: str
    table_name: str
    poll_query_filter: str
    writeback_ready_comment: str
    writeback_ready_state: str
    selected_fields: list[dict[str, str]] = Field(default_factory=list)
    display_field_names: list[str] = Field(default_factory=list)


class ServiceNowConfigRequest(BaseModel):
    """Inbound payload for saving ServiceNow connection and field-mapping settings."""

    model_config = ConfigDict(str_strip_whitespace=True)

    instance_url: str = Field(
        ..., min_length=8, description="ServiceNow instance URL, e.g. https://mycompany.service-now.com"
    )
    username: str = Field(..., min_length=1, description="ServiceNow username for API access.")
    password: str = Field(..., min_length=1, description="ServiceNow password or API key.")
    poll_ticket_limit: int = Field(10, ge=1, le=100, description="Maximum tickets fetched per poll cycle.")
    request_timeout_seconds: int = Field(20, ge=1, le=120, description="HTTP request timeout in seconds.")
    webhook_secret: str = Field("", description="Shared secret for validating inbound webhook signatures.")
    issue_types: list[ServiceNowIssueTypeRequest] = Field(
        default_factory=list,
        description="Per-issue-type configurations (Incident, Problem, Change Request, etc.).",
    )


class ServiceNowConfigResponse(BaseModel):
    """ServiceNow configuration returned by the API — sensitive fields are always masked."""

    instance_url: str
    username: str
    # Password is masked in every response so credentials never appear in logs or browser history.
    password: str
    poll_ticket_limit: int
    request_timeout_seconds: int
    webhook_secret: str
    issue_types: list[ServiceNowIssueTypeResponse] = Field(default_factory=list)


class ServiceNowFieldOptionResponse(BaseModel):
    """ServiceNow field option for PO-friendly field mapping dropdowns."""

    field_name: str
    field_label: str


class LiveScenarioCreateResponse(BaseModel):
    """Response payload for one-click live test scenario incident creation."""

    scenario_name: str
    incident_number: str
    incident_sys_id: str
    expected_behavior: str


class CustomTicketCreateRequest(BaseModel):
    """Body for the Dev-Mode-only custom test ticket creator.

    Allows arbitrary title/description so the self-healing Tasks API backlog tickets can be
    submitted through the pipeline without hardcoding them as fixed scenarios.
    """

    title: str = Field(..., min_length=1, max_length=500, description="Short title / subject of the ServiceNow incident.")
    description: str = Field(..., min_length=1, description="Full description including acceptance criteria and constraints.")
    # When True the incident is tagged as a Business Stakeholder request — short on acceptance criteria —
    # so Definition-of-Ready validation fails and the PO-clarification checkpoint fires (HITL path).
    is_vague: bool = Field(False, description="When True, the ticket is intentionally under-specified so the HITL clarification checkpoint fires.")


# ── Jira request / response models ────────────────────────────────────────────


class JiraFieldConfigRequest(BaseModel):
    """One per-field source configuration entry submitted when saving Jira settings."""

    field_key: str
    field_label: str
    value_source: str = Field("fixed", pattern="^(fixed|snow_field|ai_generated)$")
    fixed_value: str = ""
    snow_field_name: str = ""
    is_required: bool = False


class JiraFieldConfigResponse(BaseModel):
    """One per-field source configuration entry returned in Jira settings responses."""

    field_key: str
    field_label: str
    value_source: str
    fixed_value: str
    snow_field_name: str
    is_required: bool


class JiraFieldOptionResponse(BaseModel):
    """Metadata for a single Jira field returned by the createmeta discovery endpoint."""

    field_key: str    # the fieldId e.g. "summary", "customfield_10016"
    field_label: str  # the name e.g. "Summary", "Story Points"
    is_required: bool
    field_type: str   # from schema.type e.g. "string", "number", "option"


class JiraConfigRequest(BaseModel):
    """Inbound payload for saving Jira project integration settings."""

    model_config = ConfigDict(str_strip_whitespace=True)

    base_url: str = Field(
        ..., min_length=8, description="Jira base URL, e.g. https://mycompany.atlassian.net"
    )
    username: str = Field(..., min_length=1, description="Jira account email or username.")
    api_token: str = Field(..., min_length=1, description="Jira API token (not a password).")
    project_key: str = Field("SDLC", description="Jira project key for new issues.")
    default_issue_type: str = Field("Story", description="Issue type applied when creating new issues.")
    default_priority: str = Field("Medium", description="Default priority assigned to new Jira issues.")
    api_version: str = Field(
        "2",
        pattern=r"^[23]$",
        description="Jira REST API version: '2' for Jira Server/Cloud v2, '3' for Jira Cloud v3.",
    )
    auto_labels: list[str] = Field(
        default_factory=lambda: ["dbai-poc"],
        description="Labels automatically applied to every issue the workflow creates.",
    )
    field_configs: list[JiraFieldConfigRequest] = Field(
        default_factory=list,
        description="Per-field value-source configuration for Jira issue creation.",
    )


class JiraConfigResponse(BaseModel):
    """Jira configuration returned by the API — the API token is always masked."""

    base_url: str
    username: str
    # API token masked in every response so credentials never appear in logs or browser history.
    api_token: str
    project_key: str
    default_issue_type: str
    default_priority: str
    api_version: str
    auto_labels: list[str]
    field_configs: list[JiraFieldConfigResponse] = Field(default_factory=list)


# ── GitHub write-connector request / response models ─────────────────────────


class GitHubConfigRequest(BaseModel):
    """Inbound payload for saving GitHub App write-connector settings."""

    model_config = ConfigDict(str_strip_whitespace=True)

    repo: str = Field("", description="Target repository as 'owner/name'.")
    app_id: str = Field("", description="GitHub App ID.")
    # Send the masked sentinel to keep the stored private key unchanged.
    private_key: str = Field("", description="GitHub App private key (PEM). Masked in responses.")
    installation_id: str = Field("", description="GitHub App installation ID for the target account/org.")
    default_labels: list[str] = Field(
        default_factory=list,
        description="Labels applied to issues a Create→GitHub step opens (step config can override).",
    )


class GitHubConfigResponse(BaseModel):
    """GitHub configuration returned by the API — the private key is always masked."""

    repo: str
    app_id: str
    # Private key masked in every response so the PEM never appears in logs or browser history.
    private_key: str
    installation_id: str
    default_labels: list[str] = Field(default_factory=list)
    is_configured: bool = False


# ── Langfuse observability request / response models ─────────────────────────


class ServiceNowProvisionPushRequest(BaseModel):
    """Inbound payload for self-provisioning the ServiceNow push Business Rule.

    The webhook_url is supplied by the browser (window.location.origin + the receiver path) so the
    backend embeds the operator's own public URL in the ServiceNow Business Rule it creates.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    webhook_url: str = Field(
        ..., min_length=8, description="Public URL of the /api/webhooks/servicenow receiver to push incidents to."
    )


class LangfuseConfigRequest(BaseModel):
    """Inbound payload for saving Langfuse LLM observability credentials."""

    model_config = ConfigDict(str_strip_whitespace=True)

    is_enabled: bool = Field(True, description="Enable Langfuse tracing for all LLM calls.")
    public_key: str = Field("", description="Langfuse project public key (starts with pk-).")
    secret_key: str = Field("", description="Langfuse project secret key (starts with sk-).")
    host: str = Field(
        "https://cloud.langfuse.com",
        description="Langfuse server URL. Use the default for cloud or your self-hosted URL.",
    )


class LangfuseConfigResponse(BaseModel):
    """Langfuse observability config returned by the API — secret key is always masked."""

    is_enabled: bool
    public_key: str
    secret_key: str   # masked in responses
    host: str
    dashboard_url: str  # convenience link to the Langfuse project dashboard


# ── Runner request / response models ──────────────────────────────────────────


class RunnerConfigRequest(BaseModel):
    """Inbound payload for saving workflow runner timing and checkpoint settings."""

    model_config = ConfigDict(str_strip_whitespace=True)

    poll_interval_seconds: float = Field(
        15.0,
        ge=5.0,
        description="Seconds between each poll cycle — minimum 5.0 to avoid rate-limiting source systems.",
    )
    human_wait_timeout_seconds: float = Field(
        0.0,
        ge=0.0,
        le=86400.0,
        description="Seconds the runner waits for human review before auto-resuming; 0 means wait forever.",
    )
    max_auto_resume_attempts: int = Field(
        0,
        ge=0,
        le=10,
        description="Times the runner retries automatically when auto-resume is enabled before handing control back to a person.",
    )
    checkpoint_directory: str = Field(
        ".hitl_checkpoints",
        min_length=1,
        description="Directory where HITL checkpoint files are written for crash recovery.",
    )
    environment_label: str = Field(
        "development",
        description="Label identifying the runtime environment (development, staging, production).",
    )


class RunnerConfigResponse(BaseModel):
    """Runner timing and checkpoint configuration returned by the API."""

    poll_interval_seconds: float
    human_wait_timeout_seconds: float
    max_auto_resume_attempts: int
    checkpoint_directory: str
    environment_label: str


# ── Runtime experience request / response models ───────────────────────────────


class ConversationPolicyRequest(BaseModel):
    """Inbound payload describing how the workflow asks, escalates, and closes PO clarifications."""

    model_config = ConfigDict(str_strip_whitespace=True)

    primary_channel_platform: NotificationPlatform = Field(
        "discord",
        description="Primary communication platform for clarification prompts.",
    )
    response_sla_minutes: int = Field(
        60,
        ge=1,
        le=10080,
        description="Minutes to wait for a Product Owner response before escalation.",
    )
    escalation_sla_minutes: int = Field(
        240,
        ge=1,
        le=10080,
        description="Minutes to wait after escalation before terminal auto-reject.",
    )
    is_auto_reject_enabled: bool = Field(
        True,
        description="Whether the workflow can auto-reject unresolved tickets after escalation.",
    )
    is_reopen_allowed: bool = Field(
        True,
        description="Whether rejected tickets can be reopened when the requester later responds.",
    )
    multi_response_policy: Literal["first_response_wins", "latest_response_wins", "primary_channel_only"] = Field(
        "first_response_wins",
        description="How to resolve conflicting multi-channel HITL responses.",
    )
    plain_language_guidance: str = Field(
        "Ask one clear question at a time in plain language and wait for the Product Owner response.",
        min_length=10,
        max_length=500,
        description="Operator-friendly guidance shown to AI agents when composing clarification prompts.",
    )
    sim_hitl_enabled: bool = Field(
        False,
        description=(
            "When True, runners automatically respond to HITL checkpoints each poll cycle "
            "so the full idea-to-production flow can be validated without a human in the loop."
        ),
    )
    sim_hitl_webhook_url: str = Field(
        "",
        description=(
            "Discord incoming webhook URL for the escalation channel (e.g. #poc-escalation-chat). "
            "SimHITL Bot posts a notification here for every checkpoint it auto-approves."
        ),
    )
    sim_hitl_testbot_responds: bool = Field(
        True,
        description=(
            "Per-persona SimHITL toggle: when True, DBAI-TestBot (Product Owner) auto-answers primary "
            "checkpoints. Turn this OFF to test the escalation path — TestBot stays silent so the "
            "response SLA fires and the checkpoint escalates."
        ),
    )
    sim_hitl_bossbot_responds: bool = Field(
        False,
        description=(
            "Per-persona SimHITL toggle: when True, DBAI-BossBot (senior reviewer) auto-answers "
            "escalated checkpoints on the escalation channel."
        ),
    )
    escalation_channel_webhook_url: str = Field(
        "https://discord.com/api/webhooks/1510780635143213097/_Z3G4cY_PDHiFDdUy2O6cY1RZlfWxojgOxfmoOE-nQxxo1lJVz8x9gXJFgZPOT0V1Db3",
        description=(
            "Discord incoming webhook URL for poc-escalation-chat. "
            "Used by HITLCoordinator to post escalation alerts when response SLA is breached."
        ),
    )


class ConversationPolicyResponse(BaseModel):
    """Conversation policy returned by the API for PO-facing runtime controls."""

    primary_channel_platform: str
    response_sla_minutes: int
    escalation_sla_minutes: int
    is_auto_reject_enabled: bool
    is_reopen_allowed: bool
    multi_response_policy: str
    plain_language_guidance: str
    sim_hitl_enabled: bool
    sim_hitl_webhook_url: str
    sim_hitl_testbot_responds: bool
    sim_hitl_bossbot_responds: bool
    escalation_channel_webhook_url: str


class AIRuntimeRequest(BaseModel):
    """Inbound payload describing AI provider/runtime wiring for workflow execution."""

    model_config = ConfigDict(str_strip_whitespace=True)

    integration_mode: Literal["mcp", "rest"] = Field(
        "mcp",
        description="Integration mode used by the runner when calling external systems.",
    )
    ai_provider: str = Field(
        "anthropic",
        min_length=1,
        description="Friendly provider label shown to operators (e.g. anthropic, openai).",
    )
    model_name: str = Field(
        "claude-sonnet-4.5",
        min_length=1,
        description="Model identifier used for validation and refinement tasks.",
    )
    credential_reference: str = Field(
        "",
        description="Vault/environment reference used to resolve runtime credentials.",
    )
    system_prompt: str = Field(
        "Validate readiness, ask clarifying questions, and keep explanations business-friendly.",
        min_length=10,
        max_length=2000,
        description="System prompt template for runtime orchestration agents.",
    )
    temperature: float = Field(
        0.2,
        ge=0.0,
        le=1.0,
        description="Sampling temperature for AI prompts where non-determinism is acceptable.",
    )


class AIRuntimeResponse(BaseModel):
    """AI runtime settings returned by the API."""

    integration_mode: str
    ai_provider: str
    model_name: str
    credential_reference: str
    system_prompt: str
    temperature: float


class RuntimeExperienceRequest(BaseModel):
    """Inbound payload for saving PO-facing runtime settings."""

    model_config = ConfigDict(str_strip_whitespace=True)

    is_enabled: bool = Field(True, description="Whether runtime policy controls are enabled for this environment.")
    conversation_policy: ConversationPolicyRequest = Field(
        default_factory=ConversationPolicyRequest,
        description="Conversation policy for clarification loops and escalation.",
    )
    ai_runtime: AIRuntimeRequest = Field(
        default_factory=AIRuntimeRequest,
        description="AI provider/runtime settings used during workflow execution.",
    )
    dev_mode_enabled: bool = Field(
        False,
        description="Master Dev Mode flag; when on, gated/builder features are revealed.",
    )


class RuntimeExperienceResponse(BaseModel):
    """PO-facing runtime settings returned by the API."""

    is_enabled: bool
    conversation_policy: ConversationPolicyResponse
    ai_runtime: AIRuntimeResponse
    dev_mode_enabled: bool


# ── Validation keyword request / response models ───────────────────────────────


class ValidationConfigRequest(BaseModel):
    """Inbound payload for saving DOR keyword lists, thresholds, and LLM prompts."""

    model_config = ConfigDict(str_strip_whitespace=False)

    business_value_keywords: list[str] = Field(
        default_factory=lambda: ["business value", "roi", "impact", "revenue", "cost", "savings"],
        description="Keywords that signal business value is described in the ticket.",
    )
    user_persona_keywords: list[str] = Field(
        default_factory=lambda: ["as a ", "as an ", "persona", "stakeholder"],
        description="Keywords that signal a user persona is defined.",
    )
    acceptance_criteria_keywords: list[str] = Field(
        default_factory=lambda: ["acceptance criteria", "shall", "must", "given", "when", "then"],
        description="Keywords that signal acceptance criteria are present.",
    )
    min_words_for_llm: int = Field(
        20, ge=5, le=500, description="Minimum word count before the LLM validation step is invoked."
    )
    max_gap_questions: int = Field(
        4, ge=1, le=10, description="Maximum number of gap-fill questions generated per ticket."
    )
    dor_llm_prompt: str = Field(
        default="",
        description=(
            "System prompt given to the AI when judging whether a ticket meets the Definition of Ready. "
            "Use {schema} as a placeholder — it is replaced at runtime with the required JSON response format."
        ),
    )
    gap_question_prompt: str = Field(
        default="",
        description=(
            "Prompt used to generate targeted clarification questions for the Product Owner. "
            "Placeholders: {title}, {description}, {criteria_list}, {count}."
        ),
    )


class ValidationConfigResponse(BaseModel):
    """DOR keyword lists, thresholds, and LLM prompts returned by the API."""

    business_value_keywords: list[str]
    user_persona_keywords: list[str]
    acceptance_criteria_keywords: list[str]
    min_words_for_llm: int
    max_gap_questions: int
    dor_llm_prompt: str
    gap_question_prompt: str


# ── Workflow blueprint request / response models ───────────────────────────────


# The generic action kinds and connectors a composable action step may bind to. Kept as Literals
# so the API rejects unknown values at the edge; the canonical sets live in connector_action_adapters.
ActionKindId = Literal["create", "writeback", "close"]
ActionConnectorId = Literal["jira", "github", "servicenow"]


class ActionStepModel(BaseModel):
    """One composable action instance (Create/Writeback/Close bound to a connector) for the builder."""

    instance_id: str = Field(..., min_length=1, description="Stable per-instance id; unique within a blueprint.")
    action_kind: ActionKindId = Field(..., description="The generic action this step performs.")
    connector: ActionConnectorId = Field(..., description="The external system this action binds to.")
    config: dict[str, Any] = Field(default_factory=dict, description="Per-action configuration payload.")


class WorkflowBlueprintConfigResponse(BaseModel):
    """Workflow blueprint returned to the UI for the no-freeform Workflow Builder."""

    pipeline_steps: list[WorkflowStepId]
    is_not_ready_path_enabled: bool
    ready_path_steps: list[WorkflowStepId]
    not_ready_path_steps: list[WorkflowStepId]
    action_steps: list[ActionStepModel] = Field(default_factory=list)
    # Soft, non-blocking dependency hints (e.g. a Writeback with no preceding Create for its
    # connector). Advisory only — the save still succeeds.
    warnings: list[str] = Field(default_factory=list)


# ── Close-on-production (servicenow_close step) request / response ─────────────


class ServiceNowCloseConfigResponse(BaseModel):
    """Close-on-production settings returned by the API."""

    jira_done_statuses: list[str]
    snow_close_state: str
    snow_close_code: str
    close_comment: str


# ── Notification channel request / response models ─────────────────────────────


class NotificationChannelRequest(BaseModel):
    """Inbound payload for adding a notification channel to the active configuration."""

    model_config = ConfigDict(str_strip_whitespace=True)

    channel_name: str = Field(
        ..., min_length=1, description="Unique display name for this notification channel."
    )
    platform: NotificationPlatform = Field(
        ..., description="Messaging platform: discord, teams, slack, or webex."
    )
    webhook_url: str = Field(
        ..., min_length=10, description="Incoming webhook URL provided by the messaging platform."
    )
    is_enabled: bool = Field(True, description="Whether this channel should receive notifications.")
    notify_on_stop: bool = Field(True, description="Send a notification when the workflow stops for human review.")
    notify_on_complete: bool = Field(False, description="Send a notification when a workflow run completes.")
    notify_on_error: bool = Field(True, description="Send a notification when an unexpected error occurs.")
    notify_on_trigger_error: bool = Field(False, description="Send an infrastructure alert when a background trigger fails.")


class NotificationChannelResponse(BaseModel):
    """Notification channel configuration returned by the API."""

    channel_name: str
    platform: str
    webhook_url: str
    is_enabled: bool
    notify_on_stop: bool
    notify_on_complete: bool
    notify_on_error: bool
    notify_on_trigger_error: bool = False


# ── Pipeline monitoring response models ───────────────────────────────────────


class CloseLoopLinkItem(BaseModel):
    """One Jira↔ServiceNow link record for the close-loop monitoring panel."""

    jira_issue_key: str
    snow_ticket_identifier: str
    snow_table: str
    is_closed: bool
    created_at: str | None
    closed_at: str | None
    last_jira_status: str | None
    dod_block_reason: str | None


class CloseLoopLinksResponse(BaseModel):
    """All link records returned by GET /api/pipeline/close-loop-links."""

    open_links: list[CloseLoopLinkItem]
    recently_closed: list[CloseLoopLinkItem]


class TriggerHeartbeatItem(BaseModel):
    """Health snapshot for one background trigger."""

    trigger_name: str
    display_name: str
    last_cycle_at: str | None
    last_cycle_ok: bool
    last_error: str | None
    is_enabled: bool
    cycle_count: int
    expected_interval_seconds: int


class TriggerStatusResponse(BaseModel):
    """All trigger health snapshots returned by GET /api/pipeline/trigger-status."""

    triggers: list[TriggerHeartbeatItem]


# ── Multi-workflow blueprint models ──────────────────────────────────────────


class RoutingRuleModel(BaseModel):
    """One field-match condition for routing a ticket to a named workflow blueprint."""

    field: str
    operator: str = "equals"  # equals | not_equals | contains | starts_with
    value: str


class NamedWorkflowBlueprintItem(BaseModel):
    """One named routable blueprint as returned by the list endpoint."""

    blueprint_id: str
    display_name: str
    routing_rules: list[RoutingRuleModel] = []
    is_default: bool = False
    pipeline_steps: list[str] = []
    is_not_ready_path_enabled: bool = True
    ready_path_steps: list[str] = []
    not_ready_path_steps: list[str] = []


class WorkflowBlueprintsResponse(BaseModel):
    """All named workflow blueprints returned by GET /api/workflow-blueprints."""

    blueprints: list[NamedWorkflowBlueprintItem]


class UpsertNamedWorkflowBlueprintRequest(BaseModel):
    """Body for POST/PUT /api/workflow-blueprints."""

    display_name: str
    routing_rules: list[RoutingRuleModel] = []
    is_default: bool = False
    pipeline_steps: list[str] = []
    is_not_ready_path_enabled: bool = True
    ready_path_steps: list[str] = []
    not_ready_path_steps: list[str] = []


# ── Full config response model ────────────────────────────────────────────────


class FullConfigResponse(BaseModel):
    """Complete workflow configuration bundling all sub-sections returned by GET /api/config."""

    config_id: str
    config_name: str
    is_active: bool
    servicenow: ServiceNowConfigResponse | None
    jira: JiraConfigResponse | None
    runner: RunnerConfigResponse
    validation: ValidationConfigResponse
    runtime: RuntimeExperienceResponse
    workflow_blueprint: WorkflowBlueprintConfigResponse
    notification_channels: list[NotificationChannelResponse]
    servicenow_close: ServiceNowCloseConfigResponse


# ── Connection test response model ────────────────────────────────────────────


class ConnectionTestResponse(BaseModel):
    """Result of a connectivity test to an external service."""

    is_reachable: bool = Field(..., description="True if the server responded to an HTTP request.")
    status_message: str = Field(..., description="Human-readable description of the test outcome.")
    http_status_code: int | None = Field(
        None, description="HTTP status code returned by the server, or null if no connection was made."
    )


# ── AI connection test request / response models ──────────────────────────────


class AIConnectionTestRequest(BaseModel):
    """Inbound payload for testing AI provider connectivity and model-identity verification.

    Accepts current form state so callers can test unsaved settings without
    committing them to the database first.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    ai_provider: str = Field(
        ...,
        min_length=1,
        description="Provider name: anthropic, openai, or gemini.",
    )
    model_name: str = Field(
        ...,
        min_length=1,
        description="Model identifier as configured (e.g. claude-sonnet-4.5).",
    )
    credential_reference: str = Field(
        "",
        description="Vault/environment reference, e.g. FORGE_VAULT:ANTHROPIC_API_KEY.",
    )


class AIConnectionTestResponse(BaseModel):
    """Result of an AI provider connection test that checks both reachability and model identity.

    is_model_match is only meaningful when is_reachable is True.
    A successful test requires both is_reachable and is_model_match to be True.
    """

    is_reachable: bool = Field(
        ..., description="True if the provider API responded to the test prompt."
    )
    is_model_match: bool = Field(
        ...,
        description="True if the provider confirmed it used the configured model, not a different tier.",
    )
    configured_model: str = Field(
        ..., description="The model name as submitted in the request."
    )
    actual_model_used: str | None = Field(
        None,
        description="The model name the provider returned in its response, or None on failure.",
    )
    status_message: str = Field(
        ..., description="Human-readable summary of the test outcome."
    )
    http_status_code: int | None = Field(
        None,
        description="HTTP status code returned by the provider, or None if the request never completed.",
    )


# ── AI model discovery request / response models ──────────────────────────────


class AIModelsRequest(BaseModel):
    """Inbound payload for listing the models a provider exposes for the supplied key.

    Accepts current form state so the dropdown can refresh against unsaved settings.
    The credential_reference may be the __KEY_STORED__ sentinel, in which case the
    endpoint resolves the previously saved key from the database before calling out.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    ai_provider: str = Field(
        ...,
        min_length=1,
        description="Provider name: anthropic, openai, or gemini.",
    )
    credential_reference: str = Field(
        "",
        description="Vault/environment reference, raw key, or __KEY_STORED__ sentinel.",
    )


class JiraFieldDiscoveryRequest(BaseModel):
    """Credentials and target for live Jira field discovery.

    Credentials are optional — when omitted (or api_token is the masked sentinel)
    the backend falls back to the saved Jira configuration so field loading works
    before the workflow definition has been saved for the first time.
    """

    project: str = Field(..., min_length=1, description="Jira project key e.g. 'SBRO'.")
    issuetype: str = Field(..., min_length=1, description="Issue type name e.g. 'Story'.")
    base_url: str = Field("", description="Override Jira base URL (optional).")
    username: str = Field("", description="Override Jira username (optional).")
    api_token: str = Field("", description="Override API token; ignored when value is the masked sentinel '***'.")


class AIModelsResponse(BaseModel):
    """List of model identifiers a provider exposes, plus any error encountered.

    models is empty whenever error_message is set, so the UI can choose between
    rendering options and surfacing a clear reason the dropdown could not populate.
    """

    models: list[str] = Field(
        default_factory=list,
        description="Model identifiers the provider exposes for the supplied credential.",
    )
    error_message: str | None = Field(
        None,
        description="Human-readable reason the model list could not be fetched, or None on success.",
    )


class RuntimeStatusResponse(BaseModel):
    """Live runtime status used by the PO-friendly Runtime page."""

    is_runtime_configured: bool = Field(..., description="True when runtime controls are present and enabled.")
    integration_mode: str = Field(..., description="Active integration mode for external system calls.")
    primary_channel_platform: str = Field(..., description="Primary communication platform for PO clarifications.")
    has_notification_route_for_primary_channel: bool = Field(
        ..., description="True when at least one enabled notification route matches the primary channel."
    )
    status_message: str = Field(..., description="Plain-language summary of runtime readiness.")


# ── Field mapping request / response models ────────────────────────────────────


class JiraFieldMappingEntryModel(BaseModel):
    """One mapping from a workflow value source to a specific Jira field."""

    jira_field_key: str = Field(..., min_length=1, description="Jira field key, e.g. 'summary' or 'customfield_10137'.")
    source: str = Field(..., min_length=1, description="Workflow value source, e.g. 'ticket_title'.")
    label: str = Field("", description="Human-readable label for the admin console UI.")
    enabled: bool = Field(True, description="Whether this mapping is active.")


class SnowReadFieldEntryModel(BaseModel):
    """One mapping from a ServiceNow field to a normalized workflow field."""

    snow_field_name: str = Field(..., min_length=1, description="ServiceNow field name, e.g. 'short_description'.")
    maps_to: str = Field(..., min_length=1, description="Normalized workflow field, e.g. 'ticket_title'.")
    label: str = Field("", description="Human-readable label for the admin console UI.")
    enabled: bool = Field(True, description="Whether this mapping is active.")


class SnowWriteBackFieldEntryModel(BaseModel):
    """One mapping from a workflow value back to a ServiceNow field on DOR writeback."""

    snow_field_name: str = Field(..., min_length=1, description="ServiceNow field name, e.g. 'u_jira_key'.")
    value_source: str = Field(..., min_length=1, description="Workflow value source, e.g. 'jira_issue_id'.")
    label: str = Field("", description="Human-readable label for the admin console UI.")
    enabled: bool = Field(True, description="Whether this mapping is active.")


class FieldMappingConfigRequest(BaseModel):
    """Inbound payload for saving field mapping configuration."""

    model_config = ConfigDict(str_strip_whitespace=True)

    jira_fields: list[JiraFieldMappingEntryModel] = Field(
        default_factory=list,
        description="Ordered list of Jira field mappings.",
    )
    snow_read_fields: list[SnowReadFieldEntryModel] = Field(
        default_factory=list,
        description="ServiceNow fields to read during ticket intake.",
    )
    snow_write_fields: list[SnowWriteBackFieldEntryModel] = Field(
        default_factory=list,
        description="ServiceNow fields to update on DOR writeback.",
    )


class FieldMappingConfigResponse(BaseModel):
    """Field mapping configuration returned by the API."""

    jira_fields: list[JiraFieldMappingEntryModel]
    snow_read_fields: list[SnowReadFieldEntryModel]
    snow_write_fields: list[SnowWriteBackFieldEntryModel]


# ── Build workflow request / response models ───────────────────────────────────


class RepoTargetRequest(BaseModel):
    """A member-supplied repository target for a run (point the pipeline at any repo).

    The access_token is the member's own secret: used for the entitlement precheck and clone, it is
    NEVER stored or echoed — only a salted owner_key derived from it is persisted.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    repository: str = Field(..., min_length=1, description="owner/repo or a full GitHub URL.")
    access_token: str = Field(..., min_length=1, description="Repo access token (secret; never stored/echoed).")
    branch: str = Field("", description="Branch/ref to test; empty = the repository's default branch.")
    test_command: str = Field("", description="Override test command; empty = auto-detect (Python/Node).")
    timeout_seconds: int | None = Field(None, description="Hard run time bound; default applied when omitted.")


class StartBuildRunRequest(BaseModel):
    """Inbound payload for registering a new build workflow run.

    The runner picks up newly created runs (workflow_status=ASSIGNED, no assigned_developer)
    and calls the BuildWorkflowOrchestrator to drive them to the first HITL pause.

    A run may be tied to an intake/Jira ticket (the existing SDLC path) OR carry a ``repo_target``
    to point the pipeline at an arbitrary member repository. Exactly one of those must be provided.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    intake_ticket_id: str = Field("", description="The originating ServiceNow ticket ID (SDLC path).")
    jira_issue_id: str = Field("", description="Jira issue key, e.g. PROJ-1 (SDLC path).")
    jira_issue_url: str | None = Field(None, description="Full URL to the Jira issue.")
    repo_target: RepoTargetRequest | None = Field(
        None, description="Point the run at any repository instead of an intake/Jira ticket."
    )

    @model_validator(mode="after")
    def _require_ticket_or_repo_target(self) -> "StartBuildRunRequest":
        """Preserve the existing contract (intake + jira required) unless a repo_target is given."""
        if self.repo_target is None:
            if not self.intake_ticket_id or not self.jira_issue_id:
                raise ValueError("intake_ticket_id and jira_issue_id are required when no repo_target is provided.")
        return self


class TestResultCallbackRequest(BaseModel):
    """Result posted back by the test-runner job for a run (authenticated by the callback token)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    outcome: str = Field(..., description="passed | failed | no_tests | aborted.")
    summary: str = Field("", description="One-line human-readable result.")
    detail: str = Field("", description="Captured output excerpt (token-redacted by the runner).")
    started_at: str = Field("", description="ISO-8601 start time.")
    finished_at: str = Field("", description="ISO-8601 finish time.")


class ResumeBuildRunRequest(BaseModel):
    """Inbound payload for submitting a HITL response to a paused build workflow run.

    The API writes a resume_pending flag to the store; the runner detects it and
    calls BuildWorkflowOrchestrator.resume_workflow() on the next poll cycle.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    responder_input: str = Field(
        ...,
        min_length=1,
        description=(
            "The human decision or artifact — a PR URL for dev_submitted_pr, "
            "or 'approve'/'reject_code'/'reject_requirements' for pr_review_decision."
        ),
    )
    resume_context: str = Field(
        ...,
        min_length=1,
        description="Semantic tag for the response type: 'dev_submitted_pr' or 'pr_review_decision'.",
    )


class BuildRunResponse(BaseModel):
    """Outbound representation of a build workflow run state snapshot."""

    build_run_id: str
    intake_ticket_id: str
    jira_issue_id: str
    jira_issue_url: str | None
    workflow_status: str
    assigned_developer: str | None
    pr_url: str | None
    pr_review_decision: str | None
    merge_timestamp: str | None
    error_message: str | None
    error_phase: str | None
    created_timestamp: str
    updated_timestamp: str
    # Set when a HITL resume has been submitted via the API and is awaiting runner pickup.
    resume_pending_context: str | None = None
    # Per-run repository targeting (point-to-any-repo). Present only for member-targeted runs;
    # never includes the access token (only the salted owner_key).
    repo_ref: str | None = None
    owner_key: str | None = None
    test_outcome: str | None = None
    test_summary: str | None = None
    # Live status for a member-test run: queued | running | passed | failed | no_tests | aborted.
    # None for non-repo (SDLC) runs.
    test_status: str | None = None


class BuildWorkflowConfigRequest(BaseModel):
    """Inbound payload for saving the build workflow operational configuration."""

    model_config = ConfigDict(str_strip_whitespace=True)

    assignment_mode: str = Field(
        "round_robin",
        description="Developer assignment strategy: 'round_robin', 'fixed', 'manual', or 'jql'.",
    )
    default_developer: str = Field(
        "", description="Developer used when assignment_mode is 'fixed'."
    )
    developer_roster: list[str] = Field(
        default_factory=list,
        description="Ordered developer list used when assignment_mode is 'round_robin'.",
    )
    github_repo_url: str = Field(
        "", description="GitHub repository in owner/repo format (e.g. smithbros/ai-transformation-vision)."
    )
    github_api_token: str = Field(
        "", description="GitHub personal access token for PR polling. Stored masked (submit new value to change)."
    )
    github_branch_pattern: str = Field(
        "{jira_id}",
        description="Pattern used to match PR branches to Jira issues. {jira_id} is replaced with the issue key.",
    )
    ai_planning_enabled: bool = Field(
        True, description="Whether the AI planning agent generates an implementation brief."
    )
    ai_planning_model_override: str = Field(
        "", description="Optional model override for the planning agent (leave blank for default)."
    )
    plan_notification_channel: str = Field(
        "", description="Notification channel name to alert when a plan is generated."
    )
    pr_review_notification_channel: str = Field(
        "", description="Notification channel name to alert when a PR is ready for review."
    )
    jql_roster_query: str = Field(
        "",
        description=(
            "JQL query used to build a dynamic developer roster when assignment_mode is 'jql'. "
            "Example: 'project = PROJ AND sprint in openSprints() AND assignee is not EMPTY'. "
            "Unique assignee email addresses are extracted and used for round-robin assignment."
        ),
    )
    jql_roster_cache_minutes: int = Field(
        30,
        ge=1,
        le=1440,
        description="How long (minutes) the JQL-derived roster is cached before Jira is queried again.",
    )


class BuildWorkflowConfigResponse(BaseModel):
    """Build workflow operational configuration returned by the API."""

    assignment_mode: str
    default_developer: str
    developer_roster: list[str]
    github_repo_url: str
    github_api_token: str
    github_branch_pattern: str
    ai_planning_enabled: bool
    ai_planning_model_override: str
    plan_notification_channel: str
    pr_review_notification_channel: str
    jql_roster_query: str
    jql_roster_cache_minutes: int


# ── Pipeline unified work-item response models ────────────────────────────────


class PipelineEventResponse(BaseModel):
    """A single timestamped event in a work item's lifecycle timeline."""

    event_id: str
    timestamp: str
    stage: str          # "intake" | "hitl" | "jira" | "build" | "production"
    event_type: str
    message: str
    status: str         # "success" | "pending" | "warning" | "error" | "info"
    link_url: str | None = None
    link_label: str | None = None


class PipelineWorkItemResponse(BaseModel):
    """A single SNow-ticket-scoped work item aggregating all pipeline phases.

    The ticket_id (SNow INC number) is the primary identifier that ties together
    the intake execution log, the build run, and the production run.
    langfuse_trace_url is set when Langfuse is configured and a run ID exists —
    it links directly to that run's trace in the Langfuse dashboard.
    """

    ticket_id: str
    ticket_title: str
    jira_issue_id: str | None = None
    jira_issue_url: str | None = None
    overall_status: str   # "intake" | "pending_hitl" | "building" | "deploying" | "in_production" | "complete" | "error"
    has_pending_hitl: bool
    has_defect: bool
    pr_url: str | None = None
    created_at: str
    updated_at: str
    build_run_id: str | None = None
    production_run_id: str | None = None
    langfuse_trace_url: str | None = None
    events: list[PipelineEventResponse]


# ── Production workflow request / response models ──────────────────────────────


class StartProductionRunRequest(BaseModel):
    """Inbound payload for registering a new production verification workflow run.

    Typically triggered when a build run reaches DEPLOYING status.  The runner
    picks it up and drives it through ProductionWorkflowOrchestrator.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    build_run_id: str = Field(
        ..., min_length=1, description="The originating build workflow run ID."
    )
    jira_issue_id: str = Field(
        ..., min_length=1, description="Jira issue key linked to the deployment."
    )
    jira_issue_url: str | None = Field(
        None, description="Full URL to the Jira issue."
    )
    deployed_version: str | None = Field(
        None, description="Deployed artefact version string for the audit log."
    )
    deployed_environment: str = Field(
        "production", min_length=1, description="Target deployment environment label."
    )


class ResumeProductionRunRequest(BaseModel):
    """Inbound payload for submitting a HITL response to a paused production workflow run.

    The API writes a resume_pending flag to the store; the runner detects it and
    calls ProductionWorkflowOrchestrator.resume_workflow() on the next poll cycle.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    responder_input: str = Field(
        ...,
        min_length=1,
        description="The human decision: 'verified' or 'issue_found'.",
    )
    resume_context: str = Field(
        ...,
        min_length=1,
        description="Semantic tag for the response type: 'production_verified'.",
    )


class ProductionRunResponse(BaseModel):
    """Outbound representation of a production workflow run state snapshot."""

    production_run_id: str
    build_run_id: str
    jira_issue_id: str
    jira_issue_url: str | None
    deployed_version: str | None
    deployed_environment: str
    workflow_status: str
    verification_decision: str | None
    verification_timestamp: str | None
    defects_detected: list[Any]
    enhancement_signals: list[Any]
    spawned_intake_run_ids: list[str]
    error_message: str | None
    error_phase: str | None
    created_timestamp: str
    updated_timestamp: str
    # Set when a HITL resume has been submitted via the API and is awaiting runner pickup.
    resume_pending_context: str | None = None


class ProductionWorkflowConfigRequest(BaseModel):
    """Inbound payload for saving the production workflow operational configuration."""

    model_config = ConfigDict(str_strip_whitespace=True)

    default_verifier: str = Field(
        "", description="Default verifier name or email shown at the verification HITL checkpoint."
    )
    verify_notification_channel: str = Field(
        "", description="Notification channel name to alert when production verification is needed."
    )
    monitoring_enabled: bool = Field(
        True, description="Whether the automated monitoring scan runs after verification."
    )
    monitoring_poll_interval_seconds: float = Field(
        60.0,
        ge=10.0,
        description="How often the runner scans for monitoring signals in seconds.",
    )
    analytics_enabled: bool = Field(
        True, description="Whether enhancement signals are derived from monitoring defects."
    )
    defect_intake_auto_spawn: bool = Field(
        True,
        description="Whether defects automatically spawn new intake runs for remediation.",
    )
    monitoring_provider_type: str = Field(
        "simulated",
        description="Monitoring backend: 'simulated' for dev/CI or 'azure_app_insights' for production.",
    )
    azure_app_insights_app_id: str = Field(
        "", description="Azure App Insights application ID (non-secret; stored in DB, not Forge Vault)."
    )
    azure_app_insights_query_window_minutes: int = Field(
        30,
        ge=1,
        le=1440,
        description="Look-back window in minutes for App Insights KQL queries.",
    )


class ProductionWorkflowConfigResponse(BaseModel):
    """Production workflow operational configuration returned by the API."""

    default_verifier: str
    verify_notification_channel: str
    monitoring_enabled: bool
    monitoring_poll_interval_seconds: float
    analytics_enabled: bool
    defect_intake_auto_spawn: bool
    monitoring_provider_type: str
    azure_app_insights_app_id: str
    azure_app_insights_query_window_minutes: int


# ── First-run setup wizard request / response models ──────────────────────────


class SetupStatusResponse(BaseModel):
    """Setup wizard status — tells the frontend whether first-run configuration is still needed."""

    setup_required: bool = Field(
        ..., description="True when an LLM API key has not yet been stored."
    )
    reason: str = Field(
        ..., description="Human-readable explanation of why setup is (or is not) required."
    )
    supported_providers: list[str] = Field(
        default_factory=lambda: ["anthropic", "openai", "gemini"],
        description="Provider names the setup wizard accepts.",
    )
    default_provider: str = Field(
        "anthropic", description="Pre-selected provider shown in the wizard."
    )
    default_model: str = Field(
        "claude-haiku-4-5-20251001",
        description="Pre-selected model name shown in the wizard.",
    )


class SetupConfigureLLMRequest(BaseModel):
    """Inbound payload for the first-run LLM configuration step."""

    model_config = ConfigDict(str_strip_whitespace=True)

    provider: str = Field(
        ..., min_length=1, description="Provider name: anthropic, openai, or gemini."
    )
    model_name: str = Field(
        ..., min_length=1, description="Model identifier (e.g. claude-haiku-4-5-20251001)."
    )
    api_key: str = Field(
        ..., min_length=1, description="Raw API key — stored obfuscated, never logged."
    )


# ── Workflow library response models ──────────────────────────────────────────


class WorkflowNodeResponse(BaseModel):
    """One node in a workflow's renderable graph, returned to the read-only viewer."""

    node_id: str
    label: str
    kind: str = Field(..., description="agent | gate | terminal")
    lane: str = Field("spine", description="spine | ready | not_ready — used for layout.")
    agent_id: str | None = Field(None, description="The registry agent this node runs, when kind is agent.")


class WorkflowEdgeResponse(BaseModel):
    """A directed, optionally labeled edge between two workflow nodes."""

    source: str
    target: str
    label: str = ""


class WorkflowGraphResponse(BaseModel):
    """The read-only node/edge graph the viewer renders for a workflow."""

    nodes: list[WorkflowNodeResponse] = Field(default_factory=list)
    edges: list[WorkflowEdgeResponse] = Field(default_factory=list)


class WorkflowResponse(BaseModel):
    """A registered workflow — routing metadata plus its renderable graph (read-only this phase)."""

    playbook_id: str
    name: str
    description: str
    trigger: str = Field(..., description="The plain-English 'run me when…' the supervisor routes on.")
    source: str = Field(..., description="builtin | generated")
    graph_ref: str = Field("", description="Reference to the executable form (rails id or generated file).")
    graph_spec: WorkflowGraphResponse = Field(default_factory=WorkflowGraphResponse)
    is_builtin: bool = True
    created_at: str


# ── Agent registry (Agent Builder) request / response models ───────────────────

AgentKindLiteral = Literal["watcher", "worker"]


class AgentIoContractModel(BaseModel):
    """An agent's inputs and outputs as lightweight field-name lists."""

    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)


class AgentRecordRequest(BaseModel):
    """Inbound payload to create or edit an agent record (the Agent Builder write surface)."""

    model_config = ConfigDict(protected_namespaces=())  # allow a plain 'model' field name

    agent_id: str | None = Field(
        None, description="Stable id; generated server-side for new custom agents when omitted."
    )
    name: str = Field(..., min_length=1, description="Human-friendly agent name shown on the card.")
    kind: AgentKindLiteral = Field(..., description="watcher (always-on) or worker (summoned).")
    description: str = Field(
        ..., min_length=1, description="The 'use me when…' text the supervisor routes on."
    )
    system_prompt: str = Field("", description="Prompt for LLM-backed agents; empty for deterministic ones.")
    model: str = Field("", description="Model id; empty means inherit the configured runtime model.")
    connectors: list[str] = Field(default_factory=list, description="Connectors/tools the agent may use.")
    io_contract: AgentIoContractModel = Field(default_factory=AgentIoContractModel)
    rails: dict[str, Any] = Field(default_factory=dict, description="Per-agent configuration / guardrails.")


class AgentRecordResponse(BaseModel):
    """An agent record returned to the Agent Builder (card view + raw view derive from this)."""

    model_config = ConfigDict(protected_namespaces=())

    agent_id: str
    name: str
    kind: str
    description: str
    system_prompt: str = ""
    model: str = ""
    connectors: list[str] = Field(default_factory=list)
    io_contract: AgentIoContractModel = Field(default_factory=AgentIoContractModel)
    rails: dict[str, Any] = Field(default_factory=dict)
    is_builtin: bool = True
    created_at: str


class AgentConfigFieldResponse(BaseModel):
    """One field on the agent config surface — value + provenance + render metadata."""

    key: str
    label: str
    type: str
    value: Any = None
    default: Any = None
    source: str = "default"
    editable: bool = True
    secret: bool = False
    help: str | None = None
    options: list[str] | None = None
    required_placeholders: list[str] | None = None
    workflow_in_effect: dict[str, Any] | None = None


class AgentConfigGroupResponse(BaseModel):
    """A labeled section of fields on the agent config surface."""

    key: str
    label: str
    fields: list[AgentConfigFieldResponse] = Field(default_factory=list)


class AgentConfigSchemaResponse(BaseModel):
    """The full, self-describing config surface for one agent (UI renders generically)."""

    agent_id: str
    groups: list[AgentConfigGroupResponse] = Field(default_factory=list)


class AgentConfigUpdateRequest(BaseModel):
    """Sparse edit to one or more behavior-driving fields (operator or assistant — one path)."""

    values: dict[str, Any] = Field(default_factory=dict, description="Field key → new value; only changed keys.")


class AgentConfigResetRequest(BaseModel):
    """Reset specific fields to default, or the whole agent when field_keys is empty/omitted."""

    field_keys: list[str] = Field(default_factory=list)


class AgentTestRequest(BaseModel):
    """A sample input to run an agent against (offline test)."""

    sample_input: dict[str, Any] = Field(default_factory=dict)


class AgentTestResponse(BaseModel):
    """The result of an offline agent test run."""

    ran: bool = Field(..., description="True when the agent had an offline path and produced output.")
    summary: str = Field("", description="One-line human summary of the run.")
    output: dict[str, Any] | None = Field(None, description="The agent's structured output, when it ran.")
    reason: str | None = Field(None, description="Why the agent could not be run offline, when ran is False.")


class WorkflowStepModel(BaseModel):
    """One step in a workflow draft spec — agent, connector action, or HITL gate."""

    kind: str = Field(..., description="Step type: agent | connector | hitl_gate")
    label: str = Field(..., min_length=1, description="Display label shown in the diagram.")
    agent_id: str | None = Field(None, description="For agent steps: the registered worker agent id.")


class WorkflowDraftRequest(BaseModel):
    """Inbound spec to generate a workflow: pick registered worker agents, in order, plus metadata.

    This is the entire generation surface — no code, no free-form graph. The server validates the
    steps against the registry and assembles the graph deterministically.

    When ``steps`` is non-empty it takes precedence over ``worker_agent_ids`` and enables connector
    steps and HITL gates alongside agent steps.
    """

    name: str = Field(..., min_length=1, description="Display name for the workflow.")
    trigger: str = Field(..., min_length=1, description="The 'run me when…' the supervisor routes on.")
    description: str = Field("", description="What the workflow does.")
    worker_agent_ids: list[str] = Field(
        default_factory=list, description="Ordered list of registered worker agent ids — the steps."
    )
    steps: list[WorkflowStepModel] = Field(
        default_factory=list,
        description=(
            "Ordered mixed-kind steps (agent / connector / hitl_gate). When present, takes precedence "
            "over worker_agent_ids and lets the diagram show connector steps and HITL gates."
        ),
    )


# ── Workflow run (Phase 7: wire + monitor) ─────────────────────────────────────


class WorkflowRunRequest(BaseModel):
    """A sample input to run a workflow against (offline where possible)."""

    sample_input: dict[str, Any] = Field(default_factory=dict)


class WorkflowStepRunResponse(BaseModel):
    """The outcome of one workflow step in a run trace."""

    agent_id: str
    name: str
    status: str = Field(..., description="ran | skipped | error")
    summary: str = ""
    output: dict[str, Any] | None = None


class WorkflowRunResponse(BaseModel):
    """The trace of running a workflow — the console's monitoring view of a run."""

    playbook_id: str
    completed: bool = Field(..., description="True when every step ran (no step skipped or errored).")
    steps: list[WorkflowStepRunResponse] = Field(default_factory=list)


# ── Reusable apps registry ──────────────────────────────────────────────────────


class RegisterAppRequest(BaseModel):
    """Register a reusable app: a repo built once and runnable on demand."""

    name: str = Field(..., min_length=1, description="Unique app name; also the volume folder key.")
    repository: str = Field(..., min_length=1, description="Repo URL or owner/repo.")
    branch: str = Field(default="", description="Empty → default branch.")
    build_command: str = Field(default="", description="Empty → auto-detect (pip install / npm ci).")
    run_command: str = Field(default="", description="Command to run the app on demand.")
    access_token: str = Field(default="", description="Used only to clone a private repo; never stored.")


class RebuildAppRequest(BaseModel):
    """Re-build an existing app (e.g. after the repo changed)."""

    access_token: str = Field(default="", description="Used only to clone; never stored.")


class AppResultCallbackRequest(BaseModel):
    """Build/run outcome POSTed back by the app runner job."""

    phase: Literal["build", "run"]
    outcome: str = Field(..., description="succeeded | failed")
    summary: str = ""
    detail: str = ""


class AppResponse(BaseModel):
    """A registered app's current state for the console."""

    app_id: str
    name: str
    repo_url: str
    repo_ref: str
    branch: str
    build_command: str
    run_command: str
    status: str
    last_built_at: str | None = None
    last_build_summary: str | None = None
    last_build_logs: str | None = None
    last_run_at: str | None = None
    last_run_outcome: str | None = None
    last_run_summary: str | None = None
    last_run_logs: str | None = None
    created_at: str
    updated_at: str
