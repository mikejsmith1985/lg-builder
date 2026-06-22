"""
Continuous live workflow runner for polling ServiceNow and creating Jira issues.
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import AsyncExitStack, closing
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
import os
import sqlite3
from typing import Any, Callable, Protocol
from uuid import uuid4

from admin_console_models import AdminConsoleConfig
from admin_console_notifications import (
    ConsoleNotifier,
    MultiChannelNotifier,
    NotifierFactory,
    PLATFORM_DISCORD,
    build_escalation_notifier_from_environment,
    build_escalation_question_block,
)
from admin_console_store import AdminConsoleStore
from runtime_ai_settings import (
    SUPPORTED_AI_PROVIDER_API_KEY_NAMES,
    apply_runtime_ai_environment_settings as _apply_runtime_ai_environment_settings,
)
from discord_identity import is_sim_hitl_mode
from sim_hitl_e2e import build_sim_hitl_poll_query
from agent_service import AgentServiceConfig, AgentType
from agent_services import GapAgentService, IntakeAgentService, JiraAgentService, ValidatorAgentService
from agent_registry import AGENT_ID_GAP, AGENT_ID_VALIDATOR
from agent_config_schema import effective_validation_config, effective_workflow_rule_set
from checkpoint_maintenance import resolve_retention_days, run_checkpoint_maintenance
from checkpointer_factory import build_checkpointer
from sla_enforcement import (
    enforce_pending_checkpoint_sla,
    escalate_pending_checkpoints,
    resolve_response_sla_total_minutes,
)
from discord_reply_bridge import build_discord_reply_bridge_from_environment, build_teams_reply_bridge_from_environment
from llm_text_client import build_text_llm_client_from_environment
from hitl_coordinator import HITLCoordinator
from integration_adapters import create_service_now_record_client
from langgraph_orchestrator import LangGraphWorkflowOrchestrator, WorkflowExecutionResult
from observability import WorkflowObservabilityTracer
from runtime_env_bootstrap import ensure_live_integration_environment
from schemas import BuildState, TicketState, WorkflowStatus
from servicenow_integration import ServiceNowOutboundIntegration
from workflow_triggers import WorkflowTrigger, run_trigger_cycle
from close_loop_trigger import SQLiteJiraSnowLinkRegistry, JiraDoneCloseTrigger
from trigger_heartbeat_store import TriggerHeartbeatStore
from workflow_step_catalog import WORKFLOW_STEP_SERVICENOW_CLOSE, WORKFLOW_STEP_DEFINITION_OF_DONE
from pipeline_telemetry import EVT_JIRA_ISSUE_CREATED, EVT_JIRA_SNOW_LINKED, EVT_INTAKE_COMPLETED, telemetry

logger = logging.getLogger(__name__)


def _notify_jira_created(outcome: "ContinuousRunnerTicketOutcome") -> None:
    """Post a one-way Discord notification when a Jira issue is created.

    Tells the developer where to find the ticket and what branch naming
    convention the GitHub PR auto-detection expects. This is purely informational
    — no HITL pause, no checkpoint. The workflow advances when the developer
    opens a PR with the Jira ID in the branch name.
    """
    webhook_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url or not outcome.jira_issue_id:
        return
    try:
        import requests as _requests
        jira_link = (
            f"[{outcome.jira_issue_id}]({outcome.jira_issue_url})"
            if outcome.jira_issue_url
            else outcome.jira_issue_id
        )
        message = (
            f"✅ **Jira issue created** — {jira_link}\n"
            f"Ticket: {outcome.ticket_identifier}\n"
            f"Open a PR with **`{outcome.jira_issue_id}`** in the branch name "
            f"and the workflow will auto-detect it."
        )
        _requests.post(
            webhook_url,
            json={"content": message, "username": "DBAI Workflow"},
            timeout=10.0,
        )
    except Exception as notify_error:
        logger.debug("Jira-created notification failed: %s", notify_error)


def _maybe_trigger_build_run(
    store: "AdminConsoleStore",
    outcome: "ContinuousRunnerTicketOutcome",
) -> None:
    """Handoff 1: Intake → Build.

    When the intake workflow successfully creates a Jira issue, auto-create a
    BuildState record in the store so build_workflow_runner picks it up on its
    next poll cycle.  Idempotent — if a build run already exists for this
    jira_issue_id the function is a no-op.
    """
    if not outcome.jira_issue_id:
        return
    try:
        existing = store.list_build_runs()
        if any(r.jira_issue_id == outcome.jira_issue_id for r in existing):
            return
        now_iso = datetime.now(timezone.utc).isoformat()
        run_id = f"build_run_{now_iso[:10].replace('-', '')}_{uuid4().hex[:8]}"
        build_state = BuildState(
            build_run_id=run_id,
            intake_ticket_id=outcome.ticket_identifier,
            jira_issue_id=outcome.jira_issue_id,
            jira_issue_url=outcome.jira_issue_url,
            workflow_status=WorkflowStatus.ASSIGNED,
            created_timestamp=now_iso,
            updated_timestamp=now_iso,
        )
        store.upsert_build_run(build_state)
        logger.info(
            "Intake→Build: created build run %s for jira_issue_id=%s ticket=%s",
            run_id,
            outcome.jira_issue_id,
            outcome.ticket_identifier,
        )
    except Exception as trigger_error:
        logger.warning(
            "Intake→Build trigger failed for jira_issue_id=%s: %s",
            outcome.jira_issue_id,
            trigger_error,
        )


def _is_external_dev_mode() -> bool:
    """When on, the pipeline STOPS at 'Jira issue created (Ready for Dev)' and does NOT auto-start the
    internal (SIM) build runner. A real developer — the autonomous Claude dev loop — picks the issue up
    from the board and does the work in real PRs/commits, deploying only where it matters.

    This strips the fake build / fake PR / fake deploy out of the live flow (the build_workflow_runner
    code is left dormant behind this flag, not deleted). Everything else the pipeline does is unchanged:
    intake → DoR → HITL (SimHITL) → create Jira → record the Jira↔SNow link → close the SNow incident
    when the Jira reaches Done (which the developer sets on merge/deploy).
    """
    return os.getenv("EXTERNAL_DEV_MODE", "").strip().lower() in ("1", "true", "yes")


DEFAULT_POLL_INTERVAL_SECONDS = 15.0
DEFAULT_POLL_TICKET_LIMIT = 10
DEFAULT_POLL_QUERY_FILTER = "active=true^ORDERBYDESCsys_created_on"
DEFAULT_CHECKPOINT_DIRECTORY = ".hitl_checkpoints"
HITL_CHECKPOINTS_DIRECTORY_ENV_NAME = "HITL_CHECKPOINTS_DIR"
# Optional Discord webhook for outbound HITL notifications. Lets the deployment post checkpoint
# questions to Discord on every cold start without a UI-configured channel — necessary because
# the cloud deployment uses an ephemeral database where UI-configured channels do not persist.
DISCORD_WEBHOOK_URL_ENV_NAME = "DISCORD_WEBHOOK_URL"
WORKFLOW_STATE_DATABASE_FILE_NAME = "workflow_state.sqlite3"
# Separate database file for the LangGraph-native checkpointer (durable workflow graph state),
# kept distinct from the custom workflow_state DB so the two persistence paths never collide
# while both run in parallel (belt-and-suspenders) during the state-management refactor.
LANGGRAPH_CHECKPOINT_DATABASE_FILE_NAME = "langgraph_checkpoints.sqlite3"
PROCESSED_TICKETS_TABLE_NAME = "processed_tickets"
ACTIVE_WORKFLOW_RUNS_TABLE_NAME = "active_workflow_runs"
DEFAULT_HUMAN_DECISION_WAIT_SECONDS = 0.0
MAX_AUTO_RESUME_ATTEMPTS = 0


def _build_external_resolution_refresh_callback(
    resolution_refresh_handlers: list[Callable[[str, str], bool]],
) -> Callable[[str, str], bool] | None:
    """Create one callback that runs all configured inbound-message refresh handlers."""
    if not resolution_refresh_handlers:
        return None

    def refresh_all_resolutions(checkpoint_directory: str, checkpoint_id: str) -> bool:
        did_any_handler_resolve = False
        for resolution_refresh_handler in resolution_refresh_handlers:
            try:
                did_any_handler_resolve = (
                    resolution_refresh_handler(checkpoint_directory, checkpoint_id) or did_any_handler_resolve
                )
            except Exception as refresh_error:
                logger.warning("Inbound response refresh failed for checkpoint %s: %s", checkpoint_id, refresh_error)
        return did_any_handler_resolve

    return refresh_all_resolutions


@dataclass(frozen=True)
class ContinuousRunnerTicketOutcome:
    """Summarize a single ticket outcome for concise operational logging."""

    ticket_identifier: str
    route_name: str
    jira_issue_id: str | None
    jira_issue_url: str | None


@dataclass(frozen=True)
class ActiveWorkflowRunRecord:
    """Describe one interrupted workflow that should be resumed after a restart."""

    ticket_identifier: str
    run_id: str
    checkpoint_id: str
    route_name: str
    updated_timestamp: str


class ProcessedTicketRegistry(Protocol):
    """Persist processed ticket identifiers so restarts do not recreate downstream work."""

    def was_ticket_processed(self, ticket_identifier: str) -> bool:
        """Return True when a ticket has already completed a runner-managed execution."""

    def mark_ticket_processed(self, ticket_identifier: str, route_name: str, jira_issue_id: str | None) -> None:
        """Persist a ticket outcome after the runner completes a full execution."""


class ActiveWorkflowRunRegistry(Protocol):
    """Persist interrupted workflow runs so the runner can resume after restarts."""

    def list_active_runs(self) -> list[ActiveWorkflowRunRecord]:
        """Return all active workflow runs that still need human review."""

    def upsert_active_run(
        self,
        ticket_identifier: str,
        run_id: str,
        checkpoint_id: str,
        route_name: str,
    ) -> None:
        """Persist or refresh one interrupted workflow run."""

    def delete_active_run(self, ticket_identifier: str) -> None:
        """Remove an active run after it completes or is discarded."""


class SQLiteProcessedTicketRegistry:
    """Store processed ticket identifiers in SQLite so runner restarts remain idempotent."""

    def __init__(self, database_path: str):
        self.database_path = database_path
        self._initialize_database()

    def _initialize_database(self) -> None:
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {PROCESSED_TICKETS_TABLE_NAME} (
                    ticket_identifier TEXT PRIMARY KEY,
                    route_name TEXT NOT NULL,
                    jira_issue_id TEXT,
                    processed_timestamp TEXT NOT NULL
                )
                """
            )
            database_connection.commit()

    def was_ticket_processed(self, ticket_identifier: str) -> bool:
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_row = database_connection.execute(
                f"SELECT 1 FROM {PROCESSED_TICKETS_TABLE_NAME} WHERE ticket_identifier = ?",
                (ticket_identifier,),
            ).fetchone()
        return selected_row is not None

    def mark_ticket_processed(self, ticket_identifier: str, route_name: str, jira_issue_id: str | None) -> None:
        processed_timestamp = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                f"""
                INSERT INTO {PROCESSED_TICKETS_TABLE_NAME} (ticket_identifier, route_name, jira_issue_id, processed_timestamp)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(ticket_identifier) DO UPDATE SET
                    route_name = excluded.route_name,
                    jira_issue_id = excluded.jira_issue_id,
                    processed_timestamp = excluded.processed_timestamp
                """,
                (ticket_identifier, route_name, jira_issue_id, processed_timestamp),
            )
            database_connection.commit()


