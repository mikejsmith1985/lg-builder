"""
Data models for the Python admin console control plane.

These models describe the configurable workflow rules, watchers, notification routes,
and stop-event records that sit on top of the POC runtime.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4


DEFAULT_WORKFLOW_NAME = "default"
DEFAULT_WORKFLOW_DESCRIPTION = "Default workflow configuration mirroring the current POC behavior."
DEFAULT_GAP_FALLBACK_QUESTION = (
    "What additional business context, edge cases, permissions, or workflow details are needed "
    "to make this request implementation-ready?"
)
DEFAULT_CHECKPOINT_DIRECTORY = ".hitl_checkpoints"
LEGACY_HUMAN_WAIT_TIMEOUT_SECONDS = 300.0
LEGACY_MAX_AUTO_RESUME_ATTEMPTS = 3
DEFAULT_STORAGE_FILE_NAME = "admin_console.sqlite3"
# The intake-workflow step IDs and the allowed-set now live in workflow_step_catalog
# (the single source of truth). Re-exported here so the many modules that historically
# did `from admin_console_models import WORKFLOW_STEP_INTAKE, ALLOWED_WORKFLOW_STEP_IDS`
# keep working unchanged.
from workflow_step_catalog import (  # noqa: E402
    WORKFLOW_STEP_INTAKE,
    WORKFLOW_STEP_VALIDATION,
    WORKFLOW_STEP_GAP_ANALYSIS,
    WORKFLOW_STEP_HITL_PAUSE,
    WORKFLOW_STEP_JIRA_CREATE,
    WORKFLOW_STEP_SERVICENOW_WRITEBACK,
    WORKFLOW_STEP_SERVICENOW_CLOSE,
    WORKFLOW_STEP_DEFINITION_OF_DONE,
    ALLOWED_WORKFLOW_STEP_IDS,
)

# The composable-action vocabulary (generic action kinds + connector kinds) lives next to the
# adapter contract so the model, the validation layer, and the orchestrator all agree on the
# exact strings a saved blueprint may contain.
from connector_action_adapters import (  # noqa: E402
    ACTION_KIND_CREATE,
    ACTION_KIND_WRITEBACK,
    ACTION_KIND_CLOSE,
    ACTION_CONNECTOR_JIRA,
    ACTION_CONNECTOR_SERVICENOW,
    SUPPORTED_ACTION_KINDS,
    SUPPORTED_ACTION_CONNECTORS,
)


class WorkflowResponseAction(str, Enum):
    """Actions a human can take when a workflow pauses."""

    APPROVE = "approve"
    REJECT = "reject"
    MODIFY = "modify"


@dataclass(frozen=True)
class ValidationConstraintRuleDefinition:
    """A single configurable system-constraint rule for Definition of Ready checks."""

    rule_name: str
    relevance_keywords: tuple[str, ...]
    satisfaction_keywords: tuple[str, ...]
    missing_reason: str


@dataclass(frozen=True)
class GapQuestionTemplateDefinition:
    """A configurable clarification question template for missing requirements."""

    criterion_name: str
    question_text: str
    existing_info_keywords: tuple[str, ...]


@dataclass(frozen=True)
class WorkflowRuleSetDefinition:
    """The rule bundle used by the validator, gap generator, and related workflow steps."""

    validation_min_llm_words: int
    validation_business_value_keywords: tuple[str, ...]
    validation_user_persona_keywords: tuple[str, ...]
    validation_acceptance_keywords: tuple[str, ...]
    validation_acceptance_structure_tokens: tuple[str, ...]
    validation_constraint_rules: tuple[ValidationConstraintRuleDefinition, ...]
    gap_max_questions: int
    gap_fallback_question: str
    gap_question_templates: tuple[GapQuestionTemplateDefinition, ...]
    intake_priority_map: dict[str, str]
    intake_default_priority: str
    intake_default_category: str
    intake_default_requester_name: str
    intake_default_requester_role: str
    runner_poll_interval_seconds: float
    runner_human_wait_timeout_seconds: float
    runner_max_auto_resume_attempts: int
    checkpoint_directory: str
    writeback_ready_comment: str
    writeback_ready_state: str

    @classmethod
    def from_default_poc_behavior(cls) -> WorkflowRuleSetDefinition:
        """Create a rule set that matches the current hardcoded POC behavior."""
        return cls(
            validation_min_llm_words=5,
            validation_business_value_keywords=(
                "business value",
                "roi",
                "impact",
                "revenue",
                "cost",
                "savings",
                "customer trust",
                "efficiency",
                "productivity",
            ),
            validation_user_persona_keywords=(
                "as a ",
                "as an ",
                "persona",
                "stakeholder",
                "support specialist",
                "product owner",
            ),
            validation_acceptance_keywords=(
                "acceptance criteria",
                "shall",
                "must",
                "should",
                "given",
                "when",
                "then",
            ),
            validation_acceptance_structure_tokens=("1)", "2)", "3)", "1.", "- "),
            validation_constraint_rules=(
                ValidationConstraintRuleDefinition(
                    rule_name="API Dependency Constraint",
                    relevance_keywords=("api", "integration", "endpoint", "webhook", "service"),
                    satisfaction_keywords=("depends on", "dependency", "rate limit", "throttle", "sla"),
                    missing_reason="API integration is mentioned without dependency or limit constraints.",
                ),
                ValidationConstraintRuleDefinition(
                    rule_name="Data Volume Constraint",
                    relevance_keywords=("sync", "batch", "import", "export", "records", "volume", "migration"),
                    satisfaction_keywords=(
                        "per minute",
                        "batch size",
                        "throughput",
                        "pagination",
                        "latency",
                        "timeout",
                    ),
                    missing_reason="Data movement is mentioned without volume or performance limits.",
                ),
                ValidationConstraintRuleDefinition(
                    rule_name="Compliance Constraint",
                    relevance_keywords=("customer", "pii", "payment", "sensitive", "security", "audit"),
                    satisfaction_keywords=("encryption", "retention", "mask", "rbac", "compliance", "gdpr", "hipaa"),
                    missing_reason="Sensitive data context is present without compliance or security controls.",
                ),
            ),
            gap_max_questions=4,
            gap_fallback_question=DEFAULT_GAP_FALLBACK_QUESTION,
            gap_question_templates=(
                GapQuestionTemplateDefinition(
                    criterion_name="Business Value",
                    question_text="What specific business impact should this change deliver, and how will success be measured?",
                    existing_info_keywords=("business value", "business impact", "roi", "savings", "revenue"),
                ),
                GapQuestionTemplateDefinition(
                    criterion_name="User Persona",
                    question_text="Which primary user role owns this workflow, and what permission boundaries apply to that role?",
                    existing_info_keywords=("as a ", "as an ", "user persona", "stakeholder", "role"),
                ),
                GapQuestionTemplateDefinition(
                    criterion_name="Acceptance Criteria",
                    question_text="What testable outcomes are required, including edge cases across the workflow path?",
                    existing_info_keywords=("acceptance criteria", "given", "when", "then", "testable"),
                ),
                GapQuestionTemplateDefinition(
                    criterion_name="System Constraints",
                    question_text="What system dependencies, permissions, or integration constraints must be respected?",
                    existing_info_keywords=("dependency", "constraint", "integration", "api", "permission"),
                ),
            ),
            intake_priority_map={
                "1": "Critical",
                "2": "High",
                "3": "Medium",
                "4": "Low",
                "5": "Planning",
            },
            intake_default_priority="Medium",
            intake_default_category="uncategorized",
            intake_default_requester_name="Unknown Requester",
            intake_default_requester_role="Unspecified",
            runner_poll_interval_seconds=15.0,
            runner_human_wait_timeout_seconds=0.0,
            runner_max_auto_resume_attempts=0,
            checkpoint_directory=DEFAULT_CHECKPOINT_DIRECTORY,
            writeback_ready_comment="DOR Met, proceed to dev",
            writeback_ready_state="2",
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the rule set to a JSON-friendly dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> WorkflowRuleSetDefinition:
        """Rehydrate a rule set from a JSON-compatible payload."""
        validation_constraint_rules = tuple(
            ValidationConstraintRuleDefinition(
                rule_name=rule_payload["rule_name"],
                relevance_keywords=tuple(rule_payload["relevance_keywords"]),
                satisfaction_keywords=tuple(rule_payload["satisfaction_keywords"]),
                missing_reason=rule_payload["missing_reason"],
            )
            for rule_payload in payload.get("validation_constraint_rules", [])
        )
        gap_question_templates = tuple(
            GapQuestionTemplateDefinition(
                criterion_name=template_payload["criterion_name"],
                question_text=template_payload["question_text"],
                existing_info_keywords=tuple(template_payload["existing_info_keywords"]),
            )
            for template_payload in payload.get("gap_question_templates", [])
        )
        runner_human_wait_timeout_seconds = float(payload.get("runner_human_wait_timeout_seconds", 0.0))
        runner_max_auto_resume_attempts = int(payload.get("runner_max_auto_resume_attempts", 0))
        if (
            runner_human_wait_timeout_seconds == LEGACY_HUMAN_WAIT_TIMEOUT_SECONDS
            and runner_max_auto_resume_attempts == LEGACY_MAX_AUTO_RESUME_ATTEMPTS
        ):
            runner_human_wait_timeout_seconds = 0.0
            runner_max_auto_resume_attempts = 0
        return cls(
            validation_min_llm_words=int(payload.get("validation_min_llm_words", 20)),
            validation_business_value_keywords=tuple(payload.get("validation_business_value_keywords", ())),
            validation_user_persona_keywords=tuple(payload.get("validation_user_persona_keywords", ())),
            validation_acceptance_keywords=tuple(payload.get("validation_acceptance_keywords", ())),
            validation_acceptance_structure_tokens=tuple(
                payload.get("validation_acceptance_structure_tokens", ())
            ),
            validation_constraint_rules=validation_constraint_rules,
            gap_max_questions=int(payload.get("gap_max_questions", 4)),
            gap_fallback_question=str(payload.get("gap_fallback_question", DEFAULT_GAP_FALLBACK_QUESTION)),
            gap_question_templates=gap_question_templates,
            intake_priority_map=dict(payload.get("intake_priority_map", {})),
            intake_default_priority=str(payload.get("intake_default_priority", "Medium")),
            intake_default_category=str(payload.get("intake_default_category", "uncategorized")),
            intake_default_requester_name=str(payload.get("intake_default_requester_name", "Unknown Requester")),
            intake_default_requester_role=str(payload.get("intake_default_requester_role", "Unspecified")),
            runner_poll_interval_seconds=float(payload.get("runner_poll_interval_seconds", 15.0)),
            runner_human_wait_timeout_seconds=runner_human_wait_timeout_seconds,
            runner_max_auto_resume_attempts=runner_max_auto_resume_attempts,
            checkpoint_directory=str(payload.get("checkpoint_directory", DEFAULT_CHECKPOINT_DIRECTORY)),
            writeback_ready_comment=str(payload.get("writeback_ready_comment", "DOR Met, proceed to dev")),
            writeback_ready_state=str(payload.get("writeback_ready_state", "2")),
        )


@dataclass(frozen=True)
class WorkflowWatcherDefinition:
    """Configuration for a watcher that starts or monitors workflow runs."""

    watcher_name: str
    source_system: str
    trigger_mode: str
    trigger_query: str
    is_enabled: bool = True
    poll_interval_seconds: float = 15.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the watcher definition to JSON-friendly data."""
        return asdict(self)


