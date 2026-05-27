"""
Data models for the Python admin console control plane.

These models describe the configurable workflow rules, watchers, notification routes,
and stop-event records that sit on top of the POC runtime.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4


DEFAULT_WORKFLOW_NAME = "default"
DEFAULT_WORKFLOW_DESCRIPTION = "Default workflow configuration mirroring the current POC behavior."
DEFAULT_GAP_FALLBACK_QUESTION = (
    "What additional business context, edge cases, permissions, or workflow details are needed "
    "to make this request implementation-ready?"
)
DEFAULT_CHECKPOINT_DIRECTORY = ".hitl_checkpoints"
DEFAULT_STORAGE_FILE_NAME = "admin_console.sqlite3"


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
            validation_min_llm_words=20,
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
            runner_human_wait_timeout_seconds=300.0,
            runner_max_auto_resume_attempts=3,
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
            runner_human_wait_timeout_seconds=float(
                payload.get("runner_human_wait_timeout_seconds", 300.0)
            ),
            runner_max_auto_resume_attempts=int(payload.get("runner_max_auto_resume_attempts", 3)),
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