class SQLiteActiveWorkflowRunRegistry:
    """Store interrupted workflow runs in SQLite so restarts can resume the same checkpoint."""

    def __init__(self, database_path: str):
        self.database_path = database_path
        self._initialize_database()

    def _initialize_database(self) -> None:
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {ACTIVE_WORKFLOW_RUNS_TABLE_NAME} (
                    ticket_identifier TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    checkpoint_id TEXT NOT NULL,
                    route_name TEXT NOT NULL,
                    updated_timestamp TEXT NOT NULL
                )
                """
            )
            database_connection.commit()

    def list_active_runs(self) -> list[ActiveWorkflowRunRecord]:
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            selected_rows = database_connection.execute(
                f"""
                SELECT ticket_identifier, run_id, checkpoint_id, route_name, updated_timestamp
                FROM {ACTIVE_WORKFLOW_RUNS_TABLE_NAME}
                ORDER BY updated_timestamp
                """
            ).fetchall()
        return [
            ActiveWorkflowRunRecord(
                ticket_identifier=selected_row[0],
                run_id=selected_row[1],
                checkpoint_id=selected_row[2],
                route_name=selected_row[3],
                updated_timestamp=selected_row[4],
            )
            for selected_row in selected_rows
        ]

    def upsert_active_run(self, ticket_identifier: str, run_id: str, checkpoint_id: str, route_name: str) -> None:
        updated_timestamp = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                f"""
                INSERT INTO {ACTIVE_WORKFLOW_RUNS_TABLE_NAME} (
                    ticket_identifier,
                    run_id,
                    checkpoint_id,
                    route_name,
                    updated_timestamp
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(ticket_identifier) DO UPDATE SET
                    run_id = excluded.run_id,
                    checkpoint_id = excluded.checkpoint_id,
                    route_name = excluded.route_name,
                    updated_timestamp = excluded.updated_timestamp
                """,
                (ticket_identifier, run_id, checkpoint_id, route_name, updated_timestamp),
            )
            database_connection.commit()

    def delete_active_run(self, ticket_identifier: str) -> None:
        with closing(sqlite3.connect(self.database_path)) as database_connection:
            database_connection.execute(
                f"DELETE FROM {ACTIVE_WORKFLOW_RUNS_TABLE_NAME} WHERE ticket_identifier = ?",
                (ticket_identifier,),
            )
            database_connection.commit()


def _apply_runtime_live_integration_environment_settings(active_config: AdminConsoleConfig | None) -> dict[str, bool]:
    """Apply ServiceNow/Jira runtime environment values from admin config when env vars are missing.

    This keeps explicit environment variables as the highest-priority source while allowing
    the runner to start from UI-saved integration settings in local/dev workflows.
    """
    environment_update_summary = {
        "was_jira_base_url_set_from_store": False,
        "was_jira_username_set_from_store": False,
        "was_jira_api_token_set_from_store": False,
        "was_jira_project_key_set_from_store": False,
        "was_service_now_url_set_from_store": False,
        "was_service_now_username_set_from_store": False,
        "was_service_now_password_set_from_store": False,
        "was_service_now_dev_admin_url_set_from_store": False,
        "was_service_now_dev_admin_username_set_from_store": False,
        "was_service_now_dev_admin_password_set_from_store": False,
    }
    if active_config is None:
        return environment_update_summary

    if active_config.jira is not None:
        jira_config = active_config.jira
        configured_jira_base_url = jira_config.base_url.strip()
        if configured_jira_base_url and not os.getenv("JIRA_BASE_URL"):
            os.environ["JIRA_BASE_URL"] = configured_jira_base_url
            environment_update_summary["was_jira_base_url_set_from_store"] = True

        configured_jira_username = jira_config.username.strip()
        if configured_jira_username and not os.getenv("JIRA_USERNAME"):
            os.environ["JIRA_USERNAME"] = configured_jira_username
            environment_update_summary["was_jira_username_set_from_store"] = True

        configured_jira_api_token = jira_config.api_token.strip()
        if configured_jira_api_token and not os.getenv("JIRA_API_TOKEN"):
            os.environ["JIRA_API_TOKEN"] = configured_jira_api_token
            environment_update_summary["was_jira_api_token_set_from_store"] = True

        # The admin console is the source of truth for WHICH Jira project receives issues, so the
        # configured project key always wins — overriding any stale JIRA_PROJECT_KEY env value (for
        # example a leftover team.env default like 'SDLC') that would otherwise route issues to a
        # wrong or non-existent project and fail issue creation with a 400. Base URL / credentials
        # above are only filled when missing, since those are deployment secrets, not routing config.
        configured_jira_project_key = jira_config.project_key.strip()
        if configured_jira_project_key:
            os.environ["JIRA_PROJECT_KEY"] = configured_jira_project_key
            environment_update_summary["was_jira_project_key_set_from_store"] = True

    if active_config.servicenow is not None:
        service_now_config = active_config.servicenow
        configured_service_now_url = service_now_config.instance_url.strip()
        if configured_service_now_url and not os.getenv("SERVICE_NOW_INSTANCE_URL"):
            os.environ["SERVICE_NOW_INSTANCE_URL"] = configured_service_now_url
            environment_update_summary["was_service_now_url_set_from_store"] = True
        if configured_service_now_url and not os.getenv("SNOW_DEV_ADMIN_URL"):
            os.environ["SNOW_DEV_ADMIN_URL"] = configured_service_now_url
            environment_update_summary["was_service_now_dev_admin_url_set_from_store"] = True

        configured_service_now_username = service_now_config.username.strip()
        if configured_service_now_username and not os.getenv("SERVICE_NOW_USERNAME"):
            os.environ["SERVICE_NOW_USERNAME"] = configured_service_now_username
            environment_update_summary["was_service_now_username_set_from_store"] = True
        if configured_service_now_username and not os.getenv("SNOW_DEV_ADMIN_USERNAME"):
            os.environ["SNOW_DEV_ADMIN_USERNAME"] = configured_service_now_username
            environment_update_summary["was_service_now_dev_admin_username_set_from_store"] = True

        configured_service_now_password = service_now_config.password.strip()
        if configured_service_now_password and not os.getenv("SERVICE_NOW_PASSWORD"):
            os.environ["SERVICE_NOW_PASSWORD"] = configured_service_now_password
            environment_update_summary["was_service_now_password_set_from_store"] = True
        if configured_service_now_password and not os.getenv("SNOW_DEV_ADMIN_PASSWORD"):
            os.environ["SNOW_DEV_ADMIN_PASSWORD"] = configured_service_now_password
            environment_update_summary["was_service_now_dev_admin_password_set_from_store"] = True

    return environment_update_summary


def _load_runner_config_from_store() -> tuple[float, float, int, bool, str | None, str | None]:
    """Load runtime parameters from the admin console store.

    Returns a tuple of (poll_interval_seconds, human_wait_timeout_seconds,
    max_auto_resume_attempts, is_auto_reject_enabled). Falls back to compiled
    defaults when no active config is found so the runner works out-of-the-box
    without a UI session.
    """
    try:
        active_config = AdminConsoleStore().get_active_config()
        if active_config and active_config.runner:
            _apply_runtime_live_integration_environment_settings(active_config)
            runner = active_config.runner
            applied_ai_provider, applied_credential_reference = _apply_runtime_ai_environment_settings(active_config)
            return (
                runner.poll_interval_seconds,
                runner.human_wait_timeout_seconds,
                runner.max_auto_resume_attempts,
                bool(active_config.runtime.conversation_policy.is_auto_reject_enabled),
                applied_ai_provider,
                applied_credential_reference,
            )
    except Exception as load_error:
        logger.warning(
            "Could not load runner config from admin store; using compiled defaults: %s",
            load_error,
        )
    return (
        DEFAULT_POLL_INTERVAL_SECONDS,
        DEFAULT_HUMAN_DECISION_WAIT_SECONDS,
        MAX_AUTO_RESUME_ATTEMPTS,
        True,
        None,
        None,
    )


def _build_discord_notifier_from_environment():
    """Build a Discord webhook notifier from DISCORD_WEBHOOK_URL, or None when it is unset.

    This is the cold-start fallback for the scale-to-zero deployment: its database is ephemeral,
    so a notification channel configured in the UI would not survive a restart. Supplying the
    webhook as an environment secret makes outbound HITL notifications work on every cold start.
    """
    discord_webhook_url = (os.getenv(DISCORD_WEBHOOK_URL_ENV_NAME) or "").strip()
    if not discord_webhook_url:
        return None
    return NotifierFactory.create_notifier(PLATFORM_DISCORD, discord_webhook_url)


def _build_hitl_notification_adapter(checkpoint_directory: str):
    """Load active notification channels from the admin store and return a fan-out adapter.

    Reads WorkflowNotificationRouteDefinition records from the admin console SQLite store
    and builds a MultiChannelNotifier so every active channel receives checkpoint alerts.

    Falls back to ConsoleNotifier when:
      - The store contains no enabled routes (common in dev environments)
      - The store file does not exist yet (first-run scenario)
      - Any unexpected error prevents store access

    The checkpoint_directory parameter is accepted to keep the call-site signature
    consistent with other builder functions in this module, even though the store
    path is resolved independently from the admin console defaults.
    """
    del checkpoint_directory  # reserved for future per-directory store isolation
    try:
        admin_store = AdminConsoleStore()

        # Collect pending checkpoint IDs from the DB so that the MultiChannelNotifier
        # can seed its cooldown dict on startup. Without this, a container restart
        # clears the in-memory cooldown and every pending checkpoint fires a duplicate
        # Discord notification on the first poll after the restart.
        # Wrapped in its own guard so a store that does not yet implement
        # list_pending_stop_events (e.g. an older schema) degrades gracefully.
        try:
            pending_checkpoint_ids = [
                str(stop_event.checkpoint_id)
                for stop_event in admin_store.list_pending_stop_events()
                if stop_event.checkpoint_id
            ]
        except Exception as seed_error:
            logger.debug("Could not load pending checkpoints for cooldown seeding: %s", seed_error)
            pending_checkpoint_ids = []

        active_config = admin_store.get_active_config()
        enabled_configured_channels = (
            [
                channel
                for channel in active_config.notification_channels
                if channel.is_enabled and channel.notify_on_stop
            ]
            if active_config is not None
            else []
        )
        if enabled_configured_channels:
            channel_notifiers = [
                NotifierFactory.create_notifier(channel.platform, channel.webhook_url)
                for channel in enabled_configured_channels
            ]
            logger.info(
                "Loaded %d HITL notification channel(s) from full config store.",
                len(channel_notifiers),
            )
            return MultiChannelNotifier(channel_notifiers, seeded_checkpoint_ids=pending_checkpoint_ids)

        # Backward-compatible fallback: older builds stored channel definitions as legacy routes.
        legacy_active_routes = [route for route in admin_store.list_notification_routes() if route.is_enabled]
        if not legacy_active_routes:
            environment_discord_notifier = _build_discord_notifier_from_environment()
            if environment_discord_notifier is not None:
                logger.info(
                    "No stored notification channels; using the Discord webhook from %s for HITL checkpoints.",
                    DISCORD_WEBHOOK_URL_ENV_NAME,
                )
                return environment_discord_notifier
            logger.info(
                "No active notification channels found in full config or legacy routes; using console output for HITL checkpoints."
            )
            return ConsoleNotifier()
        channel_notifiers = [
            NotifierFactory.create_notifier(route.channel_type, route.destination)
            for route in legacy_active_routes
        ]
        logger.info("Loaded %d HITL notification channel(s) from legacy routes.", len(channel_notifiers))
        return MultiChannelNotifier(channel_notifiers, seeded_checkpoint_ids=pending_checkpoint_ids)
    except Exception as store_load_error:
        logger.warning(
            "Failed to load notification channels from admin store; falling back to console output: %s",
            store_load_error,
        )
        return ConsoleNotifier()


def _create_live_service(
    agent_type: AgentType,
    service_name: str,
    dor_llm_prompt: str | None = None,
    gap_question_prompt: str | None = None,
    langfuse_client=None,
    workflow_rule_set=None,
):
    """Create a real integration service implementation for the selected agent type.

    ``workflow_rule_set`` carries the *effective* DoR criteria (global config + per-agent override)
    so an operator/assistant edit to the validator's or gap questioner's keyword lists, constraint
    rules, thresholds, or templates is honored at run time (FR-014), not just its prompt.
    """
    service_config = AgentServiceConfig(
        service_name=service_name,
        agent_type=agent_type,
        version="1.0.0",
        environment="development",
    )
    if agent_type == AgentType.INTAKE:
        return IntakeAgentService(service_config)
    if agent_type == AgentType.VALIDATOR:
        return ValidatorAgentService(
            service_config,
            workflow_rule_set=workflow_rule_set,
            dor_llm_prompt=dor_llm_prompt,
            langfuse_client=langfuse_client,
        )
    if agent_type == AgentType.GAP:
        return GapAgentService(
            service_config,
            workflow_rule_set=workflow_rule_set,
            gap_question_prompt=gap_question_prompt,
            langfuse_client=langfuse_client,
        )
    if agent_type == AgentType.JIRA:
        return JiraAgentService(service_config)
    raise ValueError(f"Unsupported agent type: {agent_type}")


def _refresh_runtime_ai_configuration(
    workflow_orchestrator: LangGraphWorkflowOrchestrator,
    previous_ai_signature: str | None,
    langfuse_client=None,
    reply_bridges: list | None = None,
) -> str | None:
    """Re-read the admin-configured AI model/key from the shared store and rebuild the LLM-backed
    analytical services — the Definition-of-Ready validator AND the gap-analysis questioner — when
    it changes, so a key entered in the console takes effect without a runner restart.

    The console API and this runner are separate processes that share only the SQLite store, so
    the runner cannot learn about a newly entered key through its own environment — it must
    re-read the store each cycle. BOTH the validator and the gap agent choose LLM-vs-template *at
    construction* (see GapAgentService.__init__ / ValidatorAgentService), so both must be rebuilt:
    rebuilding only the validator left the gap agent permanently on canned, ticket-agnostic
    clarification questions whenever the runner started before a key was configured. Rebuilding is
    cheap and only happens when the configured model/key actually changes. Returns the current
    signature for change detection.
    """
    active_config = AdminConsoleStore().get_active_config()
    _apply_runtime_ai_environment_settings(active_config)

    configured_model = os.getenv("MODEL_NAME", "")
    # Fingerprint the key (prefix + length) rather than storing the secret, just to detect change.
    configured_key = (
        os.getenv("ANTHROPIC_API_KEY")
        or os.getenv("OPENAI_API_KEY")
        or os.getenv("GEMINI_API_KEY")
        or ""
    )
    # Resolve the EFFECTIVE validator/gap config (global validation + per-agent override) so an
    # operator/assistant edit to the criteria — not just the model/key — triggers a rebuild and is
    # honored on the next run (FR-014). The override store is keyed by agent id.
    config_store = AdminConsoleStore()
    base_validation = active_config.validation if active_config else None
    base_rule_set = active_config.rule_set if active_config else None
    validator_override = config_store.get_agent_config_override(AGENT_ID_VALIDATOR)
    gap_override = config_store.get_agent_config_override(AGENT_ID_GAP)
    effective_validator_validation = effective_validation_config(base_validation, validator_override)
    effective_gap_validation = effective_validation_config(base_validation, gap_override)
    validator_rule_set = effective_workflow_rule_set(base_rule_set, effective_validator_validation)
    gap_rule_set = effective_workflow_rule_set(base_rule_set, effective_gap_validation)
    # Fold the effective criteria into the change signature so an edit rebuilds the services.
    config_fingerprint = str(hash((str(validator_rule_set), str(gap_rule_set))))
    current_ai_signature = (
        f"{configured_model}:{configured_key[:6]}:{len(configured_key)}:{config_fingerprint}"
    )

    if current_ai_signature != previous_ai_signature:
        dor_prompt = effective_validator_validation.dor_llm_prompt
        gap_prompt = effective_gap_validation.gap_question_prompt
        workflow_orchestrator.validator_service = _create_live_service(
            AgentType.VALIDATOR, "Validator Agent", dor_llm_prompt=dor_prompt,
            langfuse_client=langfuse_client, workflow_rule_set=validator_rule_set,
        )
        workflow_orchestrator.gap_service = _create_live_service(
            AgentType.GAP, "Gap Agent", gap_question_prompt=gap_prompt,
            langfuse_client=langfuse_client, workflow_rule_set=gap_rule_set,
        )
        # Refresh the reply bridges' LLM client too, so human-reply intent classification uses the
        # LIVE console model/key — not the snapshot captured when each bridge was built at startup
        # (which, on a cold start before startup_configure seeds the real model, is the default and
        # may be an invalid id). Without this a natural-language reply is read but never classified,
        # leaving the checkpoint pending. One shared client is fine — it holds no per-call state.
        if reply_bridges:
            refreshed_text_client = (
                build_text_llm_client_from_environment(langfuse_client=langfuse_client)
                if configured_key
                else None
            )
            for reply_bridge in reply_bridges:
                if reply_bridge is not None:
                    reply_bridge.llm_text_client = refreshed_text_client
        if configured_key:
            logger.info(
                "Applied runtime AI configuration to validator + gap agent (model=%s).",
                configured_model or "<none>",
            )
        else:
            # Loud, actionable signal: with no key the validator/gap agent run on deterministic
            # templates, which is exactly what makes the DoR question look "scripted". The key is
            # per-user — once the logged-in user enters it in the console it loads on the next cycle.
            logger.warning(
                "No LLM API key configured — Definition-of-Ready validation and gap-analysis "
                "questions are running on deterministic templates (questions will look canned). "
                "Enter your key in the console (the assistant / Runtime → AI) and it loads automatically."
            )
    return current_ai_signature


def _build_product_owner_response(gap_questions: list[str]) -> str:
    """Build a deterministic Product Owner response so interrupted workflows can resume automatically."""
    question_summary = "; ".join(gap_questions) if gap_questions else "No additional clarifications requested."
    return (
        "Acceptance criteria: 1) workflow response is observable; 2) failures retry within 5 minutes; "
        "3) stakeholder notifications are sent when escalation is required. "
        "System constraints: follow API rate limits and encryption controls. "
        f"Questions addressed: {question_summary}"
    )


# ── In-process SimHITL intake resolution ─────────────────────────────────────
# Build and production HITL gates already resolve IN-PROCESS via sim_hitl.py when the operator has
# the admin-console "Simulated HITL" toggle on. Intake (the waiting_po_input gate) historically
# relied on a separate Discord gateway bot posting a reply that a reply-bridge then classified —
# a fragile multi-hop chain that silently stalls the whole workflow when any hop fails. To make the
# chain robust, the runner answers intake gates in-process too: when SimHITL is on, it generates a
# genuine LLM Product-Owner answer to the actual clarifying questions and resumes the run directly,
# with no Discord round-trip. Bounded by a round cap so a pathological re-interrupt cannot loop.

# Checkpoint IDs are "{task_name}_{timestamp}"; intake PO-input gates start with this task name.
INTAKE_CHECKPOINT_PREFIX = "waiting_po_input"

# Safety net: how many times the in-process simulated PO will answer an intake gate for one ticket
# before it stops auto-driving (and the normal wait/auto-reject path takes over). The genuine answer
# leads with "Approved." so the orchestrator advances on the first round; this cap only guards against
# an unexpected re-interrupt loop.
DEFAULT_MAX_SIM_HITL_INTAKE_ROUNDS = 3

# The text LLM client used by the in-process simulated PO. Built once (lazily) and cached, because
# constructing it reads provider config and we answer many checkpoints over the process lifetime.
_sim_hitl_text_llm_client: Any = None
_sim_hitl_text_llm_client_built = False


def _get_sim_hitl_text_llm_client() -> Any:
    """Return the cached text LLM client for simulated PO answers, building it once on first use.

    Returns None (and logs a warning) when no client can be built — callers then fall back to the
    deterministic Product-Owner response so intake still proceeds without a live model.
    """
    global _sim_hitl_text_llm_client, _sim_hitl_text_llm_client_built
    if not _sim_hitl_text_llm_client_built:
        _sim_hitl_text_llm_client_built = True
        try:
            from llm_text_client import build_text_llm_client_from_environment

            _sim_hitl_text_llm_client = build_text_llm_client_from_environment()
        except Exception as client_build_error:
            logger.warning(
                "SimHITL intake: could not build LLM text client (%s); using deterministic PO answers.",
                client_build_error,
            )
            _sim_hitl_text_llm_client = None
    return _sim_hitl_text_llm_client


def _is_sim_hitl_intake_enabled() -> bool:
    """Return True when the admin-console 'Simulated HITL' toggle is on, read LIVE each call.

    Reading the toggle fresh (not at startup) lets an operator switch between simulated and real-human
    HITL from the console with no runner restart — the same authority the Discord SimHITL bot honours.
    Fails safe to False on any store/config error so a transient misread never auto-answers a gate a
    human meant to handle.
    """
    try:
        from admin_console_store import AdminConsoleStore
        from discord_hitl_bot import testbot_should_answer

        # testbot_should_answer = SimHITL on AND mode != 'escalation', so an in-process intake gate is
        # left UNanswered in escalation mode — letting the response SLA fire and the path escalate.
        return testbot_should_answer(AdminConsoleStore())
    except Exception:
        return False


def _generate_sim_hitl_intake_answer(ticket_state: TicketState) -> str:
    """Compose a genuine LLM Product-Owner answer to a ticket's gap questions (deterministic fallback).

    Mirrors the Discord SimHITL bot's PO persona so the simulated answer addresses the ACTUAL
    clarifying questions rather than a generic template. The reply leads with "Approved." so the
    orchestrator's explicit-approval bypass advances the ticket to Jira creation instead of
    re-validating and looping. Any model failure degrades to the deterministic Product-Owner
    response so intake still proceeds.
    """
    gap_questions = list(getattr(ticket_state, "po_questions", None) or [])
    deterministic_answer = _build_product_owner_response(gap_questions)
    llm_text_client = _get_sim_hitl_text_llm_client()
    if llm_text_client is None or not gap_questions:
        return f"Approved. {deterministic_answer}"

    try:
        from discord_hitl_bot import build_po_answer_prompt

        normalized_ticket_data = getattr(ticket_state, "normalized_data", None)
        ticket_title = (
            getattr(normalized_ticket_data, "title", "") if normalized_ticket_data else ""
        ) or getattr(ticket_state, "raw_title", "")
        ticket_description = (
            getattr(normalized_ticket_data, "description", "") if normalized_ticket_data else ""
        ) or getattr(ticket_state, "raw_description", "")
        ticket_context = f"Ticket: {ticket_title}\nDescription: {ticket_description}"
        po_answer_prompt = build_po_answer_prompt(ticket_context, gap_questions)
        generated_answer = (llm_text_client.generate_text(po_answer_prompt) or "").strip()
        if generated_answer:
            return f"Approved. {generated_answer}"
    except Exception as answer_generation_error:
        logger.warning(
            "SimHITL intake: LLM PO answer generation failed (%s); using deterministic fallback.",
            answer_generation_error,
        )
    return f"Approved. {deterministic_answer}"


def _resolve_sim_hitl_intake_stop_event(checkpoint_id: str | None) -> None:
    """Mark the admin-console stop event for a SimHITL-answered intake gate as resolved.

    Without this, the runner resumes the LangGraph run but the dashboard / review-queue /
    pipeline status (which read the ``workflow_stop_events`` table) keep showing the gate as
    "pending" forever, even though it was answered. Best-effort and fail-safe: a store error is
    logged, never raised, so it can't break the resume loop.
    """
    if not checkpoint_id:
        return
    try:
        from admin_console_store import AdminConsoleStore

        AdminConsoleStore().resolve_stop_event(checkpoint_id)
    except Exception as resolve_error:
        logger.warning("SimHITL intake: could not resolve stop event %s: %s", checkpoint_id, resolve_error)


def _maybe_sim_hitl_intake_answer(
    checkpoint_id: str | None,
    ticket_state: TicketState,
    rounds_used: int,
    max_rounds: int = DEFAULT_MAX_SIM_HITL_INTAKE_ROUNDS,
) -> str | None:
    """Return an in-process simulated PO answer for an intake gate, or None to skip.

    Skips (returns None) when the checkpoint is not an intake gate, the per-ticket round cap is
    reached, or SimHITL is toggled off — leaving the gate for the normal wait/human-review path.
    Isolated from the resume loop so it can be unit-tested and monkeypatched directly.
    """
    if not checkpoint_id or not checkpoint_id.startswith(INTAKE_CHECKPOINT_PREFIX):
        return None
    if rounds_used >= max_rounds:
        return None
    if not _is_sim_hitl_intake_enabled():
        return None
    return _generate_sim_hitl_intake_answer(ticket_state)


def _extract_ticket_identifier(raw_ticket_payload: dict[str, Any]) -> str | None:
    """Extract a stable ticket identifier from ServiceNow payload fields."""
    identifier_candidates = (
        raw_ticket_payload.get("number"),
        raw_ticket_payload.get("sys_id"),
    )
    for identifier_candidate in identifier_candidates:
        if identifier_candidate:
            return str(identifier_candidate)
    return None


def _create_progress_line(
    outcome: ContinuousRunnerTicketOutcome,
    was_auto_resumed: bool,
) -> str:
    """Create a compact progress line for terminal operators monitoring live traffic."""
    now_text = datetime.now(timezone.utc).strftime("%H:%M:%S")
    auto_resume_text = "auto_resumed=yes" if was_auto_resumed else "auto_resumed=no"
    return (
        f"[{now_text}] ticket={outcome.ticket_identifier} route={outcome.route_name} "
        f"jira_id={outcome.jira_issue_id or '-'} jira_url={outcome.jira_issue_url or '-'} {auto_resume_text}"
    )


def _create_pending_review_line(ticket_identifier: str, checkpoint_id: str | None, pending_reason: str) -> str:
    """Create a status line when a ticket remains pending human or system follow-up."""
    now_text = datetime.now(timezone.utc).strftime("%H:%M:%S")
    return (
        f"[{now_text}] ticket={ticket_identifier} route=waiting_po_input "
        f"checkpoint_id={checkpoint_id or '-'} status=pending reason={pending_reason}"
    )


def _create_runner_error_line(polling_error: Exception) -> str:
    """Create a visible error line when the top-level poll loop hits a transient failure."""
    now_text = datetime.now(timezone.utc).strftime("%H:%M:%S")
    return f"[{now_text}] ticket=- route=runner_error error={polling_error}"


def _load_escalation_question_block(checkpoint_directory: str, checkpoint_id: str) -> str:
    """Read a checkpoint file and build the escalation question block, or '' on any problem.

    Non-fatal by design: a missing/unreadable checkpoint or one with no ticket context simply
    yields an empty block, so the escalation alert degrades to the plain overdue notice.
    """
    checkpoint_path = os.path.join(checkpoint_directory, f"{checkpoint_id}.json")
    try:
        with open(checkpoint_path, "r", encoding="utf-8") as checkpoint_file:
            checkpoint_payload = json.load(checkpoint_file)
    except (OSError, json.JSONDecodeError):
        return ""
    try:
        return build_escalation_question_block(checkpoint_payload)
    except Exception:
        return ""


def resolve_checkpoint_directory(configured_checkpoint_directory: str | None = None) -> str:
    """Resolve the shared checkpoint directory for the runner and the HITL UI."""
    if configured_checkpoint_directory:
        return configured_checkpoint_directory
    return os.getenv(HITL_CHECKPOINTS_DIRECTORY_ENV_NAME, DEFAULT_CHECKPOINT_DIRECTORY)


def _load_checkpoint_payload(checkpoint_directory: str, checkpoint_id: str) -> dict[str, Any] | None:
    """Load one checkpoint payload written by the HITL coordinator and updated by the human-review surface (web admin console / Discord reply bridge)."""
    checkpoint_file_path = os.path.join(checkpoint_directory, f"{checkpoint_id}.json")
    if not os.path.exists(checkpoint_file_path):
        return None
    with open(checkpoint_file_path, "r", encoding="utf-8") as checkpoint_file_handle:
        return json.load(checkpoint_file_handle)


def _write_checkpoint_payload(checkpoint_directory: str, checkpoint_id: str, checkpoint_payload: dict[str, Any]) -> None:
    """Persist checkpoint payload updates so timeout/review decisions can resume deterministically."""
    checkpoint_file_path = os.path.join(checkpoint_directory, f"{checkpoint_id}.json")
    with open(checkpoint_file_path, "w", encoding="utf-8") as checkpoint_file_handle:
        json.dump(checkpoint_payload, checkpoint_file_handle, ensure_ascii=False, indent=2, sort_keys=True)


async def wait_for_checkpoint_resolution(
    checkpoint_directory: str,
    checkpoint_id: str,
    wait_timeout_seconds: float = DEFAULT_HUMAN_DECISION_WAIT_SECONDS,
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    external_resolution_refresh: Callable[[str, str], bool] | None = None,
) -> dict[str, Any] | None:
    """Wait for a human approval decision to be written back to the checkpoint file."""
    effective_poll_interval_seconds = max(0.1, poll_interval_seconds)
    is_wait_forever = wait_timeout_seconds <= 0
    elapsed_wait_seconds = 0.0

    while is_wait_forever or elapsed_wait_seconds <= wait_timeout_seconds:
        if external_resolution_refresh is not None:
            await asyncio.to_thread(external_resolution_refresh, checkpoint_directory, checkpoint_id)
        checkpoint_payload = _load_checkpoint_payload(checkpoint_directory, checkpoint_id)
        if checkpoint_payload is not None:
            checkpoint_status = checkpoint_payload.get("approval_status", "pending")
            if checkpoint_status in {"approved", "modified", "rejected"}:
                return checkpoint_payload
        await asyncio.sleep(effective_poll_interval_seconds)
        elapsed_wait_seconds += effective_poll_interval_seconds

    return None


def _create_execution_result_from_state(
    run_id: str,
    route_name: str,
    checkpoint_id: str,
    ticket_state: TicketState,
) -> WorkflowExecutionResult:
    """Rebuild a workflow result from persisted state so restart recovery can reuse one path."""
    return WorkflowExecutionResult(
        run_id=run_id,
        route_name=route_name,
        is_interrupted=True,
        checkpoint_id=checkpoint_id,
        ticket_state=ticket_state,
    )


def _build_resume_response_from_checkpoint(
    checkpoint_payload: dict[str, Any],
    gap_questions: list[str],
) -> str | None:
    """Convert a checkpoint approval payload into resume text for the orchestrator."""
    checkpoint_status = checkpoint_payload.get("approval_status", "pending")
    approval_notes = (checkpoint_payload.get("approval_notes") or "").strip()
    default_resume_response = _build_product_owner_response(gap_questions)

    if checkpoint_status == "rejected":
        return None

    # An explicit approval is a decision to proceed. The reply bridge strips the approval
    # keyword out of approval_notes, so re-attach a leading "Approved." marker here when the
    # checkpoint was approved — the orchestrator's explicit-approval bypass keys off that
    # leading phrase, and without it an approved ticket would be re-validated (and could loop).
    approval_prefix = "Approved. " if checkpoint_status == "approved" else ""

    if approval_notes:
        if "Questions addressed:" in approval_notes:
            return f"{approval_prefix}{approval_notes}"
        question_summary = "; ".join(gap_questions) if gap_questions else "No additional clarifications requested."
        return f"{approval_prefix}{approval_notes}\nQuestions addressed: {question_summary}"
    if approval_prefix:
        return f"{approval_prefix}{default_resume_response}"
    return default_resume_response


async def _resolve_interrupted_execution(
    ticket_identifier: str,
    initial_execution: Any,
    workflow_orchestrator: LangGraphWorkflowOrchestrator,
    auto_resume_not_ready: bool,
    checkpoint_directory: str | None,
    human_decision_wait_seconds: float,
    max_auto_resume_attempts: int = MAX_AUTO_RESUME_ATTEMPTS,
    is_auto_reject_enabled: bool = True,
    external_resolution_refresh: Callable[[str, str], bool] | None = None,
    active_workflow_run_registry: ActiveWorkflowRunRegistry | None = None,
) -> tuple[Any, bool, bool]:
    """Resolve repeated interruptions so follow-up checkpoints stay attached to the same ticket."""
    selected_execution = initial_execution
    was_auto_resumed = False
    auto_resume_attempt_count = 0
    sim_hitl_intake_rounds_used = 0

    while selected_execution.is_interrupted:
        # In-process SimHITL: when the operator has the admin-console "Simulated HITL" toggle on,
        # answer the intake (waiting_po_input) gate here with a genuine LLM Product-Owner reply and
        # resume directly — no dependency on the Discord gateway bot / reply-bridge chain. Resolving
        # intake the same way build/production already resolve keeps the whole workflow moving to
        # production reliably. Returns None (and we fall through to the normal path) when SimHITL is
        # off, the gate is not an intake gate, or the per-ticket round cap is reached.
        sim_hitl_intake_answer = _maybe_sim_hitl_intake_answer(
            checkpoint_id=selected_execution.checkpoint_id,
            ticket_state=selected_execution.ticket_state,
            rounds_used=sim_hitl_intake_rounds_used,
        )
        if sim_hitl_intake_answer is not None:
            sim_hitl_intake_rounds_used += 1
            answered_checkpoint_id = selected_execution.checkpoint_id
            print(
                f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] ticket={ticket_identifier} "
                f"route=waiting_po_input checkpoint_id={answered_checkpoint_id} "
                f"sim_hitl=auto_answered round={sim_hitl_intake_rounds_used}"
            )
            selected_execution = await workflow_orchestrator.resume_workflow(
                run_id=selected_execution.run_id,
                product_owner_response_text=sim_hitl_intake_answer,
            )
            # Mark the answered gate resolved so the dashboard/pipeline status stop showing it pending.
            _resolve_sim_hitl_intake_stop_event(answered_checkpoint_id)
            was_auto_resumed = True
            if active_workflow_run_registry is not None and selected_execution.is_interrupted and selected_execution.checkpoint_id:
                active_workflow_run_registry.upsert_active_run(
                    ticket_identifier=ticket_identifier,
                    run_id=selected_execution.run_id,
                    checkpoint_id=selected_execution.checkpoint_id,
                    route_name=selected_execution.route_name,
                )
            continue

        is_non_blocking_human_review_check = (
            not auto_resume_not_ready and human_decision_wait_seconds <= 0
        )
        if auto_resume_not_ready:
            if auto_resume_attempt_count >= max_auto_resume_attempts:
                print(
                    _create_pending_review_line(
                        ticket_identifier=ticket_identifier,
                        checkpoint_id=selected_execution.checkpoint_id,
                        pending_reason="auto_resume_limit_reached",
                    )
                )
                auto_resume_not_ready = False
            else:
                auto_resume_attempt_count += 1
                selected_execution = await workflow_orchestrator.resume_workflow(
                    run_id=selected_execution.run_id,
                    product_owner_response_text=_build_product_owner_response(selected_execution.ticket_state.po_questions),
                )
                was_auto_resumed = True
                continue

        if not selected_execution.checkpoint_id or not checkpoint_directory:
            print(
                _create_pending_review_line(
                    ticket_identifier=ticket_identifier,
                    checkpoint_id=selected_execution.checkpoint_id,
                    pending_reason="checkpoint_unavailable",
                )
            )
            return selected_execution, was_auto_resumed, False

        if active_workflow_run_registry is not None:
            active_workflow_run_registry.upsert_active_run(
                ticket_identifier=ticket_identifier,
                run_id=selected_execution.run_id,
                checkpoint_id=selected_execution.checkpoint_id,
                route_name=selected_execution.route_name,
            )

        effective_wait_timeout_seconds = 0.01 if is_non_blocking_human_review_check else human_decision_wait_seconds
        effective_poll_interval_seconds = (
            0.01
            if is_non_blocking_human_review_check
            else max(0.1, min(DEFAULT_POLL_INTERVAL_SECONDS, human_decision_wait_seconds))
        )
        resolved_checkpoint_payload = await wait_for_checkpoint_resolution(
            checkpoint_directory=checkpoint_directory,
            checkpoint_id=selected_execution.checkpoint_id,
            wait_timeout_seconds=effective_wait_timeout_seconds,
            poll_interval_seconds=effective_poll_interval_seconds,
            external_resolution_refresh=external_resolution_refresh,
        )
        if resolved_checkpoint_payload is None:
            if is_non_blocking_human_review_check:
                print(
                    _create_pending_review_line(
                        ticket_identifier=ticket_identifier,
                        checkpoint_id=selected_execution.checkpoint_id,
                        pending_reason="awaiting_human_review",
                    )
                )
                return selected_execution, was_auto_resumed, False
            if is_auto_reject_enabled:
                auto_reject_timestamp = datetime.now(timezone.utc).isoformat()
                resolved_checkpoint_payload = {
                    "approval_status": "rejected",
                    "approval_notes": (
                        "Auto-rejected by runtime after Product Owner response window elapsed without a decision."
                    ),
                    "approval_source": "runner_timeout",
                    "approval_responder_name": "workflow_runner",
                    "approval_updated_at": auto_reject_timestamp,
                    "po_response_timestamp": auto_reject_timestamp,
                    "conversation_status": "rejected",
                    "escalation_state": "timed_out",
                }
                if checkpoint_directory and selected_execution.checkpoint_id:
                    _write_checkpoint_payload(
                        checkpoint_directory=checkpoint_directory,
                        checkpoint_id=selected_execution.checkpoint_id,
                        checkpoint_payload=resolved_checkpoint_payload,
                    )
            else:
                print(
                    _create_pending_review_line(
                        ticket_identifier=ticket_identifier,
                        checkpoint_id=selected_execution.checkpoint_id,
                        pending_reason="human_decision_timeout",
                    )
                )
                return selected_execution, was_auto_resumed, False
        if resolved_checkpoint_payload is None:
            print(
                _create_pending_review_line(
                    ticket_identifier=ticket_identifier,
                    checkpoint_id=selected_execution.checkpoint_id,
                    pending_reason="human_decision_timeout",
                )
            )
            return selected_execution, was_auto_resumed, False

        resume_response_text = _build_resume_response_from_checkpoint(
            resolved_checkpoint_payload,
            selected_execution.ticket_state.po_questions,
        )
        if resume_response_text is None:
            print(
                _create_pending_review_line(
                    ticket_identifier=ticket_identifier,
                    checkpoint_id=selected_execution.checkpoint_id,
                    pending_reason="human_review_rejected",
                )
            )
            # Reflect the terminal rejection on the source ServiceNow ticket (comment + rejected
            # state) so it leaves the active poll instead of silently staying open.
            rejection_reason = (
                resolved_checkpoint_payload.get("approval_notes")
                or "Rejected without a Product Owner approval."
            )
            try:
                await workflow_orchestrator.writeback_auto_rejection(
                    selected_execution.ticket_state, rejection_reason
                )
            except Exception as writeback_error:
                logger.warning(
                    "ServiceNow auto-reject writeback failed for %s: %s",
                    ticket_identifier,
                    writeback_error,
                )
            if active_workflow_run_registry is not None:
                active_workflow_run_registry.delete_active_run(ticket_identifier)
            return selected_execution, was_auto_resumed, True

        selected_execution = await workflow_orchestrator.resume_workflow(
            run_id=selected_execution.run_id,
            product_owner_response_text=resume_response_text,
        )
        if active_workflow_run_registry is not None and selected_execution.is_interrupted and selected_execution.checkpoint_id:
            active_workflow_run_registry.upsert_active_run(
                ticket_identifier=ticket_identifier,
                run_id=selected_execution.run_id,
                checkpoint_id=selected_execution.checkpoint_id,
                route_name=selected_execution.route_name,
            )

    if active_workflow_run_registry is not None:
        active_workflow_run_registry.delete_active_run(ticket_identifier)
    return selected_execution, was_auto_resumed, True


def _record_ticket_completion(
    ticket_identifier: str,
    selected_execution: WorkflowExecutionResult,
    was_auto_resumed: bool,
    should_mark_ticket_processed: bool,
    processed_ticket_identifiers: set[str],
    processed_ticket_registry: ProcessedTicketRegistry | None,
    iteration_outcomes: list[ContinuousRunnerTicketOutcome],
) -> None:
    """Persist a successful ticket outcome and print the operational progress line."""
    if not should_mark_ticket_processed:
        return

    processed_ticket_identifiers.add(ticket_identifier)
    ticket_outcome = ContinuousRunnerTicketOutcome(
        ticket_identifier=ticket_identifier,
        route_name=selected_execution.route_name,
        jira_issue_id=selected_execution.ticket_state.jira_issue_id,
        jira_issue_url=selected_execution.ticket_state.jira_issue_url,
    )
    telemetry.emit(EVT_INTAKE_COMPLETED, {
        "ticket": ticket_identifier,
        "route": ticket_outcome.route_name,
        "jira_issue_key": ticket_outcome.jira_issue_id or "",
    })
    if processed_ticket_registry is not None:
        processed_ticket_registry.mark_ticket_processed(
            ticket_identifier=ticket_identifier,
            route_name=ticket_outcome.route_name,
            jira_issue_id=ticket_outcome.jira_issue_id,
        )
    iteration_outcomes.append(ticket_outcome)
    print(_create_progress_line(ticket_outcome, was_auto_resumed=was_auto_resumed))


async def run_single_poll_iteration(
    service_now_api_client: Any,
    workflow_orchestrator: LangGraphWorkflowOrchestrator,
    processed_ticket_identifiers: set[str],
    auto_resume_not_ready: bool,
    processed_ticket_registry: ProcessedTicketRegistry | None = None,
    active_workflow_run_registry: ActiveWorkflowRunRegistry | None = None,
    checkpoint_directory: str | None = None,
    poll_ticket_limit: int = DEFAULT_POLL_TICKET_LIMIT,
    poll_query_filter: str = DEFAULT_POLL_QUERY_FILTER,
    human_decision_wait_seconds: float = DEFAULT_HUMAN_DECISION_WAIT_SECONDS,
    max_auto_resume_attempts: int = MAX_AUTO_RESUME_ATTEMPTS,
    is_auto_reject_enabled: bool = True,
    external_resolution_refresh: Callable[[str, str], bool] | None = None,
    orchestrator_factory: Callable[[dict[str, Any]], LangGraphWorkflowOrchestrator] | None = None,
) -> list[ContinuousRunnerTicketOutcome]:
    """Run one polling iteration so tests and runtime loops share the same behavior."""
    iteration_outcomes: list[ContinuousRunnerTicketOutcome] = []
    active_ticket_identifiers: set[str] = set()

    if active_workflow_run_registry is not None:
        active_run_records = active_workflow_run_registry.list_active_runs()
        active_ticket_identifiers = {
            active_run_record.ticket_identifier
            for active_run_record in active_run_records
            if active_run_record.ticket_identifier
        }
        if active_run_records:
            active_run_record = active_run_records[0]
            # Resume the last interrupted run before polling for fresh tickets so the
            # workflow keeps its place after a restart instead of creating a duplicate run.
            if processed_ticket_registry and processed_ticket_registry.was_ticket_processed(active_run_record.ticket_identifier):
                processed_ticket_identifiers.add(active_run_record.ticket_identifier)
                active_workflow_run_registry.delete_active_run(active_run_record.ticket_identifier)
            else:
                # Read the suspended run's state from the LangGraph checkpointer (thread_id ==
                # run_id) so a restart resumes it natively instead of starting a duplicate run.
                recovery_thread_config = {"configurable": {"thread_id": active_run_record.run_id}}
                recovery_snapshot = await workflow_orchestrator.compiled_workflow_graph.aget_state(
                    recovery_thread_config
                )
                persisted_ticket_state = (
                    recovery_snapshot.values.get("ticket_state")
                    if recovery_snapshot is not None and recovery_snapshot.values
                    else None
                )
                if persisted_ticket_state is None:
                    logger.warning(
                        "Active workflow run %s for ticket %s has no persisted state; clearing stale registry entry.",
                        active_run_record.run_id,
                        active_run_record.ticket_identifier,
                    )
                    active_workflow_run_registry.delete_active_run(active_run_record.ticket_identifier)
                else:
                    persisted_execution = _create_execution_result_from_state(
                        run_id=active_run_record.run_id,
                        route_name=active_run_record.route_name,
                        checkpoint_id=active_run_record.checkpoint_id,
                        ticket_state=persisted_ticket_state,
                    )
                    selected_execution, was_auto_resumed, should_mark_ticket_processed = await _resolve_interrupted_execution(
                        ticket_identifier=active_run_record.ticket_identifier,
                        initial_execution=persisted_execution,
                        workflow_orchestrator=workflow_orchestrator,
                        auto_resume_not_ready=auto_resume_not_ready,
                        checkpoint_directory=checkpoint_directory,
                        human_decision_wait_seconds=human_decision_wait_seconds,
                        max_auto_resume_attempts=max_auto_resume_attempts,
                        is_auto_reject_enabled=is_auto_reject_enabled,
                        external_resolution_refresh=external_resolution_refresh,
                        active_workflow_run_registry=active_workflow_run_registry,
                    )
                    _record_ticket_completion(
                        ticket_identifier=active_run_record.ticket_identifier,
                        selected_execution=selected_execution,
                        was_auto_resumed=was_auto_resumed,
                        should_mark_ticket_processed=should_mark_ticket_processed,
                        processed_ticket_identifiers=processed_ticket_identifiers,
                        processed_ticket_registry=processed_ticket_registry,
                        iteration_outcomes=iteration_outcomes,
                    )

    # When intake is driven by the ServiceNow push webhook (INTAKE_TRIGGER_MODE=push), the runner
    # stops polling for NEW tickets — that eliminates the constant Table-API chatter and lets the
    # app scale to zero. The runner still resumes already-interrupted runs (above) and drives
    # build/production, so push-triggered runs are carried to completion during the cutover.
    recent_ticket_payloads = (
        []
        if os.getenv("INTAKE_TRIGGER_MODE", "poll").strip().lower() == "push"
        else service_now_api_client.fetch_recent_tickets(
            limit=poll_ticket_limit,
            query=poll_query_filter,
        )
    )

    for raw_ticket_payload in recent_ticket_payloads:
        ticket_identifier = _extract_ticket_identifier(raw_ticket_payload)
        if not ticket_identifier or ticket_identifier in processed_ticket_identifiers:
            continue
        if ticket_identifier in active_ticket_identifiers:
            continue
        if processed_ticket_registry and processed_ticket_registry.was_ticket_processed(ticket_identifier):
            processed_ticket_identifiers.add(ticket_identifier)
            continue

        try:
            _ticket_orchestrator = (
                orchestrator_factory(raw_ticket_payload)
                if orchestrator_factory is not None
                else workflow_orchestrator
            )
            initial_execution = await _ticket_orchestrator.run_workflow(
                ticket_identifier=ticket_identifier,
                intake_fetch_raw_data=True,
            )

            selected_execution = initial_execution
            was_auto_resumed = False
            should_mark_ticket_processed = True
            if initial_execution.is_interrupted:
                selected_execution, was_auto_resumed, should_mark_ticket_processed = await _resolve_interrupted_execution(
                    ticket_identifier=ticket_identifier,
                    initial_execution=initial_execution,
                    workflow_orchestrator=_ticket_orchestrator,
                    auto_resume_not_ready=auto_resume_not_ready,
                    checkpoint_directory=checkpoint_directory,
                    human_decision_wait_seconds=human_decision_wait_seconds,
                    max_auto_resume_attempts=max_auto_resume_attempts,
                    is_auto_reject_enabled=is_auto_reject_enabled,
                    external_resolution_refresh=external_resolution_refresh,
                    active_workflow_run_registry=active_workflow_run_registry,
                )

            _record_ticket_completion(
                ticket_identifier=ticket_identifier,
                selected_execution=selected_execution,
                was_auto_resumed=was_auto_resumed,
                should_mark_ticket_processed=should_mark_ticket_processed,
                processed_ticket_identifiers=processed_ticket_identifiers,
                processed_ticket_registry=processed_ticket_registry,
                iteration_outcomes=iteration_outcomes,
            )
        except Exception as processing_error:
            print(f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] ticket={ticket_identifier} route=error error={processing_error}")

    return iteration_outcomes


def _parse_arguments() -> argparse.Namespace:
    """Parse polling and auto-resume options for the continuous runner."""
    parser = argparse.ArgumentParser(description="Run continuous live polling and orchestration.")
    parser.add_argument(
        "--poll-interval-seconds",
        type=float,
        default=DEFAULT_POLL_INTERVAL_SECONDS,
        help="Seconds between ServiceNow polling cycles.",
    )
    parser.add_argument(
        "--auto-resume-not-ready",
        dest="auto_resume_not_ready",
        action="store_true",
        default=False,
        help="Explicit exception path: automatically resume interrupted workflows after generating Product Owner responses.",
    )
    parser.add_argument(
        "--no-auto-resume-not-ready",
        dest="auto_resume_not_ready",
        action="store_false",
        help="Keep interrupted workflows waiting for human response instead of auto-resuming.",
    )
    parser.add_argument(
        "--checkpoint-dir",
        type=str,
        default=None,
        help="Directory used for shared workflow checkpoints and HITL pause files.",
    )
    return parser.parse_args()


class IntakeServiceNowTrigger:
    """First-class trigger: poll every configured ServiceNow issue type for new tickets
    and run each through the intake workflow.

    Wraps the runner's existing per-issue-type poll + intake handoff exactly as it ran
    when it was inlined in the loop — same dedup, same orchestrator call, same Build/Jira
    handoffs — now behind the WorkflowTrigger contract so the runner can host it alongside
    other triggers (e.g. the Phase 3 Jira-reached-Done close trigger).
    """

    name = "servicenow_intake"

    def __init__(
        self,
        *,
        issue_type_poll_configs: list[tuple[str, str]],
        active_admin_console_config: "AdminConsoleConfig | None",
        service_now_api_client: Any,
        workflow_orchestrator: LangGraphWorkflowOrchestrator,
        processed_ticket_identifiers: set[str],
        auto_resume_not_ready: bool,
        processed_ticket_registry: Any,
        active_workflow_run_registry: Any,
        resolved_checkpoint_directory: str,
        poll_ticket_limit: int,
        human_decision_wait_seconds: float,
        max_auto_resume_attempts: int,
        is_auto_reject_enabled: bool,
        external_resolution_refresh: Any,
        execution_log_store: Any,
        jira_snow_link_registry: Any = None,
        orchestrator_factory: Callable[[dict[str, Any]], LangGraphWorkflowOrchestrator] | None = None,
    ) -> None:
        self._issue_type_poll_configs = issue_type_poll_configs
        self._orchestrator_factory = orchestrator_factory
        self._jira_snow_link_registry = jira_snow_link_registry
        self._active_admin_console_config = active_admin_console_config
        self._service_now_api_client = service_now_api_client
        self._workflow_orchestrator = workflow_orchestrator
        self._processed_ticket_identifiers = processed_ticket_identifiers
        self._auto_resume_not_ready = auto_resume_not_ready
        self._processed_ticket_registry = processed_ticket_registry
        self._active_workflow_run_registry = active_workflow_run_registry
        self._resolved_checkpoint_directory = resolved_checkpoint_directory
        self._poll_ticket_limit = poll_ticket_limit
        self._human_decision_wait_seconds = human_decision_wait_seconds
        self._max_auto_resume_attempts = max_auto_resume_attempts
        self._is_auto_reject_enabled = is_auto_reject_enabled
        self._external_resolution_refresh = external_resolution_refresh
        self._execution_log_store = execution_log_store

    def is_enabled(self) -> bool:
        return bool(self._issue_type_poll_configs)

    async def run_cycle(self) -> list["ContinuousRunnerTicketOutcome"]:
        # Poll ALL configured issue types each cycle.
        all_completed_outcomes: list[ContinuousRunnerTicketOutcome] = []
        for _issue_table, _issue_query in self._issue_type_poll_configs:
            # Create a per-issue-type REST client with the correct table name.
            # In MCP mode the table is passed via the query, not the client constructor,
            # so we fall back to the default shared client when not in REST mode.
            try:
                from intake_logic import ServiceNowApiClient as _SnowApiClient
                from integration_adapters import resolve_integration_mode as _resolve_mode, IntegrationMode as _IntMode
                if _resolve_mode() == _IntMode.REST:
                    _sn_credentials = (
                        self._active_admin_console_config.servicenow
                        if self._active_admin_console_config
                        else None
                    )
                    _issue_client = _SnowApiClient(
                        instance_url=_sn_credentials.instance_url if _sn_credentials else None,
                        username=_sn_credentials.username if _sn_credentials else None,
                        password=_sn_credentials.password if _sn_credentials else None,
                        table_name=_issue_table,
                    )
                else:
                    _issue_client = self._service_now_api_client
            except Exception:
                _issue_client = self._service_now_api_client
            issue_outcomes = await run_single_poll_iteration(
                service_now_api_client=_issue_client,
                workflow_orchestrator=self._workflow_orchestrator,
                processed_ticket_identifiers=self._processed_ticket_identifiers,
                auto_resume_not_ready=self._auto_resume_not_ready,
                processed_ticket_registry=self._processed_ticket_registry,
                active_workflow_run_registry=self._active_workflow_run_registry,
                checkpoint_directory=self._resolved_checkpoint_directory,
                poll_ticket_limit=self._poll_ticket_limit,
                poll_query_filter=_issue_query,
                human_decision_wait_seconds=self._human_decision_wait_seconds,
                max_auto_resume_attempts=self._max_auto_resume_attempts,
                is_auto_reject_enabled=self._is_auto_reject_enabled,
                external_resolution_refresh=self._external_resolution_refresh,
                orchestrator_factory=self._orchestrator_factory,
            )
            # Record the Jira->ServiceNow link for every issue created this poll so the
            # close-on-production trigger can later close the right ticket. Keyed by the
            # table being polled so the close targets the correct ServiceNow table.
            if self._jira_snow_link_registry is not None:
                for _outcome in issue_outcomes:
                    if _outcome.jira_issue_id:
                        telemetry.emit(EVT_JIRA_ISSUE_CREATED, {
                            "jira_issue_key": _outcome.jira_issue_id,
                            "snow_ticket": _outcome.ticket_identifier,
                        })
                        try:
                            self._jira_snow_link_registry.record_link(
                                jira_issue_key=_outcome.jira_issue_id,
                                snow_ticket_identifier=_outcome.ticket_identifier,
                                snow_table=_issue_table,
                            )
                            telemetry.emit(EVT_JIRA_SNOW_LINKED, {
                                "jira_issue_key": _outcome.jira_issue_id,
                                "snow_ticket": _outcome.ticket_identifier,
                                "snow_table": _issue_table,
                            })
                        except Exception as link_record_error:
                            logger.warning("Could not record Jira<->ServiceNow link: %s", link_record_error)
            all_completed_outcomes.extend(issue_outcomes)
        # Handoff 1: Intake → Build. In external-dev mode the pipeline STOPS here — it leaves the Jira
        # issue in Ready-for-Dev for the real developer (the autonomous Claude dev loop) and does NOT
        # spin up the internal SIM build. Otherwise (legacy) it auto-creates the build run.
        external_dev_mode = _is_external_dev_mode()
        for completed_outcome in all_completed_outcomes:
            if external_dev_mode:
                if completed_outcome.jira_issue_id:
                    logger.info(
                        "External dev mode: Jira %s left Ready-for-Dev for the developer (no internal build).",
                        completed_outcome.jira_issue_id,
                    )
            else:
                _maybe_trigger_build_run(self._execution_log_store, completed_outcome)
            _notify_jira_created(completed_outcome)
        return all_completed_outcomes


async def run_continuous_live_runner(
    poll_interval_seconds: float,
    auto_resume_not_ready: bool,
    checkpoint_directory: str | None = None,
) -> None:
    """Run continuous polling loop until interrupted by the operator.

    Runtime parameters (poll interval, HITL timeout, max retries) are loaded from
    the admin console store so they can be changed via the UI without restarting.
    CLI arguments override the store values when explicitly provided.
    """
    # Load runtime parameters from the admin store first so saved integration settings
    # can hydrate missing env vars before live integration readiness is evaluated.
    (
        store_poll_interval,
        store_human_timeout,
        store_max_retries,
        store_is_auto_reject_enabled,
        store_ai_provider,
        store_credential_reference,
    ) = (
        _load_runner_config_from_store()
    )
    runtime_summary = ensure_live_integration_environment()
    if not runtime_summary["can_use_live_integrations"]:
        mcp_mode_warning = runtime_summary.get("mcp_mode_warning")
        if mcp_mode_warning:
            raise ValueError(mcp_mode_warning)
        missing_runtime_items = ", ".join(runtime_summary["missing_required_runtime_items"])
        raise ValueError(f"Continuous runner requires live integrations. Missing: {missing_runtime_items}.")

    # CLI arg for poll interval wins if explicitly provided.
    effective_poll_interval = poll_interval_seconds if poll_interval_seconds != DEFAULT_POLL_INTERVAL_SECONDS else store_poll_interval
    effective_human_timeout = store_human_timeout
    effective_max_retries = store_max_retries
    effective_poll_ticket_limit = DEFAULT_POLL_TICKET_LIMIT
    effective_poll_query_filter = DEFAULT_POLL_QUERY_FILTER
    # List of (table_name, query_filter) tuples for multi-issue-type polling.
    # Falls back to a single default entry when no issue types are configured.
    effective_issue_type_poll_configs: list[tuple[str, str]] = []
    active_admin_console_config: AdminConsoleConfig | None = None
    try:
        active_admin_console_config = AdminConsoleStore().get_active_config()
        if active_admin_console_config is not None and active_admin_console_config.servicenow is not None:
            configured_ticket_limit = active_admin_console_config.servicenow.poll_ticket_limit
            effective_poll_ticket_limit = configured_ticket_limit if configured_ticket_limit > 0 else DEFAULT_POLL_TICKET_LIMIT
            # Build per-issue-type poll configs from the multi-type configuration.
            for issue_type in active_admin_console_config.servicenow.issue_types:
                q = issue_type.poll_query_filter.strip()
                effective_issue_type_poll_configs.append((
                    issue_type.table_name,
                    q if q else DEFAULT_POLL_QUERY_FILTER,
                ))
            # Legacy fallback: derive single query from first issue type if any.
            if effective_issue_type_poll_configs:
                effective_poll_query_filter = effective_issue_type_poll_configs[0][1]
    except Exception as load_error:
        logger.warning(
            "Could not load ServiceNow polling query settings from admin store; using defaults: %s",
            load_error,
        )

    # Default to a single "incident" entry when no issue types were configured.
    if not effective_issue_type_poll_configs:
        effective_issue_type_poll_configs = [("incident", effective_poll_query_filter)]

    # Test-data isolation: in SimHITL mode, restrict the poll to incidents this harness created
    # (tagged with the SIM_HITL_E2E correlation id) so ambient/foreign ServiceNow incidents can
    # never be picked up and answered with the fixed SimHITL persona reply.
    if is_sim_hitl_mode():
        scoped_poll_query_filter = build_sim_hitl_poll_query(effective_poll_query_filter, is_sim_hitl_mode=True)
        if scoped_poll_query_filter != effective_poll_query_filter:
            logger.info("SimHITL mode: scoping ServiceNow poll to test-tagged incidents (%s).", scoped_poll_query_filter)
        effective_poll_query_filter = scoped_poll_query_filter
        # Also scope every issue type's query in SimHITL mode.
        effective_issue_type_poll_configs = [
            (table, build_sim_hitl_poll_query(q, is_sim_hitl_mode=True))
            for table, q in effective_issue_type_poll_configs
        ]

    processed_ticket_identifiers: set[str] = set()
    resolved_checkpoint_directory = resolve_checkpoint_directory(checkpoint_directory)
    os.makedirs(resolved_checkpoint_directory, exist_ok=True)
    # Apply the console AI settings (MODEL_NAME + provider key) to os.environ BEFORE building the
    # reply bridges. Each bridge resolves its LLM client once via build_*_from_environment(); the
    # per-cycle refresh that normally sets these only runs later in the loop, so without this the
    # bridges would capture a None LLM client and could never classify a natural-language reply
    # (they'd silently leave the checkpoint pending). The key is the console/vault one — never baked in.
    _apply_runtime_ai_environment_settings(active_admin_console_config)
    discord_reply_bridge = build_discord_reply_bridge_from_environment()
    # Route 2 / Route 4: escalation bridge polls DISCORD_ESCALATION_CHANNEL_ID for
    # DBAI-BossBot (or human PO boss) replies when the primary SLA has expired.
    from discord_reply_bridge import build_escalation_discord_reply_bridge_from_environment
    discord_escalation_reply_bridge = build_escalation_discord_reply_bridge_from_environment()
    teams_reply_bridge = build_teams_reply_bridge_from_environment()
    external_resolution_refresh = _build_external_resolution_refresh_callback(
        [
            refresh_handler
            for refresh_handler in (
                discord_reply_bridge.refresh_checkpoint_resolution if discord_reply_bridge is not None else None,
                discord_escalation_reply_bridge.refresh_checkpoint_resolution if discord_escalation_reply_bridge is not None else None,
                teams_reply_bridge.refresh_checkpoint_resolution if teams_reply_bridge is not None else None,
            )
            if refresh_handler is not None
        ]
    )
    workflow_state_database_path = os.path.join(resolved_checkpoint_directory, WORKFLOW_STATE_DATABASE_FILE_NAME)
    processed_ticket_registry = SQLiteProcessedTicketRegistry(database_path=workflow_state_database_path)
    active_workflow_run_registry = SQLiteActiveWorkflowRunRegistry(database_path=workflow_state_database_path)
    jira_snow_link_registry = SQLiteJiraSnowLinkRegistry(database_path=workflow_state_database_path)
    trigger_heartbeat_store = TriggerHeartbeatStore(database_path=workflow_state_database_path)
    execution_log_store = AdminConsoleStore()
    # Build the observability tracer once so both the orchestrator and the LLM clients
    # share a single Langfuse client instance — avoids duplicate connections.
    shared_observability_tracer = WorkflowObservabilityTracer.from_environment()
    shared_langfuse_client = shared_observability_tracer.get_langfuse_client()

    # Register the GitHub write connector when the operator has configured a GitHub App, so
    # composable "Create/Writeback/Close → GitHub" action steps can run. Absent config => no
    # adapter, and the builder palette won't offer GitHub.
    from github_write_client import build_github_action_adapter
    from connector_action_adapters import ACTION_CONNECTOR_GITHUB

    github_action_adapter = build_github_action_adapter(
        active_admin_console_config.github if active_admin_console_config is not None else None
    )
    registered_connector_adapters = (
        {ACTION_CONNECTOR_GITHUB: github_action_adapter} if github_action_adapter is not None else {}
    )

    # LangGraph-native durable checkpointer — the single source of truth for intake workflow state.
    # Held open for the whole runner lifetime via an async exit stack (the saver owns a live
    # aiosqlite connection) and compiled into the intake graph so state persists per super-step
    # under thread_id == run_id, with native interrupt()/resume.
    runner_resource_stack = AsyncExitStack()
    langgraph_checkpoint_database_path = os.path.join(
        resolved_checkpoint_directory, LANGGRAPH_CHECKPOINT_DATABASE_FILE_NAME
    )
    workflow_checkpointer = await runner_resource_stack.enter_async_context(
        build_checkpointer(database_path=langgraph_checkpoint_database_path)
    )

    workflow_orchestrator = LangGraphWorkflowOrchestrator(
        intake_service=_create_live_service(AgentType.INTAKE, "Intake Agent"),
        validator_service=_create_live_service(AgentType.VALIDATOR, "Validator Agent", langfuse_client=shared_langfuse_client),
        gap_service=_create_live_service(AgentType.GAP, "Gap Agent", langfuse_client=shared_langfuse_client),
        jira_service=_create_live_service(AgentType.JIRA, "Jira Agent"),
        observability_tracer=shared_observability_tracer,
        workflow_checkpointer=workflow_checkpointer,
        hitl_coordinator=HITLCoordinator(
            checkpoint_directory=resolved_checkpoint_directory,
            notification_adapter=_build_hitl_notification_adapter(resolved_checkpoint_directory),
            admin_console_store=AdminConsoleStore(),
        ),
        servicenow_outbound=ServiceNowOutboundIntegration(),
        workflow_blueprint=(
            active_admin_console_config.workflow_blueprint
            if active_admin_console_config is not None
            else None
        ),
        admin_console_store=execution_log_store,
        connector_action_adapters=registered_connector_adapters,
        error_config=(
            active_admin_console_config.pipeline_error if active_admin_console_config else None
        ),
    )
    # Log Langfuse status here — logging handlers are now registered via agent service init.
    if shared_langfuse_client is not None:
        logger.info("Langfuse generation tracing active — LLM call spans will be linked to workflow traces.")

    # Multi-workflow routing: build a per-ticket orchestrator factory when named blueprints are
    # configured. Each distinct blueprint gets its own compiled LangGraph; orchestrators are cached
    # by blueprint_id so we don't recompile on every poll cycle. The default blueprint uses the
    # already-built workflow_orchestrator above.
    _named_blueprints = (
        active_admin_console_config.workflow_blueprints
        if active_admin_console_config is not None
        else []
    )
    _fallback_blueprint = (
        active_admin_console_config.workflow_blueprint
        if active_admin_console_config is not None
        else None
    )
    _blueprint_orchestrator_cache: dict[str, LangGraphWorkflowOrchestrator] = {}

    def _make_blueprint_orchestrator(blueprint: Any) -> LangGraphWorkflowOrchestrator:
        return LangGraphWorkflowOrchestrator(
            intake_service=_create_live_service(AgentType.INTAKE, "Intake Agent"),
            validator_service=_create_live_service(AgentType.VALIDATOR, "Validator Agent", langfuse_client=shared_langfuse_client),
            gap_service=_create_live_service(AgentType.GAP, "Gap Agent", langfuse_client=shared_langfuse_client),
            jira_service=_create_live_service(AgentType.JIRA, "Jira Agent"),
            observability_tracer=shared_observability_tracer,
            workflow_checkpointer=workflow_checkpointer,
            hitl_coordinator=HITLCoordinator(
                checkpoint_directory=resolved_checkpoint_directory,
                notification_adapter=_build_hitl_notification_adapter(resolved_checkpoint_directory),
                admin_console_store=AdminConsoleStore(),
            ),
            servicenow_outbound=ServiceNowOutboundIntegration(),
            workflow_blueprint=blueprint,
            admin_console_store=execution_log_store,
            connector_action_adapters=registered_connector_adapters,
            error_config=(
                active_admin_console_config.pipeline_error if active_admin_console_config else None
            ),
        )

    def _orchestrator_factory(raw_ticket_payload: dict[str, Any]) -> LangGraphWorkflowOrchestrator:
        if not _named_blueprints:
            return workflow_orchestrator
        from workflow_router import resolve_blueprint_for_ticket as _resolve_blueprint
        blueprint, display_name, blueprint_id = _resolve_blueprint(
            ticket_payload=raw_ticket_payload,
            named_blueprints=_named_blueprints,
            fallback_blueprint=_fallback_blueprint,
        )
        if blueprint_id == "default":
            return workflow_orchestrator
        if blueprint_id not in _blueprint_orchestrator_cache:
            logger.info("Building orchestrator for named blueprint '%s' (%s).", display_name, blueprint_id)
            _blueprint_orchestrator_cache[blueprint_id] = _make_blueprint_orchestrator(blueprint)
        return _blueprint_orchestrator_cache[blueprint_id]

    if _named_blueprints:
        logger.info(
            "Multi-workflow routing active — %d named blueprint(s) configured.",
            len(_named_blueprints),
        )

    service_now_api_client = create_service_now_record_client()

    # First-class triggers the runner hosts this session. Today there is one — the
    # ServiceNow intake poll — but the loop drives them uniformly, so Phase 3's
    # Jira-reached-Done close trigger slots in here without touching the loop.
    configured_triggers: list[WorkflowTrigger] = [
        IntakeServiceNowTrigger(
            issue_type_poll_configs=effective_issue_type_poll_configs,
            active_admin_console_config=active_admin_console_config,
            service_now_api_client=service_now_api_client,
            workflow_orchestrator=workflow_orchestrator,
            processed_ticket_identifiers=processed_ticket_identifiers,
            auto_resume_not_ready=auto_resume_not_ready,
            processed_ticket_registry=processed_ticket_registry,
            active_workflow_run_registry=active_workflow_run_registry,
            resolved_checkpoint_directory=resolved_checkpoint_directory,
            poll_ticket_limit=effective_poll_ticket_limit,
            human_decision_wait_seconds=effective_human_timeout,
            max_auto_resume_attempts=effective_max_retries,
            is_auto_reject_enabled=store_is_auto_reject_enabled,
            external_resolution_refresh=external_resolution_refresh,
            execution_log_store=execution_log_store,
            jira_snow_link_registry=jira_snow_link_registry,
            orchestrator_factory=_orchestrator_factory if _named_blueprints else None,
        ),
    ]

    # Close-the-loop: when the workflow includes the deferred "Close ServiceNow Ticket"
    # step, host a second trigger that closes each originating ServiceNow ticket once its
    # Jira issue reaches a configured done status. Absent the step, no close trigger runs.
    _blueprint_step_ids = (
        list(active_admin_console_config.workflow_blueprint.pipeline_steps)
        if active_admin_console_config is not None and active_admin_console_config.workflow_blueprint is not None
        else []
    )
    _close_step_present = WORKFLOW_STEP_SERVICENOW_CLOSE in _blueprint_step_ids
    _dod_step_present = WORKFLOW_STEP_DEFINITION_OF_DONE in _blueprint_step_ids
    _jira_cfg = active_admin_console_config.jira if active_admin_console_config else None
    _snow_cfg = active_admin_console_config.servicenow if active_admin_console_config else None
    from admin_console_models import ServiceNowCloseConfig as _ServiceNowCloseConfig
    _close_cfg = (
        active_admin_console_config.servicenow_close if active_admin_console_config else None
    )
    _dod_cfg = (
        active_admin_console_config.dod if active_admin_console_config else None
    )
    # Build a DoD validator when the definition_of_done step is in the blueprint.
    _dod_validator = None
    if _dod_step_present and _dod_cfg is not None:
        from dod_validator_logic import DefinitionOfDoneValidator
        from integration_adapters import IntegrationMode, JiraIntegrationAdapter, resolve_integration_mode
        _dod_jira_client = None
        if _jira_cfg is not None:
            try:
                if resolve_integration_mode() == IntegrationMode.REST:
                    from jira_integration import JiraApiClient as _JiraApiClient
                    _raw = _JiraApiClient(
                        base_url=_jira_cfg.base_url,
                        username=_jira_cfg.username,
                        api_token=_jira_cfg.api_token,
                    )
                    _dod_jira_client = JiraIntegrationAdapter.create(api_client=_raw)
                else:
                    _dod_jira_client = JiraIntegrationAdapter.create()
            except Exception:
                pass
        _github_cfg = active_admin_console_config.github if active_admin_console_config else None
        _github_token = getattr(_github_cfg, "token", None) if _github_cfg else None
        _dod_validator = DefinitionOfDoneValidator(
            dod_config=_dod_cfg,
            jira_client=_dod_jira_client,
            github_token=_github_token,
            llm_client=None,  # wired later via _refresh_runtime_ai_configuration if needed
        )
        logger.info("Definition of Done validator active — close-the-loop will gate on DoD checks.")
    # ALWAYS host the close trigger (it self-gates via is_enabled() reading the LIVE config each
    # cycle). Appending unconditionally — even when the startup config was None/raced — means a
    # cold start can never permanently drop the trigger; once the close-step blueprint is seeded the
    # trigger picks it up on its next cycle. Fall back to default close settings until live config loads.
    configured_triggers.append(
        JiraDoneCloseTrigger(
            link_registry=jira_snow_link_registry,
            close_config=_close_cfg if _close_cfg is not None else _ServiceNowCloseConfig(),
            is_step_present=_close_step_present,
            jira_base_url=_jira_cfg.base_url if _jira_cfg else None,
            jira_username=_jira_cfg.username if _jira_cfg else None,
            jira_api_token=_jira_cfg.api_token if _jira_cfg else None,
            snow_instance_url=_snow_cfg.instance_url if _snow_cfg else None,
            snow_username=_snow_cfg.username if _snow_cfg else None,
            snow_password=_snow_cfg.password if _snow_cfg else None,
            # Read live config each cycle so a cold-start race (runner reads config before
            # startup_configure seeds the close-step blueprint) can't permanently disable closes.
            store=execution_log_store,
            dod_validator=_dod_validator,
        )
    )
    if _close_step_present:
        logger.info("Close-the-loop trigger active — will close ServiceNow tickets when their Jira issues reach a done status.")

    # Jira<->ServiceNow status sync: keep the two records cross-referenced and the incident narrated
    # (Jira Key field + reciprocal web link at creation; a progress comment on each Jira status change)
    # so neither goes stale during a long build. Closure stays the close-the-loop trigger's job.
    #
    # Resolve creds from the admin-store config OR the environment: Jira issue creation and the
    # ServiceNow push both run off env vars, so the store's `jira`/`servicenow` config sections are
    # frequently None even when the integrations work — gating the trigger on those being non-None
    # silently disabled it. Build whenever the essentials resolve from EITHER source; log loudly if not.
    def _config_or_environment_value(config_value: Optional[str], *environment_variable_names: str) -> Optional[str]:
        if config_value:
            return config_value
        for environment_variable_name in environment_variable_names:
            resolved = os.getenv(environment_variable_name)
            if resolved:
                return resolved
        return None

    _sync_jira_base_url = _config_or_environment_value(_jira_cfg.base_url if _jira_cfg else None, "JIRA_BASE_URL")
    _sync_jira_username = _config_or_environment_value(_jira_cfg.username if _jira_cfg else None, "JIRA_USERNAME", "JIRA_EMAIL")
    _sync_jira_api_token = _config_or_environment_value(_jira_cfg.api_token if _jira_cfg else None, "JIRA_API_TOKEN")
    _sync_snow_instance_url = _config_or_environment_value(_snow_cfg.instance_url if _snow_cfg else None, "SERVICE_NOW_INSTANCE_URL")
    _sync_snow_username = _config_or_environment_value(_snow_cfg.username if _snow_cfg else None, "SERVICE_NOW_USERNAME")
    _sync_snow_password = _config_or_environment_value(_snow_cfg.password if _snow_cfg else None, "SERVICE_NOW_PASSWORD")

    _can_run_sync = bool(_sync_snow_instance_url and _sync_jira_base_url and _sync_snow_username and _sync_jira_api_token)
    if _can_run_sync:
        from jira_snow_sync import JiraSnowSyncTrigger

        configured_triggers.append(
            JiraSnowSyncTrigger(
                link_registry=jira_snow_link_registry,
                jira_base_url=_sync_jira_base_url,
                jira_username=_sync_jira_username,
                jira_api_token=_sync_jira_api_token,
                snow_instance_url=_sync_snow_instance_url,
                snow_username=_sync_snow_username,
                snow_password=_sync_snow_password,
            )
        )
        logger.info(
            "Jira<->ServiceNow sync trigger active (jira_base=%s, snow=%s) — Jira Key + comments will be kept in sync.",
            _sync_jira_base_url, _sync_snow_instance_url,
        )
    else:
        logger.warning(
            "Jira<->ServiceNow sync trigger NOT active — missing creds (snow_url=%s jira_base=%s snow_user=%s jira_token=%s).",
            bool(_sync_snow_instance_url), bool(_sync_jira_base_url), bool(_sync_snow_username), bool(_sync_jira_api_token),
        )

    # Production monitoring watcher: the SDLC workflow now terminates at deploy, so ongoing
    # production health lives here as a standalone watcher. Each cycle it scans the monitoring
    # provider and, on a new defect, raises a ServiceNow incident — which re-enters the existing
    # intake -> SDLC workflow (Option A: a production defect is just another intake). Active only
    # when real monitoring is configured (App Insights app id) or SIMULATE_DEFECT is set for testing,
    # and only when ServiceNow is configured (somewhere to push the incident).
    _simulate_defect = os.getenv("SIMULATE_DEFECT", "").strip().lower() in ("1", "true", "yes")
    _production_cfg = execution_log_store.get_production_workflow_config()
    _monitoring_active = bool(_production_cfg.azure_app_insights_app_id) or _simulate_defect
    if _snow_cfg is not None and _monitoring_active:
        from monitoring_providers import create_monitoring_provider_from_config
        from production_monitoring_trigger import (
            ProductionMonitoringTrigger,
            SQLiteRaisedDefectRegistry,
        )

        configured_triggers.append(
            ProductionMonitoringTrigger(
                monitoring_provider=create_monitoring_provider_from_config(_production_cfg),
                raised_defect_registry=SQLiteRaisedDefectRegistry(workflow_state_database_path),
                snow_instance_url=_snow_cfg.instance_url,
                snow_username=_snow_cfg.username,
                snow_password=_snow_cfg.password,
                is_active=True,
            )
        )
        logger.info(
            "Production monitoring watcher active — defects will be raised as ServiceNow incidents "
            "(provider=%s).",
            _production_cfg.monitoring_provider_type,
        )

    print(
        f"Continuous live runner started (poll_interval_seconds={effective_poll_interval}, "
        f"human_wait_timeout_seconds={effective_human_timeout}, "
        f"max_auto_resume_attempts={effective_max_retries}, "
        f"is_auto_reject_enabled={store_is_auto_reject_enabled}, "
        f"ai_provider={store_ai_provider or 'default_env'}, "
        f"credential_reference={store_credential_reference or 'none'}, "
        f"auto_resume_not_ready={auto_resume_not_ready}, checkpoint_directory={resolved_checkpoint_directory}). "
        "Press Ctrl+C to stop."
    )
    # Housekeeping config: purge resolved checkpoints/stop events older than the retention
    # window. Run roughly hourly regardless of poll speed (and once on startup) so terminal
    # items never accumulate, while pending human reviews are always left untouched.
    maintenance_store = AdminConsoleStore()
    cleanup_retention_days = resolve_retention_days()
    maintenance_every_n_iterations = (
        max(1, int(3600 / effective_poll_interval)) if effective_poll_interval > 0 else 1
    )

    # Product Owner response-SLA rule (configured in the console's conversation policy):
    # auto-reject checkpoints left unanswered past response+escalation minutes so stale tickets
    # reach a terminal state and leave the poll instead of accumulating. Loaded at startup; the
    # scale-to-zero deployment re-reads it on each cold start, so console changes take effect then.
    sla_total_minutes = 0
    sla_response_minutes = 0
    sla_auto_reject_enabled = False
    if active_admin_console_config is not None and active_admin_console_config.runtime is not None:
        conversation_policy = active_admin_console_config.runtime.conversation_policy
        sla_response_minutes = conversation_policy.response_sla_minutes
        sla_total_minutes = resolve_response_sla_total_minutes(
            conversation_policy.response_sla_minutes,
            conversation_policy.escalation_sla_minutes,
        )
        sla_auto_reject_enabled = bool(conversation_policy.is_auto_reject_enabled)

    # Build the escalation notifier — used for tier-1 SLA alerts and auto-reject notices.
    # Falls back to a no-op ConsoleNotifier when no escalation webhook is configured so the
    # runner always has a valid object to call without defensive None checks in the loop.
    escalation_notifier = build_escalation_notifier_from_environment() or ConsoleNotifier()

    poll_iteration_index = 0
    # Tracks the last-applied AI model/key so we only rebuild the LLM services when it changes.
    ai_configuration_signature: str | None = None
    try:
        while True:
            # Re-read the SLA config from the store EACH cycle so console changes (response/escalation
            # SLA, auto-reject) take effect live with no restart. Previously these were read once at
            # startup, so changing the Response SLA in the UI never reached the running runner — and
            # the escalation path's SLA breach never fired at the configured (e.g. 1 min) threshold.
            try:
                _live_config = execution_log_store.get_active_config()
                if _live_config is not None and _live_config.runtime is not None:
                    _conversation_policy = _live_config.runtime.conversation_policy
                    sla_response_minutes = _conversation_policy.response_sla_minutes
                    sla_total_minutes = resolve_response_sla_total_minutes(
                        _conversation_policy.response_sla_minutes,
                        _conversation_policy.escalation_sla_minutes,
                    )
                    sla_auto_reject_enabled = bool(_conversation_policy.is_auto_reject_enabled)
            except Exception as sla_reload_error:
                logger.debug("Live SLA config re-read failed; keeping last values: %s", sla_reload_error)
            # Pick up an AI key/model the operator may have entered in the console this session.
            ai_configuration_signature = _refresh_runtime_ai_configuration(
                workflow_orchestrator, ai_configuration_signature, langfuse_client=shared_langfuse_client,
                reply_bridges=[discord_reply_bridge, discord_escalation_reply_bridge, teams_reply_bridge],
            )
            # Tier-1: escalate overdue checkpoints that haven't been notified yet.
            if sla_response_minutes > 0:
                try:
                    escalated_ids = escalate_pending_checkpoints(
                        checkpoint_directory=resolved_checkpoint_directory,
                        now=datetime.now(timezone.utc),
                        response_sla_minutes=sla_response_minutes,
                    )
                    for escalated_id in escalated_ids:
                        logger.info("SLA tier-1 escalation fired for checkpoint %s.", escalated_id)
                        # Mirror the escalation onto the admin-console stop event (DB) so the Pipeline /
                        # Review Queue show it as escalated, not plain pending (the sweep above only
                        # stamps the checkpoint file).
                        try:
                            execution_log_store.mark_stop_event_escalated(escalated_id)
                        except Exception as stop_mark_error:
                            logger.debug("Could not mark stop event escalated for %s: %s", escalated_id, stop_mark_error)
                        # Re-post the actual checkpoint question (ticket context + PO questions) into
                        # the escalation channel so a senior reviewer can resolve it by replying there,
                        # not just a pointer to the console. Falls back to the plain overdue notice when
                        # the checkpoint payload can't be read or carries no question context.
                        escalation_question_block = _load_escalation_question_block(
                            resolved_checkpoint_directory, escalated_id
                        )
                        try:
                            escalation_notifier.notify_checkpoint_escalated(
                                checkpoint_id=escalated_id,
                                ticket_id=escalated_id,
                                task_name="HITL Review",
                                elapsed_minutes=sla_response_minutes,
                                escalation_sla_minutes=max(0, sla_total_minutes - sla_response_minutes),
                                question_block=escalation_question_block,
                            )
                        except Exception as escalation_notify_error:
                            logger.warning("Escalation notification failed: %s", escalation_notify_error)
                except Exception as escalation_error:
                    logger.warning("Tier-1 SLA escalation sweep failed: %s", escalation_error)

            # Tier-2: enforce the response-SLA rule — auto-reject checkpoints unanswered past the window.
            if sla_auto_reject_enabled and sla_total_minutes > 0:
                def _on_sla_rejected(checkpoint_id: str, _payload: dict) -> None:
                    try:
                        escalation_notifier.notify_checkpoint_auto_rejected(
                            checkpoint_id=checkpoint_id,
                            ticket_id=checkpoint_id,
                            total_minutes=sla_total_minutes,
                        )
                    except Exception as notify_error:
                        logger.warning(
                            "Auto-reject notification failed for checkpoint %s: %s",
                            checkpoint_id,
                            notify_error,
                        )

                try:
                    enforce_pending_checkpoint_sla(
                        checkpoint_directory=resolved_checkpoint_directory,
                        now=datetime.now(timezone.utc),
                        total_sla_minutes=sla_total_minutes,
                        is_auto_reject_enabled=sla_auto_reject_enabled,
                        on_rejected=_on_sla_rejected,
                        # Grant a senior reviewer the full post-escalation window from when they were
                        # alerted, so the enriched escalation reply path isn't auto-rejected mid-reply.
                        escalation_window_minutes=max(0, sla_total_minutes - sla_response_minutes),
                    )
                except Exception as sla_enforcement_error:
                    logger.warning("Response-SLA enforcement failed: %s", sla_enforcement_error)
            if poll_iteration_index % maintenance_every_n_iterations == 0:
                try:
                    run_checkpoint_maintenance(
                        checkpoint_directory=resolved_checkpoint_directory,
                        store=maintenance_store,
                        now=datetime.now(timezone.utc),
                        retention_days=cleanup_retention_days,
                    )
                except Exception as maintenance_error:
                    logger.warning("Checkpoint maintenance failed: %s", maintenance_error)
            poll_iteration_index += 1
            try:
                # Run every configured trigger this cycle (each polls its own source and
                # handles its items; one failing is surfaced and skipped so it never stops
                # the others). The on_error callback preserves the operator-facing error line.
                # on_cycle_complete records a heartbeat per trigger so the health bar can show
                # green / amber (stale) / red (error) / grey (disabled) in the UI.
                await run_trigger_cycle(
                    configured_triggers,
                    on_error=lambda _name, error: print(_create_runner_error_line(error)),
                    on_cycle_complete=trigger_heartbeat_store.record_cycle,
                )
            except KeyboardInterrupt:
                raise
            except Exception as polling_error:
                print(_create_runner_error_line(polling_error))
            await asyncio.sleep(effective_poll_interval)
    except KeyboardInterrupt:
        print("Continuous live runner stopped gracefully.")
    finally:
        # Close the LangGraph checkpointer's database connection on shutdown.
        await runner_resource_stack.aclose()


if __name__ == "__main__":
    parsed_arguments = _parse_arguments()
    asyncio.run(
        run_continuous_live_runner(
            poll_interval_seconds=parsed_arguments.poll_interval_seconds,
            auto_resume_not_ready=parsed_arguments.auto_resume_not_ready,
            checkpoint_directory=parsed_arguments.checkpoint_dir,
        )
    )