@dataclass(frozen=True)
class WorkflowNotificationRouteDefinition:
    """Configuration for a notification target such as Discord or email."""

    route_name: str
    channel_type: str
    destination: str
    is_enabled: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the notification route to JSON-friendly data."""
        return asdict(self)


@dataclass(frozen=True)
class WorkflowDefinition:
    """A named workflow that combines rule sets, watchers, and notification routes."""

    workflow_name: str
    description: str
    rule_set: WorkflowRuleSetDefinition
    watchers: tuple[WorkflowWatcherDefinition, ...] = field(default_factory=tuple)
    notification_routes: tuple[WorkflowNotificationRouteDefinition, ...] = field(default_factory=tuple)
    is_active: bool = True
    version: int = 1
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @classmethod
    def create_default(cls) -> WorkflowDefinition:
        """Create the default workflow definition that mirrors the current POC."""
        return cls(
            workflow_name=DEFAULT_WORKFLOW_NAME,
            description=DEFAULT_WORKFLOW_DESCRIPTION,
            rule_set=WorkflowRuleSetDefinition.from_default_poc_behavior(),
            watchers=(
                WorkflowWatcherDefinition(
                    watcher_name="servicenow_polling_watcher",
                    source_system="ServiceNow",
                    trigger_mode="polling",
                    trigger_query="active=true",
                    metadata={"ticket_limit": 10},
                ),
            ),
            notification_routes=(
                WorkflowNotificationRouteDefinition(
                    route_name="discord_default",
                    channel_type="discord_webhook",
                    destination="https://discord.example.invalid/webhook",
                    metadata={"purpose": "example"},
                ),
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the workflow definition to JSON-friendly data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> WorkflowDefinition:
        """Rehydrate a workflow definition from JSON-compatible payload."""
        rule_set = WorkflowRuleSetDefinition.from_dict(payload["rule_set"])
        watchers = tuple(
            WorkflowWatcherDefinition(
                watcher_name=watcher_payload["watcher_name"],
                source_system=watcher_payload["source_system"],
                trigger_mode=watcher_payload["trigger_mode"],
                trigger_query=watcher_payload["trigger_query"],
                is_enabled=bool(watcher_payload.get("is_enabled", True)),
                poll_interval_seconds=float(watcher_payload.get("poll_interval_seconds", 15.0)),
                metadata=dict(watcher_payload.get("metadata", {})),
            )
            for watcher_payload in payload.get("watchers", [])
        )
        notification_routes = tuple(
            WorkflowNotificationRouteDefinition(
                route_name=route_payload["route_name"],
                channel_type=route_payload["channel_type"],
                destination=route_payload["destination"],
                is_enabled=bool(route_payload.get("is_enabled", True)),
                metadata=dict(route_payload.get("metadata", {})),
            )
            for route_payload in payload.get("notification_routes", [])
        )
        return cls(
            workflow_name=str(payload["workflow_name"]),
            description=str(payload["description"]),
            rule_set=rule_set,
            watchers=watchers,
            notification_routes=notification_routes,
            is_active=bool(payload.get("is_active", True)),
            version=int(payload.get("version", 1)),
            created_at=str(payload.get("created_at", datetime.now(timezone.utc).isoformat())),
            updated_at=str(payload.get("updated_at", datetime.now(timezone.utc).isoformat())),
        )


@dataclass(frozen=True)
class WorkflowStopEvent:
    """A record that a workflow stopped and needs human action."""

    workflow_name: str
    stop_reason: str
    stop_summary: str
    checkpoint_id: str | None = None
    stop_event_id: str = field(default_factory=lambda: f"stop_{uuid4().hex}")
    requires_response: bool = True
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the stop event to JSON-friendly data."""
        return asdict(self)


@dataclass(frozen=True)
class WorkflowStopResponse:
    """A record of the action taken in response to a paused workflow."""

    stop_event_id: str
    responder_name: str
    action: WorkflowResponseAction
    notes: str
    response_id: str = field(default_factory=lambda: f"response_{uuid4().hex}")
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the stop response to JSON-friendly data."""
        response_payload = asdict(self)
        response_payload["action"] = self.action.value
        return response_payload


# ── Execution log event type constants ───────────────────────────────────────

LOG_EVENT_WORKFLOW_STARTED = "workflow_started"
LOG_EVENT_WORKFLOW_RESUMED = "workflow_resumed"
LOG_EVENT_WORKFLOW_COMPLETED = "workflow_completed"
LOG_EVENT_WORKFLOW_FAILED = "workflow_failed"
LOG_EVENT_DOR_VALIDATION = "dor_validation"
LOG_EVENT_GAP_ANALYSIS = "gap_analysis"
LOG_EVENT_HITL_CHECKPOINT = "hitl_checkpoint_created"
LOG_EVENT_DISCORD_REPLY = "discord_reply_received"
LOG_EVENT_LLM_CLASSIFIED = "llm_classified"
LOG_EVENT_CHECKPOINT_RESOLVED = "checkpoint_resolved"
LOG_EVENT_CLARIFICATION_SENT = "clarification_sent"
LOG_EVENT_SLA_BREACH = "sla_breach"

LOG_LEVEL_INFO = "info"
LOG_LEVEL_SUCCESS = "success"
LOG_LEVEL_WARNING = "warning"
LOG_LEVEL_ERROR = "error"


@dataclass(frozen=True)
class WorkflowExecutionLogEntry:
    """A single timestamped event in the workflow execution log.

    Written by the workflow runner and bridge processes; read by the admin console
    frontend to show a live conversation timeline for each ticket.
    """

    ticket_id: str
    level: str
    event_type: str
    message: str
    checkpoint_id: str | None = None
    actor: str | None = None
    detail: dict[str, Any] = field(default_factory=dict)
    log_id: str = field(default_factory=lambda: f"log_{uuid4().hex[:12]}")
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ── Infrastructure connection configuration models ────────────────────────────


@dataclass(frozen=True)
class ServiceNowIssueTypeConfig:
    """Configuration for one ServiceNow issue type (table).

    Each issue type has its own table, poll filter, field selection, and writeback
    settings so Incident, Problem, and Change Request can all be monitored with
    appropriate field mappings independently.
    """

    issue_type_name: str          # User-facing label e.g. "Incident", "Problem"
    table_name: str               # SNow API table name e.g. "incident", "problem"
    poll_query_filter: str = "active=true"
    writeback_ready_comment: str = "DOR Met, proceed to dev"
    writeback_ready_state: str = "2"
    selected_fields: tuple = ()   # tuple of {field_name, field_label} dicts
    display_field_names: tuple = ()  # field_names to show in pipeline cards

    def to_dict(self) -> dict[str, Any]:
        return {
            "issue_type_name": self.issue_type_name,
            "table_name": self.table_name,
            "poll_query_filter": self.poll_query_filter,
            "writeback_ready_comment": self.writeback_ready_comment,
            "writeback_ready_state": self.writeback_ready_state,
            "selected_fields": list(self.selected_fields),
            "display_field_names": list(self.display_field_names),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ServiceNowIssueTypeConfig":
        raw_fields = payload.get("selected_fields") or []
        return cls(
            issue_type_name=str(payload.get("issue_type_name", "Incident")),
            table_name=str(payload.get("table_name", "incident")),
            poll_query_filter=str(payload.get("poll_query_filter", "active=true")),
            writeback_ready_comment=str(payload.get("writeback_ready_comment", "DOR Met, proceed to dev")),
            writeback_ready_state=str(payload.get("writeback_ready_state", "2")),
            selected_fields=tuple(
                {"field_name": str(f.get("field_name", "")), "field_label": str(f.get("field_label", ""))}
                for f in raw_fields if isinstance(f, dict)
            ),
            display_field_names=tuple(str(n) for n in (payload.get("display_field_names") or [])),
        )


@dataclass(frozen=True)
class ServiceNowConnectionConfig:
    """Full connection and field-mapping settings for a ServiceNow integration."""

    instance_url: str
    username: str
    password: str
    poll_ticket_limit: int = 10
    request_timeout_seconds: int = 20
    webhook_secret: str = ""
    # Per-issue-type configurations (Incident, Problem, Change Request, etc.)
    issue_types: tuple = ()

    def to_dict(self) -> dict[str, Any]:
        """Serialize ServiceNow connection settings to JSON-friendly data."""
        return {
            "instance_url": self.instance_url,
            "username": self.username,
            "password": self.password,
            "poll_ticket_limit": self.poll_ticket_limit,
            "request_timeout_seconds": self.request_timeout_seconds,
            "webhook_secret": self.webhook_secret,
            "issue_types": [it.to_dict() for it in self.issue_types],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ServiceNowConnectionConfig":
        """Rehydrate ServiceNow connection settings from a JSON-compatible payload."""
        raw_issue_types = payload.get("issue_types") or []
        # Backward compatibility: migrate old single-table flat config to issue_types[0]
        if not raw_issue_types and payload.get("table_name"):
            raw_issue_types = [{
                "issue_type_name": "Incident",
                "table_name": payload.get("table_name", "incident"),
                "poll_query_filter": payload.get("poll_query_filter", "active=true"),
                "writeback_ready_comment": payload.get("writeback_ready_comment", "DOR Met, proceed to dev"),
                "writeback_ready_state": payload.get("writeback_ready_state", "2"),
                "selected_fields": payload.get("selected_fields") or [],
                "display_field_names": payload.get("display_field_names") or ["short_description"],
            }]
        return cls(
            instance_url=str(payload["instance_url"]),
            username=str(payload["username"]),
            password=str(payload["password"]),
            poll_ticket_limit=int(payload.get("poll_ticket_limit", 10)),
            request_timeout_seconds=int(payload.get("request_timeout_seconds", 20)),
            webhook_secret=str(payload.get("webhook_secret", "")),
            issue_types=tuple(
                ServiceNowIssueTypeConfig.from_dict(it)
                for it in raw_issue_types
                if isinstance(it, dict)
            ),
        )


@dataclass(frozen=True)
class LangfuseConfig:
    """Langfuse LLM observability configuration.

    When enabled, every workflow run is sent to Langfuse as a named trace so
    operators can inspect prompts, responses, token usage, latency, and cost
    in the Langfuse dashboard without reading container logs.
    """

    is_enabled: bool = True
    public_key: str = ""
    secret_key: str = ""
    host: str = "https://cloud.langfuse.com"
    # Populated automatically when the operator clicks "Test Connection" — the
    # Langfuse /api/public/projects response contains the project UUID needed to
    # build per-trace deep-links on the Pipeline page.
    project_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> LangfuseConfig:
        return cls(
            is_enabled=bool(payload.get("is_enabled", True)),
            public_key=str(payload.get("public_key", "")),
            secret_key=str(payload.get("secret_key", "")),
            host=str(payload.get("host", "https://cloud.langfuse.com")),
            project_id=str(payload.get("project_id", "")),
        )


@dataclass(frozen=True)
class JiraFieldConfig:
    """Configuration for one Jira field populated during ticket creation."""

    field_key: str        # Jira API field key e.g. "summary", "priority", "customfield_10016"
    field_label: str      # Human-readable label from Jira createmeta
    value_source: str     # "fixed" | "snow_field" | "ai_generated"
    fixed_value: str = ""       # used when value_source == "fixed"
    snow_field_name: str = ""   # used when value_source == "snow_field" (the SNow API field name)
    is_required: bool = False   # whether Jira marks this field required

    def to_dict(self) -> dict[str, Any]:
        return {
            "field_key": self.field_key,
            "field_label": self.field_label,
            "value_source": self.value_source,
            "fixed_value": self.fixed_value,
            "snow_field_name": self.snow_field_name,
            "is_required": self.is_required,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> JiraFieldConfig:
        return cls(
            field_key=str(payload.get("field_key", "")),
            field_label=str(payload.get("field_label", "")),
            value_source=str(payload.get("value_source", "fixed")),
            fixed_value=str(payload.get("fixed_value", "")),
            snow_field_name=str(payload.get("snow_field_name", "")),
            is_required=bool(payload.get("is_required", False)),
        )


@dataclass(frozen=True)
class JiraConnectionConfig:
    """Full connection settings for a Jira project integration."""

    base_url: str
    username: str
    api_token: str
    project_key: str = "SDLC"
    default_issue_type: str = "Story"
    default_priority: str = "Medium"
    api_version: str = "2"
    auto_labels: list = field(default_factory=lambda: ["dbai-poc"])
    field_configs: tuple = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        """Serialize Jira connection settings to JSON-friendly data."""
        return {
            "base_url": self.base_url,
            "username": self.username,
            "api_token": self.api_token,
            "project_key": self.project_key,
            "default_issue_type": self.default_issue_type,
            "default_priority": self.default_priority,
            "api_version": self.api_version,
            "auto_labels": list(self.auto_labels),
            "field_configs": [f.to_dict() for f in self.field_configs],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> JiraConnectionConfig:
        """Rehydrate Jira connection settings from a JSON-compatible payload."""
        raw_field_configs = payload.get("field_configs", [])
        return cls(
            base_url=str(payload["base_url"]),
            username=str(payload["username"]),
            api_token=str(payload["api_token"]),
            project_key=str(payload.get("project_key", "SDLC")),
            default_issue_type=str(payload.get("default_issue_type", "Story")),
            default_priority=str(payload.get("default_priority", "Medium")),
            api_version=str(payload.get("api_version", "2")),
            auto_labels=list(payload.get("auto_labels", ["dbai-poc"])),
            field_configs=tuple(
                JiraFieldConfig.from_dict(fc) for fc in (raw_field_configs or [])
            ),
        )


@dataclass(frozen=True)
class GitHubConnectionConfig:
    """GitHub App connection settings for the write connector (create/comment/label/close issues).

    Authentication is a GitHub App, not a personal token: app_id + private_key + installation_id let
    the runtime mint short-lived installation tokens. ``repo`` is 'owner/name'. ``default_labels`` are
    applied to issues a Create→GitHub step opens unless the step's own config overrides them.
    """

    repo: str = ""
    app_id: str = ""
    private_key: str = ""
    installation_id: str = ""
    default_labels: list = field(default_factory=list)

    def is_configured(self) -> bool:
        """Return True only when every credential needed to mint an installation token is present."""
        return bool(self.repo and self.app_id and self.private_key and self.installation_id)

    def to_dict(self) -> dict[str, Any]:
        """Serialize GitHub connection settings to JSON-friendly data."""
        return {
            "repo": self.repo,
            "app_id": self.app_id,
            "private_key": self.private_key,
            "installation_id": self.installation_id,
            "default_labels": list(self.default_labels),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> GitHubConnectionConfig:
        """Rehydrate GitHub connection settings from a JSON-compatible payload."""
        if not payload:
            return cls()
        return cls(
            repo=str(payload.get("repo", "")),
            app_id=str(payload.get("app_id", "")),
            private_key=str(payload.get("private_key", "")),
            installation_id=str(payload.get("installation_id", "")),
            default_labels=list(payload.get("default_labels", [])),
        )


@dataclass(frozen=True)
class NotificationChannelConfig:
    """Settings for a single notification channel such as Discord, Teams, or Slack."""

    channel_name: str
    platform: str
    webhook_url: str
    is_enabled: bool = True
    notify_on_stop: bool = True
    notify_on_complete: bool = False
    notify_on_error: bool = True
    notify_on_trigger_error: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize notification channel settings to JSON-friendly data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> NotificationChannelConfig:
        """Rehydrate a notification channel config from a JSON-compatible payload."""
        return cls(
            channel_name=str(payload["channel_name"]),
            platform=str(payload["platform"]),
            webhook_url=str(payload["webhook_url"]),
            is_enabled=bool(payload.get("is_enabled", True)),
            notify_on_stop=bool(payload.get("notify_on_stop", True)),
            notify_on_complete=bool(payload.get("notify_on_complete", False)),
            notify_on_error=bool(payload.get("notify_on_error", True)),
            notify_on_trigger_error=bool(payload.get("notify_on_trigger_error", False)),
        )


@dataclass(frozen=True)
class RunnerConfig:
    """Timing and checkpoint settings for the continuous workflow runner."""

    poll_interval_seconds: float = 15.0
    human_wait_timeout_seconds: float = 0.0
    max_auto_resume_attempts: int = 0
    checkpoint_directory: str = ".hitl_checkpoints"
    environment_label: str = "development"

    def to_dict(self) -> dict[str, Any]:
        """Serialize runner timing settings to JSON-friendly data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RunnerConfig:
        """Rehydrate runner settings from a JSON-compatible payload, using defaults for missing keys."""
        human_wait_timeout_seconds = float(payload.get("human_wait_timeout_seconds", 0.0))
        max_auto_resume_attempts = int(payload.get("max_auto_resume_attempts", 0))
        # Legacy configurations used the default pair 300/3; map to the new default pair 0/0.
        if (
            human_wait_timeout_seconds == LEGACY_HUMAN_WAIT_TIMEOUT_SECONDS
            and max_auto_resume_attempts == LEGACY_MAX_AUTO_RESUME_ATTEMPTS
        ):
            human_wait_timeout_seconds = 0.0
            max_auto_resume_attempts = 0
        return cls(
            poll_interval_seconds=float(payload.get("poll_interval_seconds", 15.0)),
            human_wait_timeout_seconds=human_wait_timeout_seconds,
            max_auto_resume_attempts=max_auto_resume_attempts,
            checkpoint_directory=str(payload.get("checkpoint_directory", ".hitl_checkpoints")),
            environment_label=str(payload.get("environment_label", "development")),
        )


_DEFAULT_DOR_LLM_PROMPT: str = (
    "You are a strict Definition of Ready (DoR) validator for software work intake. "
    "Judge whether the ticket genuinely satisfies each DoR criterion based on MEANING, "
    "not on the presence of specific keywords — a clearly stated business outcome counts "
    "as Business Value even if the word 'ROI' is absent. Respond with ONLY a JSON object "
    "that conforms to this schema, with no prose and no markdown code fences:\n{schema}"
)

_DEFAULT_GAP_QUESTION_PROMPT: str = (
    "You are a senior business analyst reviewing a software development intake ticket.\n\n"
    "Ticket Title: {title}\n"
    "Ticket Description: {description}\n\n"
    "The Definition of Ready check found these criteria are NOT yet satisfied:\n"
    "{criteria_list}\n\n"
    "Write up to {count} specific clarification questions for the Product Owner.\n"
    "Each question must:\n"
    "- Directly reference details from this specific ticket (not be generic)\n"
    "- Target one of the unsatisfied criteria listed above\n"
    "- Be answerable in 1-3 sentences by the person who requested the work\n"
    "- Give the development team enough information to begin implementation once answered\n\n"
    "Return a numbered list only — no preamble, no explanation, nothing else:\n"
    "1. [question]\n"
    "2. [question]\n"
)


def _default_constraint_rules() -> list[dict[str, Any]]:
    """Shipped DoR constraint rules as JSON-friendly dicts.

    Sourced from the canonical POC rule set so the editable global config and the
    runtime rule set share one set of defaults (no drift between them).
    """
    rule_set = WorkflowRuleSetDefinition.from_default_poc_behavior()
    return [
        {
            "rule_name": rule.rule_name,
            "relevance_keywords": list(rule.relevance_keywords),
            "satisfaction_keywords": list(rule.satisfaction_keywords),
            "missing_reason": rule.missing_reason,
        }
        for rule in rule_set.validation_constraint_rules
    ]


def _default_gap_question_templates() -> list[dict[str, Any]]:
    """Shipped gap-question templates as JSON-friendly dicts (same canonical source)."""
    rule_set = WorkflowRuleSetDefinition.from_default_poc_behavior()
    return [
        {
            "criterion_name": template.criterion_name,
            "question_text": template.question_text,
            "existing_info_keywords": list(template.existing_info_keywords),
        }
        for template in rule_set.gap_question_templates
    ]


def _default_acceptance_structure_tokens() -> list[str]:
    """Shipped acceptance-criteria structure tokens (same canonical source)."""
    return list(WorkflowRuleSetDefinition.from_default_poc_behavior().validation_acceptance_structure_tokens)


@dataclass(frozen=True)
class ValidationKeywordConfig:
    """Keyword lists, thresholds, constraint rules, gap templates, and LLM prompts used by the DoR validator.

    These are the behavior-driving criteria the validator and gap questioner judge a
    ticket against. The two prompt fields are the actual system instructions given to the
    AI; the keyword lists, constraint rules, and gap templates are the previously
    code-only criteria now surfaced as one editable config. Operators (and the assistant)
    customise them in the admin console to reflect their own DoR standards without
    touching code.
    """

    business_value_keywords: list = field(
        default_factory=lambda: ["business value", "roi", "impact", "revenue", "cost", "savings"]
    )
    user_persona_keywords: list = field(
        default_factory=lambda: ["as a ", "as an ", "persona", "stakeholder"]
    )
    acceptance_criteria_keywords: list = field(
        default_factory=lambda: ["acceptance criteria", "shall", "must", "given", "when", "then"]
    )
    min_words_for_llm: int = 20
    max_gap_questions: int = 4
    # LLM system prompts — editable in the admin console.
    # {schema} is substituted at runtime with the JSON response schema.
    dor_llm_prompt: str = _DEFAULT_DOR_LLM_PROMPT
    # {title}, {description}, {criteria_list}, {count} are substituted at runtime.
    gap_question_prompt: str = _DEFAULT_GAP_QUESTION_PROMPT
    # Previously code-only criteria, now part of the editable global config so the agent
    # config surface can express everything the per-workflow rule set can (FR-003/FR-004).
    acceptance_structure_tokens: list = field(default_factory=_default_acceptance_structure_tokens)
    constraint_rules: list = field(default_factory=_default_constraint_rules)
    gap_question_templates: list = field(default_factory=_default_gap_question_templates)

    def to_dict(self) -> dict[str, Any]:
        """Serialize validation keyword settings to JSON-friendly data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ValidationKeywordConfig:
        """Rehydrate validation settings from a JSON-compatible payload, using defaults for missing keys."""
        return cls(
            business_value_keywords=list(
                payload.get("business_value_keywords", ["business value", "roi", "impact"])
            ),
            user_persona_keywords=list(
                payload.get("user_persona_keywords", ["as a ", "as an ", "persona", "stakeholder"])
            ),
            acceptance_criteria_keywords=list(
                payload.get(
                    "acceptance_criteria_keywords",
                    ["acceptance criteria", "shall", "must", "given", "when", "then"],
                )
            ),
            min_words_for_llm=int(payload.get("min_words_for_llm", 20)),
            max_gap_questions=int(payload.get("max_gap_questions", 4)),
            dor_llm_prompt=str(payload.get("dor_llm_prompt", _DEFAULT_DOR_LLM_PROMPT)),
            gap_question_prompt=str(payload.get("gap_question_prompt", _DEFAULT_GAP_QUESTION_PROMPT)),
            # Tolerate older stores that predate these fields by falling back to shipped defaults.
            acceptance_structure_tokens=list(
                payload.get("acceptance_structure_tokens", _default_acceptance_structure_tokens())
            ),
            constraint_rules=list(payload.get("constraint_rules", _default_constraint_rules())),
            gap_question_templates=list(
                payload.get("gap_question_templates", _default_gap_question_templates())
            ),
        )


@dataclass(frozen=True)
class ConversationPolicyConfig:
    """Human-conversation policy that controls escalation and closure behavior for PO clarifications."""

    primary_channel_platform: str = "discord"
    response_sla_minutes: int = 60
    escalation_sla_minutes: int = 240
    is_auto_reject_enabled: bool = True
    is_reopen_allowed: bool = True
    multi_response_policy: str = "first_response_wins"
    plain_language_guidance: str = (
        "Ask one clear question at a time in plain language and wait for the Product Owner response."
    )
    # Optional dedicated escalation channel — when set, SLA tier-1 and auto-reject events
    # are also posted here (e.g. a #sla-alerts Discord webhook). Falls back to the env var
    # DISCORD_ESCALATION_WEBHOOK_URL when empty so operators can configure it either way.
    escalation_channel_webhook_url: str = ""
    # SimHITL — when enabled, the runners automatically respond to HITL checkpoints each
    # poll cycle so the full idea-to-production flow can be validated without a human in
    # the loop.  sim_hitl_webhook_url receives a notification for every auto-response
    # (posts to a separate #poc-escalation-chat channel so the team can observe the flow).
    sim_hitl_enabled: bool = False
    sim_hitl_webhook_url: str = ""
    # Per-persona SimHITL auto-respond switches (replace the old normal/escalation/all enum).
    # Each maps 1:1 to a simulated persona/channel so the escalation test is just "TestBot off":
    #   sim_hitl_testbot_responds — DBAI-TestBot (Product Owner) auto-answers primary checkpoints
    #   sim_hitl_bossbot_responds — DBAI-BossBot (senior reviewer) auto-answers escalated checkpoints
    # Legacy mapping (from_dict back-compat): normal→(T:on,B:off), escalation→(T:off,B:on), all→both.
    sim_hitl_testbot_responds: bool = True
    sim_hitl_bossbot_responds: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize conversation-policy settings to JSON-friendly data."""
        return asdict(self)

    @staticmethod
    def _persona_flags_from_payload(payload: dict[str, Any]) -> tuple[bool, bool]:
        """Resolve (testbot_responds, bossbot_responds), honoring the legacy sim_hitl_mode enum.

        New per-persona booleans win when present; otherwise derive them from a legacy
        sim_hitl_mode value so configs persisted before the per-bot refactor keep working.
        """
        has_new_keys = "sim_hitl_testbot_responds" in payload or "sim_hitl_bossbot_responds" in payload
        if has_new_keys:
            return (
                bool(payload.get("sim_hitl_testbot_responds", True)),
                bool(payload.get("sim_hitl_bossbot_responds", False)),
            )
        legacy_mode = str(payload.get("sim_hitl_mode", "normal")).strip().lower()
        testbot = legacy_mode != "escalation"  # normal/all → TestBot answers
        bossbot = legacy_mode in ("escalation", "all")  # escalation/all → BossBot answers
        return (testbot, bossbot)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ConversationPolicyConfig:
        """Rehydrate conversation-policy settings from a JSON-compatible payload."""
        testbot_responds, bossbot_responds = cls._persona_flags_from_payload(payload)
        return cls(
            primary_channel_platform=str(payload.get("primary_channel_platform", "discord")),
            response_sla_minutes=int(payload.get("response_sla_minutes", 60)),
            escalation_sla_minutes=int(payload.get("escalation_sla_minutes", 240)),
            is_auto_reject_enabled=bool(payload.get("is_auto_reject_enabled", True)),
            is_reopen_allowed=bool(payload.get("is_reopen_allowed", True)),
            multi_response_policy=str(payload.get("multi_response_policy", "first_response_wins")),
            plain_language_guidance=str(
                payload.get(
                    "plain_language_guidance",
                    "Ask one clear question at a time in plain language and wait for the Product Owner response.",
                )
            ),
            escalation_channel_webhook_url=str(payload.get("escalation_channel_webhook_url", "")),
            sim_hitl_enabled=bool(payload.get("sim_hitl_enabled", False)),
            sim_hitl_webhook_url=str(payload.get("sim_hitl_webhook_url", "")),
            sim_hitl_testbot_responds=testbot_responds,
            sim_hitl_bossbot_responds=bossbot_responds,
        )


@dataclass(frozen=True)
class AIRuntimeConfig:
    """Runtime controls that define how the workflow invokes AI and integration adapters."""

    integration_mode: str = "rest"
    ai_provider: str = "anthropic"
    model_name: str = "claude-sonnet-4.5"
    credential_reference: str = ""
    system_prompt: str = "Validate readiness, ask clarifying questions, and keep explanations business-friendly."
    temperature: float = 0.2

    def to_dict(self) -> dict[str, Any]:
        """Serialize AI runtime settings to JSON-friendly data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> AIRuntimeConfig:
        """Rehydrate AI runtime settings from a JSON-compatible payload."""
        return cls(
            integration_mode=str(payload.get("integration_mode", "rest")),
            ai_provider=str(payload.get("ai_provider", "anthropic")),
            model_name=str(payload.get("model_name", "claude-sonnet-4.5")),
            credential_reference=str(payload.get("credential_reference", "")),
            system_prompt=str(
                payload.get(
                    "system_prompt",
                    "Validate readiness, ask clarifying questions, and keep explanations business-friendly.",
                )
            ),
            temperature=float(payload.get("temperature", 0.2)),
        )


@dataclass(frozen=True)
class RuntimeExperienceConfig:
    """PO-facing runtime bundle for conversation policy and AI invocation defaults."""

    is_enabled: bool = True
    conversation_policy: ConversationPolicyConfig = field(default_factory=ConversationPolicyConfig)
    ai_runtime: AIRuntimeConfig = field(default_factory=AIRuntimeConfig)
    # Master feature flag for in-app "Dev Mode". OFF by default (demo-safe): when off, gated
    # features (SimHITL controls, the Test tab, and manual/assistant agent+workflow creation) are
    # hidden/declined. Deliberately a single boolean so one switch reveals everything for builders.
    dev_mode_enabled: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Serialize runtime experience settings to JSON-friendly data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RuntimeExperienceConfig:
        """Rehydrate runtime experience settings from a JSON-compatible payload."""
        return cls(
            is_enabled=bool(payload.get("is_enabled", True)),
            conversation_policy=ConversationPolicyConfig.from_dict(payload.get("conversation_policy") or {}),
            ai_runtime=AIRuntimeConfig.from_dict(payload.get("ai_runtime") or {}),
            dev_mode_enabled=bool(payload.get("dev_mode_enabled", False)),
        )


# How the legacy single-instance ready-path step IDs map onto generic action instances. This is
# the back-compat bridge: every workflow saved before the composable builder stored its ready path
# as these fixed step IDs, so we translate them into ActionSteps on load (jira_create -> a
# Create bound to Jira, etc.). Keeping it here keeps the migration in one obvious place.
_LEGACY_STEP_ID_TO_ACTION: dict[str, tuple[str, str]] = {
    WORKFLOW_STEP_JIRA_CREATE: (ACTION_KIND_CREATE, ACTION_CONNECTOR_JIRA),
    WORKFLOW_STEP_SERVICENOW_WRITEBACK: (ACTION_KIND_WRITEBACK, ACTION_CONNECTOR_SERVICENOW),
    WORKFLOW_STEP_SERVICENOW_CLOSE: (ACTION_KIND_CLOSE, ACTION_CONNECTOR_SERVICENOW),
}


@dataclass(frozen=True)
class ActionStep:
    """One composable action instance in a workflow's ready path.

    Unlike the fixed spine steps (intake/validation/gap/HITL), action steps are generic,
    repeatable, and reorderable: each binds an action kind (create/writeback/close) to a connector
    (jira/github/servicenow) plus its own configuration. They run sequentially on the shared
    TicketState after validation passes; a Create records what it produced in TicketState.created_refs
    so a later Writeback/Close for the same connector can find it without any expression language.
    """

    instance_id: str
    action_kind: str
    connector: str
    config: dict[str, Any] = field(default_factory=dict)

    def is_supported(self) -> bool:
        """Return True when both the action kind and the connector are recognized values."""
        return self.action_kind in SUPPORTED_ACTION_KINDS and self.connector in SUPPORTED_ACTION_CONNECTORS

    def to_dict(self) -> dict[str, Any]:
        """Serialize one action instance to JSON-friendly data."""
        return {
            "instance_id": self.instance_id,
            "action_kind": self.action_kind,
            "connector": self.connector,
            "config": dict(self.config),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ActionStep:
        """Rehydrate one action instance from a JSON-compatible payload."""
        return cls(
            instance_id=str(payload.get("instance_id") or ""),
            action_kind=str(payload.get("action_kind") or ""),
            connector=str(payload.get("connector") or ""),
            config=dict(payload.get("config") or {}),
        )


def _action_steps_from_ready_path(ready_path_steps: list[str]) -> list[ActionStep]:
    """Translate legacy ready-path step IDs into the equivalent ordered action instances.

    Used for both the default blueprint and back-compat loading of workflows saved before the
    composable builder existed. Step IDs with no action equivalent (none today on the ready path)
    are skipped rather than failing the load.
    """
    migrated_action_steps: list[ActionStep] = []
    for step_position, legacy_step_id in enumerate(ready_path_steps):
        action_pair = _LEGACY_STEP_ID_TO_ACTION.get(legacy_step_id)
        if action_pair is None:
            continue
        action_kind, connector = action_pair
        migrated_action_steps.append(
            ActionStep(
                instance_id=f"{legacy_step_id}-{step_position}",
                action_kind=action_kind,
                connector=connector,
                config={},
            )
        )
    return migrated_action_steps


@dataclass(frozen=True)
class WorkflowBlueprintConfig:
    """The SDLC workflow structure — now frozen as "Workflow #1": the fixed spine plus an ordered
    list of composable action steps.

    The author-facing builder that edited this has been removed; the persisted blueprint is read at
    runtime to construct the live SDLC graph and is no longer mutated through the console. The richer,
    first-class Workflow model (a registered LangGraph subgraph with its own trigger/metadata) arrives
    in a later phase; until then this default IS Workflow #1.

    The spine (pipeline_steps / not_ready_path_steps) stays as fixed single-instance step IDs. The
    ready path is expressed as ``action_steps`` — generic, repeatable, reorderable actions bound to
    connectors. ``ready_path_steps`` is retained for backward compatibility (older readers and the
    saved-template snapshots) and is kept consistent with ``action_steps`` on construction.
    """

    pipeline_steps: list[str] = field(default_factory=list)
    is_not_ready_path_enabled: bool = True
    ready_path_steps: list[str] = field(default_factory=list)
    not_ready_path_steps: list[str] = field(default_factory=list)
    action_steps: list[ActionStep] = field(default_factory=list)

    def __post_init__(self) -> None:
        # A blueprint built without explicit action steps (older API code paths, direct construction
        # in tests) derives them from its legacy ready-path step IDs, so the composable executor
        # always has an action list to run and migrated workflows behave exactly as before.
        if not self.action_steps and self.ready_path_steps:
            object.__setattr__(self, "action_steps", _action_steps_from_ready_path(self.ready_path_steps))

    @classmethod
    def default(cls) -> WorkflowBlueprintConfig:
        """Return Workflow #1 — the default SDLC blueprint (intake → validation → gap → HITL → Jira → ServiceNow)."""
        default_ready_path_steps = [WORKFLOW_STEP_JIRA_CREATE, WORKFLOW_STEP_SERVICENOW_WRITEBACK]
        return cls(
            pipeline_steps=[
                WORKFLOW_STEP_INTAKE,
                WORKFLOW_STEP_VALIDATION,
                WORKFLOW_STEP_GAP_ANALYSIS,
                WORKFLOW_STEP_HITL_PAUSE,
                WORKFLOW_STEP_JIRA_CREATE,
                WORKFLOW_STEP_SERVICENOW_WRITEBACK,
                # Deferred close-the-loop step (no graph node — it only activates
                # JiraDoneCloseTrigger): once the created Jira issue reaches a "done" status at
                # deploy, the originating ServiceNow incident is closed. Default-on so the loop
                # actually closes — a production defect ticket is resolved when its fix ships.
                WORKFLOW_STEP_SERVICENOW_CLOSE,
                # Deferred DoD gate (no graph node — it gates JiraDoneCloseTrigger): before the
                # ServiceNow ticket is closed, confirm the PR is merged and LLM AC check passes.
                # Must come after WORKFLOW_STEP_SERVICENOW_CLOSE (requires_before constraint).
                WORKFLOW_STEP_DEFINITION_OF_DONE,
            ],
            is_not_ready_path_enabled=True,
            ready_path_steps=list(default_ready_path_steps),
            not_ready_path_steps=[WORKFLOW_STEP_GAP_ANALYSIS, WORKFLOW_STEP_HITL_PAUSE],
            action_steps=_action_steps_from_ready_path(default_ready_path_steps),
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the workflow blueprint to JSON-friendly data (action steps included)."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> WorkflowBlueprintConfig:
        """Rehydrate workflow blueprint settings from a JSON-compatible payload.

        Back-compat: a blueprint saved before composable actions has no ``action_steps`` key, so we
        derive the action list from its legacy ``ready_path_steps``. A blueprint saved by the new
        builder carries ``action_steps`` directly and round-trips unchanged.
        """
        if not payload:
            return cls.default()
        ready_path_steps = list(payload.get("ready_path_steps", cls.default().ready_path_steps))
        if "action_steps" in payload and payload.get("action_steps") is not None:
            action_steps = [ActionStep.from_dict(entry) for entry in payload["action_steps"]]
        else:
            action_steps = _action_steps_from_ready_path(ready_path_steps)
        return cls(
            pipeline_steps=list(payload.get("pipeline_steps", cls.default().pipeline_steps)),
            is_not_ready_path_enabled=bool(
                payload.get("is_not_ready_path_enabled", cls.default().is_not_ready_path_enabled)
            ),
            ready_path_steps=ready_path_steps,
            not_ready_path_steps=list(payload.get("not_ready_path_steps", cls.default().not_ready_path_steps)),
            action_steps=action_steps,
        )


# ── Multi-workflow routing ────────────────────────────────────────────────────

ROUTING_OPERATOR_EQUALS = "equals"
ROUTING_OPERATOR_NOT_EQUALS = "not_equals"
ROUTING_OPERATOR_CONTAINS = "contains"
ROUTING_OPERATOR_STARTS_WITH = "starts_with"
SUPPORTED_ROUTING_OPERATORS = (
    ROUTING_OPERATOR_EQUALS,
    ROUTING_OPERATOR_NOT_EQUALS,
    ROUTING_OPERATOR_CONTAINS,
    ROUTING_OPERATOR_STARTS_WITH,
)


@dataclass(frozen=True)
class RoutingRule:
    """A single field-match condition for routing a ticket to a named workflow blueprint.

    All rules in a blueprint must match (AND logic). Rules are evaluated case-insensitively
    against the raw ServiceNow ticket payload fields.
    """

    field: str  # SNow payload field name, e.g. "category", "urgency", "priority"
    operator: str  # one of SUPPORTED_ROUTING_OPERATORS
    value: str  # comparison value — matched case-insensitively

    def to_dict(self) -> dict[str, Any]:
        return {"field": self.field, "operator": self.operator, "value": self.value}

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> RoutingRule:
        return cls(
            field=str(payload.get("field") or ""),
            operator=str(payload.get("operator") or ROUTING_OPERATOR_EQUALS),
            value=str(payload.get("value") or ""),
        )


@dataclass(frozen=True)
class NamedWorkflowBlueprint:
    """A named, routable workflow blueprint — a step sequence plus routing conditions.

    When a ticket arrives at intake the runner evaluates each non-default blueprint's
    routing_rules in order. The first blueprint whose rules ALL match is used; the
    is_default blueprint is the fallback when nothing else matches (or when there are no
    named blueprints at all — the legacy single-blueprint behaviour is preserved).
    """

    blueprint_id: str  # stable slug, e.g. "bug-fix", "p1-incident"
    display_name: str  # human-friendly label shown in logs and Pipeline cards
    routing_rules: list[RoutingRule] = field(default_factory=list)  # ALL must match (AND)
    is_default: bool = False  # exactly one blueprint should set this True
    blueprint: WorkflowBlueprintConfig = field(default_factory=WorkflowBlueprintConfig.default)

    def to_dict(self) -> dict[str, Any]:
        return {
            "blueprint_id": self.blueprint_id,
            "display_name": self.display_name,
            "routing_rules": [r.to_dict() for r in self.routing_rules],
            "is_default": self.is_default,
            "blueprint": self.blueprint.to_dict(),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> NamedWorkflowBlueprint:
        return cls(
            blueprint_id=str(payload.get("blueprint_id") or ""),
            display_name=str(payload.get("display_name") or ""),
            routing_rules=[
                RoutingRule.from_dict(r) for r in (payload.get("routing_rules") or [])
            ],
            is_default=bool(payload.get("is_default", False)),
            blueprint=WorkflowBlueprintConfig.from_dict(payload.get("blueprint") or {}),
        )


# ── Build workflow step and log-event constants ───────────────────────────────

WORKFLOW_STEP_BUILD_ASSIGNMENT = "build_assignment"
WORKFLOW_STEP_AI_PLANNING = "ai_planning"
WORKFLOW_STEP_IMPLEMENTATION_TRACKING = "implementation_tracking"
WORKFLOW_STEP_PR_REVIEW = "pr_review"
WORKFLOW_STEP_MERGE_DEPLOY = "merge_deploy"
WORKFLOW_STEP_DEPLOYMENT_CONFIRM = "deployment_confirm"
WORKFLOW_STEP_PRODUCTION_VERIFY = "production_verify"
WORKFLOW_STEP_MONITORING_SCAN = "monitoring_scan"
WORKFLOW_STEP_ANALYTICS_SIGNAL = "analytics_signal"

LOG_EVENT_BUILD_ASSIGNED = "build_assigned"
LOG_EVENT_AI_PLAN_GENERATED = "ai_plan_generated"
LOG_EVENT_PR_SUBMITTED = "pr_submitted"
LOG_EVENT_PR_REVIEWED = "pr_reviewed"
LOG_EVENT_DEPLOYED = "deployed"
LOG_EVENT_PRODUCTION_VERIFIED = "production_verified"
LOG_EVENT_DEFECT_DETECTED = "defect_detected"
LOG_EVENT_ENHANCEMENT_FLAGGED = "enhancement_flagged"


@dataclass(frozen=True)
class BuildWorkflowConfig:
    """Configuration for the AI-Augmented Build Workflow.

    Controls how tickets are assigned to developers, whether AI planning is enabled,
    and which notification channels receive build-phase events. Stored in SQLite so
    operators can change it from the admin console without restarting the runner.
    """

    assignment_mode: str = "round_robin"  # "round_robin" | "fixed" | "manual" | "jql"
    default_developer: str = ""
    developer_roster: tuple = field(default_factory=tuple)
    github_repo_url: str = ""
    # GitHub PR auto-detection — the runner polls the API for an open PR whose branch
    # contains the Jira issue ID so developers don't need to manually post their PR URL.
    github_api_token: str = ""
    github_branch_pattern: str = "{jira_id}"
    ai_planning_enabled: bool = True
    ai_planning_model_override: str = ""
    plan_notification_channel: str = ""
    pr_review_notification_channel: str = ""
    # JQL-based dynamic roster fields (used when assignment_mode == "jql")
    jql_roster_query: str = ""
    jql_roster_cache_minutes: int = 30

    def to_dict(self) -> dict[str, Any]:
        """Serialize the build workflow config to a JSON-friendly dictionary."""
        raw = asdict(self)
        # tuples are not JSON-serialisable; convert developer_roster to a list
        raw["developer_roster"] = list(raw["developer_roster"])
        return raw

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> BuildWorkflowConfig:
        """Rehydrate a build workflow config from a JSON-compatible payload."""
        return cls(
            assignment_mode=str(payload.get("assignment_mode", "round_robin")),
            default_developer=str(payload.get("default_developer", "")),
            developer_roster=tuple(payload.get("developer_roster", ())),
            github_repo_url=str(payload.get("github_repo_url", "")),
            github_api_token=str(payload.get("github_api_token", "")),
            github_branch_pattern=str(payload.get("github_branch_pattern", "{jira_id}")),
            ai_planning_enabled=bool(payload.get("ai_planning_enabled", True)),
            ai_planning_model_override=str(payload.get("ai_planning_model_override", "")),
            plan_notification_channel=str(payload.get("plan_notification_channel", "")),
            pr_review_notification_channel=str(payload.get("pr_review_notification_channel", "")),
            jql_roster_query=str(payload.get("jql_roster_query", "")),
            jql_roster_cache_minutes=int(payload.get("jql_roster_cache_minutes", 30)),
        )


@dataclass(frozen=True)
class ProductionWorkflowConfig:
    """Configuration for the Production Verification & Monitoring Workflow.

    Controls who verifies deployments, how often the monitoring scan runs,
    whether defects should auto-spawn new intake runs, and which monitoring
    backend to use. The API key for Azure App Insights is intentionally excluded
    here — it must be injected at runtime via the AZURE_APP_INSIGHTS_API_KEY
    environment variable (Forge Vault pattern) so secrets never touch the database.
    """

    default_verifier: str = ""
    verify_notification_channel: str = ""
    monitoring_enabled: bool = True
    monitoring_poll_interval_seconds: float = 60.0
    analytics_enabled: bool = True
    defect_intake_auto_spawn: bool = True
    # ── Monitoring provider selection ──────────────────────────────────────────
    # "simulated" uses SIMULATE_DEFECT env var (default for dev/CI).
    # "azure_app_insights" queries Azure App Insights REST API.
    # Add new provider types here as the product grows.
    monitoring_provider_type: str = "simulated"
    # Non-secret App Insights config — stored in DB, not in Forge Vault.
    azure_app_insights_app_id: str = ""
    azure_app_insights_query_window_minutes: int = 30
    # ── Monitoring scan retry (B2) ─────────────────────────────────────────────
    # App Insights ingests exceptions/failed requests with a 1–3 min lag, so a
    # single scan right after deploy can return a false "clean". When the scan is
    # clean the orchestrator re-scans up to monitoring_scan_max_attempts times,
    # waiting monitoring_scan_retry_delay_seconds between tries, to let late
    # telemetry surface. Set max_attempts=1 to disable retrying.
    monitoring_scan_max_attempts: int = 3
    monitoring_scan_retry_delay_seconds: float = 60.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize the production workflow config to a JSON-friendly dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ProductionWorkflowConfig:
        """Rehydrate a production workflow config from a JSON-compatible payload.

        Uses .get() with defaults throughout so configs saved before the monitoring
        provider fields were added continue to deserialise correctly.
        """
        return cls(
            default_verifier=str(payload.get("default_verifier", "")),
            verify_notification_channel=str(payload.get("verify_notification_channel", "")),
            monitoring_enabled=bool(payload.get("monitoring_enabled", True)),
            monitoring_poll_interval_seconds=float(payload.get("monitoring_poll_interval_seconds", 60.0)),
            analytics_enabled=bool(payload.get("analytics_enabled", True)),
            defect_intake_auto_spawn=bool(payload.get("defect_intake_auto_spawn", True)),
            monitoring_provider_type=str(payload.get("monitoring_provider_type", "simulated")),
            azure_app_insights_app_id=str(payload.get("azure_app_insights_app_id", "")),
            azure_app_insights_query_window_minutes=int(
                payload.get("azure_app_insights_query_window_minutes", 30)
            ),
            monitoring_scan_max_attempts=int(payload.get("monitoring_scan_max_attempts", 3)),
            monitoring_scan_retry_delay_seconds=float(
                payload.get("monitoring_scan_retry_delay_seconds", 60.0)
            ),
        )


# ── Field mapping configuration ────────────────────────────────────────────────
# These dataclasses describe how ticket fields are read from ServiceNow and written to Jira
# and back. Operators configure this in the admin console's Field Mapping screen; the runner
# reads the stored config at startup and applies it during intake and writeback.


@dataclass(frozen=True)
class JiraFieldMappingEntry:
    """One mapping from a workflow value to a specific Jira field."""

    jira_field_key: str        # e.g. "summary", "customfield_10137"
    source: str                # "ticket_title", "ticket_description", "acceptance_criteria",
    #                            "snow_ticket_number", "po_responses"
    label: str = ""            # human-readable label for the admin console UI
    enabled: bool = True


@dataclass(frozen=True)
class SnowReadFieldEntry:
    """One mapping from a ServiceNow source field to a normalized workflow field."""

    snow_field_name: str       # e.g. "short_description", "description", "u_business_value"
    maps_to: str               # "ticket_title", "ticket_description", "custom"
    label: str = ""
    enabled: bool = True


@dataclass(frozen=True)
class SnowWriteBackFieldEntry:
    """One mapping from a workflow value back to a ServiceNow field on DOR writeback."""

    snow_field_name: str       # e.g. "u_jira_key", "comments"
    value_source: str          # "jira_issue_id", "jira_issue_url", "jira_comment"
    label: str = ""
    enabled: bool = True


@dataclass(frozen=True)
class FieldMappingConfig:
    """Field-mapping configuration controlling how data flows between ServiceNow and Jira."""

    jira_fields: tuple = field(default_factory=tuple)
    snow_read_fields: tuple = field(default_factory=tuple)
    snow_write_fields: tuple = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        """Serialize field-mapping settings to JSON-friendly data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> FieldMappingConfig:
        """Rehydrate field-mapping settings from a JSON-compatible payload."""
        return cls(
            jira_fields=tuple(JiraFieldMappingEntry(**entry) for entry in data.get("jira_fields", [])),
            snow_read_fields=tuple(SnowReadFieldEntry(**entry) for entry in data.get("snow_read_fields", [])),
            snow_write_fields=tuple(SnowWriteBackFieldEntry(**entry) for entry in data.get("snow_write_fields", [])),
        )

    @classmethod
    def default(cls) -> FieldMappingConfig:
        """Return a sensible default mapping that mirrors the existing hardcoded field behavior."""
        return cls(
            jira_fields=(
                JiraFieldMappingEntry("summary", "ticket_title", "Summary", True),
                JiraFieldMappingEntry("description", "ticket_description", "Description", True),
                JiraFieldMappingEntry("customfield_10137", "acceptance_criteria", "Acceptance Criteria", True),
            ),
            snow_read_fields=(
                SnowReadFieldEntry("short_description", "ticket_title", "Short Description", True),
                SnowReadFieldEntry("description", "ticket_description", "Description", True),
            ),
            snow_write_fields=(
                SnowWriteBackFieldEntry("comments", "jira_comment", "Comments", True),
            ),
        )


@dataclass(frozen=True)
class ServiceNowCloseConfig:
    """Settings for the deferred 'Close ServiceNow Ticket' step (close-on-production).

    When the servicenow_close step is present in a workflow, the runner activates a
    trigger that watches the Jira issues this workflow created. Once such an issue
    reaches one of jira_done_statuses, the originating ServiceNow ticket is moved to
    snow_close_state and close_comment is posted. Authors configure this in plain
    language on the step's card; no trigger concept is exposed to them.
    """

    # Jira status names that count as "work reached production" (e.g. ["Done", "Released"]).
    jira_done_statuses: list = field(default_factory=lambda: ["Done"])
    # ServiceNow state value to set when closing (e.g. "7" = Closed, or "Closed").
    snow_close_state: str = "7"
    # ServiceNow resolution code (close_code). ServiceNow data policies typically make this
    # mandatory when an incident is closed — value must be one of the instance's choices.
    snow_close_code: str = "Solution provided"
    # Resolution / close notes (close_notes). Also commonly mandatory on close.
    close_comment: str = "Work delivered to production — closing per the linked Jira issue."

    def to_dict(self) -> dict[str, Any]:
        """Serialize the close settings to JSON-friendly data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> ServiceNowCloseConfig:
        """Rehydrate close settings from a JSON-compatible payload, using defaults for missing keys."""
        if not payload:
            return cls()
        statuses = payload.get("jira_done_statuses")
        return cls(
            jira_done_statuses=list(statuses) if statuses else ["Done"],
            snow_close_state=str(payload.get("snow_close_state", "7")),
            snow_close_code=str(payload.get("snow_close_code", "Solution provided")),
            close_comment=str(
                payload.get(
                    "close_comment",
                    "Work delivered to production — closing per the linked Jira issue.",
                )
            ),
        )


_DEFAULT_DOD_LLM_PROMPT = (
    "You are a strict Definition of Done (DoD) validator. "
    "Given a ticket's acceptance criteria and the pull request that delivers it, "
    "determine whether every acceptance criterion is satisfied by the delivered work. "
    "Be precise: partial satisfaction is NOT satisfaction. "
    "Respond with ONLY a JSON object conforming to this schema:\n{schema}"
)


@dataclass(frozen=True)
class DodConfig:
    """Configuration for the Definition of Done gate in the close-the-loop trigger."""

    require_pr_merged: bool = True
    llm_ac_check_enabled: bool = True
    dod_llm_prompt: str = _DEFAULT_DOD_LLM_PROMPT

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "DodConfig":
        if not payload:
            return cls()
        return cls(
            require_pr_merged=bool(payload.get("require_pr_merged", True)),
            llm_ac_check_enabled=bool(payload.get("llm_ac_check_enabled", True)),
            dod_llm_prompt=str(payload.get("dod_llm_prompt", _DEFAULT_DOD_LLM_PROMPT)),
        )


@dataclass(frozen=True)
class PipelineErrorConfig:
    """Configuration for pipeline error alerting, retry, and self-heal behaviour."""

    # POST a JSON alert to this webhook URL when the pipeline enters an error state.
    # Empty string = no webhook alert.
    error_alert_webhook: str = ""
    # Create a ServiceNow incident for the pipeline error so it re-enters the intake flow.
    create_incident_on_error: bool = False
    # Retry the failed ticket up to this many times (0 = no retry).
    max_retries: int = 0
    retry_backoff_seconds: int = 30
    # Future: allow the pipeline to self-heal by authoring a fix PR for its own errors.
    self_heal_enabled: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "PipelineErrorConfig":
        if not payload:
            return cls()
        return cls(
            error_alert_webhook=str(payload.get("error_alert_webhook", "")),
            create_incident_on_error=bool(payload.get("create_incident_on_error", False)),
            max_retries=int(payload.get("max_retries", 0)),
            retry_backoff_seconds=int(payload.get("retry_backoff_seconds", 30)),
            self_heal_enabled=bool(payload.get("self_heal_enabled", False)),
        )


@dataclass(frozen=True)
class AdminConsoleConfig:
    """
    Top-level config object combining all sub-configs for the workflow.

    This is the single source of truth for a deployment's connection settings,
    runner tuning, and notification routing — stored as one bundle so the entire
    configuration can be version-controlled, audited, and swapped atomically.
    """

    config_id: str
    config_name: str
    is_active: bool = True
    servicenow: Optional[ServiceNowConnectionConfig] = None
    jira: Optional[JiraConnectionConfig] = None
    github: Optional[GitHubConnectionConfig] = None
    langfuse: Optional[LangfuseConfig] = None
    runner: RunnerConfig = field(default_factory=RunnerConfig)
    validation: ValidationKeywordConfig = field(default_factory=ValidationKeywordConfig)
    runtime: RuntimeExperienceConfig = field(default_factory=RuntimeExperienceConfig)
    workflow_blueprint: WorkflowBlueprintConfig = field(default_factory=WorkflowBlueprintConfig.default)
    # Typed as plain list so JSON round-trips remain simple; elements are NotificationChannelConfig.
    notification_channels: list = field(default_factory=list)
    # Custom templates the operator has saved. Each entry is a plain dict with keys:
    # id, name, description, icon, category, created_at, config_snapshot.
    custom_templates: list = field(default_factory=list)
    # Settings for the deferred close-on-production step; only acted on when the
    # servicenow_close step is present in workflow_blueprint.
    servicenow_close: ServiceNowCloseConfig = field(default_factory=ServiceNowCloseConfig)
    # Definition of Done gate settings; only active when definition_of_done step is present.
    dod: DodConfig = field(default_factory=DodConfig)
    # Pipeline error alerting, retry, and self-heal settings.
    pipeline_error: PipelineErrorConfig = field(default_factory=PipelineErrorConfig)
    # Named routable workflow blueprints. When non-empty the runner evaluates each blueprint's
    # routing_rules against the incoming ticket and uses the first match; the is_default blueprint
    # is the fallback. Empty list = legacy single-blueprint behaviour (workflow_blueprint above).
    workflow_blueprints: list[NamedWorkflowBlueprint] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the full admin config to a JSON-friendly dictionary."""
        base = asdict(self)
        # asdict recursively converts all nested dataclasses; NamedWorkflowBlueprint and its
        # children are all frozen dataclasses so this round-trips without manual overrides.
        return base

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> AdminConsoleConfig:
        """Rehydrate a full admin config from a JSON-compatible payload."""
        servicenow_data = payload.get("servicenow")
        jira_data = payload.get("jira")
        github_data = payload.get("github")
        langfuse_data = payload.get("langfuse")
        servicenow = ServiceNowConnectionConfig.from_dict(servicenow_data) if servicenow_data else None
        jira = JiraConnectionConfig.from_dict(jira_data) if jira_data else None
        github = GitHubConnectionConfig.from_dict(github_data) if github_data else None
        langfuse = LangfuseConfig.from_dict(langfuse_data) if langfuse_data else None
        runner = RunnerConfig.from_dict(payload.get("runner") or {})
        validation = ValidationKeywordConfig.from_dict(payload.get("validation") or {})
        runtime = RuntimeExperienceConfig.from_dict(payload.get("runtime") or {})
        workflow_blueprint = WorkflowBlueprintConfig.from_dict(payload.get("workflow_blueprint") or {})
        channels = [
            NotificationChannelConfig.from_dict(channel_data)
            for channel_data in payload.get("notification_channels", [])
        ]
        workflow_blueprints = [
            NamedWorkflowBlueprint.from_dict(nb)
            for nb in (payload.get("workflow_blueprints") or [])
        ]
        return cls(
            config_id=str(payload["config_id"]),
            config_name=str(payload["config_name"]),
            is_active=bool(payload.get("is_active", True)),
            servicenow=servicenow,
            jira=jira,
            github=github,
            langfuse=langfuse,
            runner=runner,
            validation=validation,
            runtime=runtime,
            workflow_blueprint=workflow_blueprint,
            notification_channels=channels,
            custom_templates=list(payload.get("custom_templates") or []),
            servicenow_close=ServiceNowCloseConfig.from_dict(payload.get("servicenow_close") or {}),
            dod=DodConfig.from_dict(payload.get("dod") or {}),
            pipeline_error=PipelineErrorConfig.from_dict(payload.get("pipeline_error") or {}),
            workflow_blueprints=workflow_blueprints,
        )


# ── Workflow template gallery models ──────────────────────────────────────────
# A workflow template is a pre-built, one-click configuration shown in the Template
# Gallery. It bundles the *structural* workflow settings (blueprint, validation,
# runner timing, runtime policy, build pipeline, production monitoring) but never
# carries credentials — secrets stay with the operator and are preserved on apply.


@dataclass(frozen=True)
class WorkflowTemplate:
    """A selectable, pre-built workflow configuration for the Template Gallery.

    The ``config`` dictionary holds JSON-friendly sub-config sections keyed by name
    (``workflow_blueprint``, ``validation``, ``runner``, ``runtime``,
    ``build_workflow_config``, ``production_workflow_config``). Sections are optional;
    only the sections present are overlaid onto the active configuration when applied.
    """

    template_id: str
    name: str
    category: str
    description: str
    icon: str
    config: dict[str, Any] = field(default_factory=dict)
    is_builtin: bool = True
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        """Serialize the template, including its config bundle, to JSON-friendly data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> WorkflowTemplate:
        """Rehydrate a workflow template from a JSON-compatible payload."""
        return cls(
            template_id=str(payload["template_id"]),
            name=str(payload["name"]),
            category=str(payload["category"]),
            description=str(payload["description"]),
            icon=str(payload["icon"]),
            config=dict(payload.get("config", {})),
            is_builtin=bool(payload.get("is_builtin", True)),
            created_at=str(payload.get("created_at", datetime.now(timezone.utc).isoformat())),
        )
