"""
Continuous runner for the AI-Augmented Production Verification & Monitoring Workflow.

Polls the admin console store for:
  1. Newly created production runs (empty audit_log — not yet started by orchestrator)
  2. Interrupted production runs with a pending HITL resume (resume_pending_context IS NOT NULL)

Gap fixes applied (vs original Phase 6 implementation):
  2. HITL notifications: HITLCoordinator wired with store-configured notification adapter.
  3. Observability: WorkflowObservabilityTracer created from environment for Langfuse.
  4. SLA enforcement: auto-rejects + escalates overdue HITL pauses each poll cycle.
  5. Jira credentials hydrated from store: env vars populated from admin-console DB.
  6. Checkpoint maintenance: purges stale checkpoint files roughly hourly.
  7. Config reload: re-reads ProductionWorkflowConfig each poll cycle and rebuilds
     the orchestrator when it changes so admin-console changes take effect without restart.

Note: Gap 1 (jira_content) does not apply to the production orchestrator —
ProductionWorkflowOrchestrator.run_workflow does not accept a jira_content argument.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from typing import Any, Optional

from admin_console_models import ProductionWorkflowConfig
from schemas import BuildState, WorkflowStatus
from build_production_discord_bridge import BuildProductionDiscordBridge, build_discord_bridge_from_environment
from uuid import uuid4
from admin_console_notifications import ConsoleNotifier
from admin_console_store import AdminConsoleStore
from build_agent_services import create_build_agent_service
from checkpoint_maintenance import resolve_retention_days, run_checkpoint_maintenance
from checkpointer_factory import build_checkpointer
from hitl_coordinator import HITLCoordinator
from langgraph.checkpoint.base import BaseCheckpointSaver
from monitoring_providers import create_monitoring_provider_from_config
from observability import WorkflowObservabilityTracer
from production_workflow_orchestrator import ProductionWorkflowOrchestrator
from sla_enforcement import (
    enforce_pending_checkpoint_sla,
    escalate_pending_checkpoints,
    resolve_response_sla_total_minutes,
)

logger = logging.getLogger(__name__)

DEFAULT_POLL_INTERVAL_SECONDS = 15.0
DEFAULT_CHECKPOINT_DIR = ".production_workflow_state"
CHECKPOINT_DIR_ENV_NAME = "PRODUCTION_WORKFLOW_CHECKPOINT_DIR"
# Dedicated SQLite file for the production graph's LangGraph-native checkpointer (durable workflow
# state), kept distinct from the intake/build checkpoint databases so each runner's persistence is
# independent.
LANGGRAPH_CHECKPOINT_DATABASE_FILE_NAME = "langgraph_production_checkpoints.sqlite3"

# ── Helpers ───────────────────────────────────────────────────────────────────


def _now_str() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S")


def _resolve_checkpoint_directory(configured: Optional[str] = None) -> str:
    if configured:
        return configured
    return os.getenv(CHECKPOINT_DIR_ENV_NAME, DEFAULT_CHECKPOINT_DIR)


def _apply_jira_credentials_from_store(store: AdminConsoleStore) -> None:
    """Gap 5 — hydrate Jira env vars from the admin-console store when not already set."""
    try:
        active_config = store.get_active_config()
        if active_config is None or active_config.jira is None:
            return
        jira_cfg = active_config.jira
        _set_env_if_missing("JIRA_BASE_URL", jira_cfg.base_url)
        _set_env_if_missing("JIRA_USERNAME", jira_cfg.username)
        _set_env_if_missing("JIRA_API_TOKEN", jira_cfg.api_token)
        # The admin console is authoritative for the Jira target project, so the configured key
        # overrides any stale JIRA_PROJECT_KEY env value (e.g. a leftover team.env default).
        if jira_cfg.project_key and jira_cfg.project_key.strip():
            os.environ["JIRA_PROJECT_KEY"] = jira_cfg.project_key.strip()
    except Exception as hydration_error:
        logger.warning("Could not hydrate Jira credentials from store: %s", hydration_error)


def _set_env_if_missing(key: str, value: str) -> None:
    if value and not os.getenv(key):
        os.environ[key] = value


def _build_hitl_notification_adapter(store: AdminConsoleStore, checkpoint_directory: str) -> Any:
    """Gap 2 — load active notification channels from the store and return a fan-out adapter."""
    try:
        active_config = store.get_active_config()
        enabled_channels = (
            [ch for ch in active_config.notification_channels if ch.is_enabled and ch.notify_on_stop]
            if active_config is not None
            else []
        )
        if enabled_channels:
            from admin_console_notifications import MultiChannelNotifier, NotifierFactory
            notifiers = [
                NotifierFactory.create_notifier(ch.platform, ch.webhook_url)
                for ch in enabled_channels
            ]
            logger.info("Production runner: loaded %d HITL notification channel(s).", len(notifiers))
            return MultiChannelNotifier(notifiers)
    except Exception as load_error:
        logger.warning("Could not load HITL notification channels: %s", load_error)
    return ConsoleNotifier()


def _build_jira_client() -> Optional[Any]:
    """Create the Jira adapter the orchestrator uses to close the issue on completion.

    A2 — without this the orchestrator's jira_client stays None and the
    "production complete → Done" transition never fires.  Returns None when Jira is
    unavailable so completion still proceeds (the transition is best-effort).
    """
    try:
        from integration_adapters import JiraIntegrationAdapter
        return JiraIntegrationAdapter.create()
    except Exception as adapter_error:
        logger.warning("Could not create Jira adapter (auto-close on complete disabled): %s", adapter_error)
        return None


# ── Defect → Intake feedback trigger ─────────────────────────────────────────


def _build_intake_trigger(store: AdminConsoleStore):
    """Handoff 3: Production defect → Intake.

    Returns an async callable that the ProductionWorkflowOrchestrator calls once
    per detected defect when defect_intake_auto_spawn=True.  Each call creates a
    new BuildState record (with assigned_developer=None) so build_workflow_runner
    picks it up and assigns a developer to investigate the defect.
    """
    async def _trigger(defect_signal: dict) -> str | None:
        try:
            defect_description = str(defect_signal.get("description", "Production defect"))
            defect_type = str(defect_signal.get("type", "error")).upper()
            now_iso = datetime.now(timezone.utc).isoformat()
            short_id = uuid4().hex[:8]
            run_id = f"build_run_defect_{now_iso[:10].replace('-', '')}_{short_id}"
            # Synthetic Jira-style ID so the build workflow has something to reference.
            jira_issue_id = f"DEFECT-{defect_type[:6]}-{short_id.upper()}"
            build_state = BuildState(
                build_run_id=run_id,
                intake_ticket_id=f"AUTO-DEFECT-{short_id.upper()}",
                jira_issue_id=jira_issue_id,
                jira_issue_url=None,
                workflow_status=WorkflowStatus.ASSIGNED,
                assigned_developer=None,
                created_timestamp=now_iso,
                updated_timestamp=now_iso,
            )
            store.upsert_build_run(build_state)
            logger.info(
                "Production→Intake: auto-spawned build run %s for defect: %.80s",
                run_id,
                defect_description,
            )
            return run_id
        except Exception as spawn_error:
            logger.warning("Production→Intake defect spawn failed: %s", spawn_error)
            return None

    return _trigger


# ── Orchestrator factory ──────────────────────────────────────────────────────


def build_production_orchestrator_from_store(
    store: AdminConsoleStore,
    checkpoint_dir: str,
    observability_tracer: Optional[Any] = None,
    workflow_checkpointer: Optional[BaseCheckpointSaver] = None,
) -> ProductionWorkflowOrchestrator:
    """Create a ProductionWorkflowOrchestrator backed by store-loaded configuration.

    Gap 2: wires HITLCoordinator with the store-configured notification adapter.
    Gap 3: accepts an observability_tracer for Langfuse tracing.

    The LangGraph-native ``workflow_checkpointer`` (durable workflow state) is created ONCE at
    runner startup and threaded in here, so the Gap-7 config-reload rebuild reuses the same saver
    rather than constructing a fresh one — which would orphan in-flight suspended runs.
    """
    production_config = store.get_production_workflow_config()
    build_config = store.get_build_workflow_config()

    hitl_coordinator = HITLCoordinator(
        checkpoint_directory=checkpoint_dir,
        notification_adapter=_build_hitl_notification_adapter(store, checkpoint_dir),
        admin_console_store=store,
    )

    monitoring_provider = create_monitoring_provider_from_config(production_config)
    production_verify_service = create_build_agent_service(
        agent_role="production_verify",
        build_config=build_config,
        production_config=production_config,
    )
    monitoring_scan_service = create_build_agent_service(
        agent_role="monitoring_scan",
        build_config=build_config,
        production_config=production_config,
        monitoring_provider=monitoring_provider,
    )

    return ProductionWorkflowOrchestrator(
        production_verify_service=production_verify_service,
        monitoring_scan_service=monitoring_scan_service,
        hitl_coordinator=hitl_coordinator,
        admin_console_store=store,
        observability_tracer=observability_tracer,
        production_config=production_config,
        # A2: lets the orchestrator transition the Jira issue to Done when the
        # production run completes with clean monitoring.
        jira_client=_build_jira_client(),
        # Handoff 3: Production defect → Intake.  When defect_intake_auto_spawn=True
        # and defects are detected, the orchestrator calls this once per defect to
        # create a new build run for investigation.
        intake_workflow_trigger=_build_intake_trigger(store),
        workflow_checkpointer=workflow_checkpointer,
    )


# ── Single poll iteration ─────────────────────────────────────────────────────


async def run_single_production_poll(
    store: AdminConsoleStore,
    orchestrator: ProductionWorkflowOrchestrator,
) -> dict[str, int]:
    """Process one poll cycle: start new runs and drive pending resumes.

    New run discriminator: empty audit_log (API-created records; orchestrator always
    appends an audit entry on its first node so non-empty means already started).
    """
    started = 0
    resumed = 0
    errors = 0

    all_production_runs = store.list_production_runs()

    for production_state in all_production_runs:
        run_id = production_state.production_run_id

        # ── Pending HITL resume (highest priority) ────────────────────────────
        pending = store.get_production_resume_pending(run_id)
        if pending is not None:
            resume_context, resume_response = pending
            # Orphaned run: a resume is queued but the run's LangGraph state was lost (e.g. an
            # ephemeral-storage restart). Resuming would raise on every poll cycle, so fail the
            # run and drop the pending resume instead of erroring forever.
            if not await orchestrator.has_persisted_state(run_id):
                logger.warning(
                    "[%s] production run=%s orphaned (no persisted state) — marking ERROR",
                    _now_str(), run_id,
                )
                production_state.workflow_status = WorkflowStatus.ERROR
                store.upsert_production_run(production_state)
                store.clear_production_resume_pending(run_id)
                errors += 1
                continue
            try:
                result = await orchestrator.resume_workflow(
                    run_id=run_id,
                    responder_input=resume_response,
                    resume_context=resume_context,
                )
                store.clear_production_resume_pending(run_id)
                if result.is_interrupted:
                    logger.info(
                        "[%s] production run=%s resumed → re-interrupted checkpoint=%s",
                        _now_str(), run_id, result.checkpoint_id,
                    )
                else:
                    logger.info(
                        "[%s] production run=%s resumed → completed status=%s",
                        _now_str(), run_id, result.production_state.workflow_status,
                    )
                resumed += 1
            except Exception as resume_error:
                logger.error(
                    "[%s] production run=%s resume failed: %s", _now_str(), run_id, resume_error
                )
                errors += 1
            continue

        # ── New run: empty audit_log means orchestrator not yet started ────────
        if len(production_state.audit_log) == 0:
            try:
                result = await orchestrator.run_workflow(
                    build_run_id=production_state.build_run_id,
                    jira_issue_id=production_state.jira_issue_id,
                    jira_issue_url=production_state.jira_issue_url,
                    deployed_version=production_state.deployed_version,
                    deployed_environment=production_state.deployed_environment,
                    existing_run_id=run_id,
                )
                if result.is_interrupted:
                    logger.info(
                        "[%s] production run=%s started → HITL pause checkpoint=%s",
                        _now_str(), run_id, result.checkpoint_id,
                    )
                else:
                    logger.info(
                        "[%s] production run=%s started → completed status=%s",
                        _now_str(), run_id, result.production_state.workflow_status,
                    )
                started += 1
            except Exception as start_error:
                logger.error(
                    "[%s] production run=%s start failed: %s", _now_str(), run_id, start_error
                )
                errors += 1

    return {"started": started, "resumed": resumed, "errors": errors}


# ── SLA helpers ───────────────────────────────────────────────────────────────


def _load_sla_settings(store: AdminConsoleStore) -> tuple[int, int, bool]:
    """Return (response_sla_minutes, total_sla_minutes, auto_reject_enabled)."""
    try:
        active_config = store.get_active_config()
        if active_config is not None and active_config.runtime is not None:
            policy = active_config.runtime.conversation_policy
            total = resolve_response_sla_total_minutes(
                policy.response_sla_minutes, policy.escalation_sla_minutes
            )
            return policy.response_sla_minutes, total, bool(policy.is_auto_reject_enabled)
    except Exception as sla_load_error:
        logger.warning("Could not load SLA settings: %s", sla_load_error)
    return 0, 0, False


# ── Main loop ─────────────────────────────────────────────────────────────────


async def run_production_workflow_runner(
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    checkpoint_dir: Optional[str] = None,
    store: Optional[AdminConsoleStore] = None,
) -> None:
    """Run the production workflow poll loop until interrupted by the operator."""
    resolved_checkpoint_dir = _resolve_checkpoint_directory(checkpoint_dir)
    os.makedirs(resolved_checkpoint_dir, exist_ok=True)
    active_store = store or AdminConsoleStore()

    # Gap 5: hydrate credentials from store before first use.
    _apply_jira_credentials_from_store(active_store)

    # Gap 3: create observability tracer once.
    observability_tracer = WorkflowObservabilityTracer.from_environment()

    # LangGraph-native durable checkpointer — the single source of truth for production workflow
    # state. Held open for the whole runner lifetime via an async exit stack (the saver owns a live
    # aiosqlite connection) and threaded into every orchestrator build so state persists per
    # super-step under thread_id == production_run_id, surviving a config-reload rebuild and a restart.
    runner_resource_stack = AsyncExitStack()
    langgraph_checkpoint_database_path = os.path.join(
        resolved_checkpoint_dir, LANGGRAPH_CHECKPOINT_DATABASE_FILE_NAME
    )
    workflow_checkpointer = await runner_resource_stack.enter_async_context(
        build_checkpointer(database_path=langgraph_checkpoint_database_path)
    )

    # Gap 7: track config for change detection.
    current_production_config = active_store.get_production_workflow_config()
    orchestrator = build_production_orchestrator_from_store(
        active_store, resolved_checkpoint_dir, observability_tracer, workflow_checkpointer
    )

    # Gap 4 / 6: SLA and maintenance cadence.
    sla_response_minutes, sla_total_minutes, sla_auto_reject_enabled = _load_sla_settings(active_store)
    maintenance_retention_days = resolve_retention_days()
    maintenance_every_n = max(1, int(3600 / max(1, poll_interval_seconds)))
    poll_index = 0

    try:
        from admin_console_notifications import build_escalation_notifier_from_environment
        escalation_notifier = build_escalation_notifier_from_environment() or ConsoleNotifier()
    except Exception:
        escalation_notifier = ConsoleNotifier()

    # Discord bridge: resolves build/production HITL checkpoints from Discord replies.
    discord_bridge = build_discord_bridge_from_environment(active_store)
    if discord_bridge:
        print("Discord HITL bridge active (primary channel wired; Boss Nass escalation channel: "
              f"{'configured' if os.getenv('DISCORD_ESCALATION_CHANNEL_ID') else 'not yet set'}).")

    print(
        f"Production workflow runner started "
        f"(poll_interval={poll_interval_seconds}s, "
        f"checkpoint_dir={resolved_checkpoint_dir}, "
        f"sla_total_minutes={sla_total_minutes}). "
        "Press Ctrl+C to stop."
    )

    try:
        while True:
            now = datetime.now(timezone.utc)

            # Gap 5: re-hydrate credentials each cycle.
            _apply_jira_credentials_from_store(active_store)

            # Gap 7: detect config change and rebuild orchestrator.
            new_production_config = active_store.get_production_workflow_config()
            if new_production_config != current_production_config:
                logger.info("ProductionWorkflowConfig changed — rebuilding orchestrator.")
                current_production_config = new_production_config
                orchestrator = build_production_orchestrator_from_store(
                    active_store, resolved_checkpoint_dir, observability_tracer, workflow_checkpointer
                )

            # Gap 4: tier-1 SLA escalation.
            if sla_response_minutes > 0:
                try:
                    escalated_ids = escalate_pending_checkpoints(
                        checkpoint_directory=resolved_checkpoint_dir,
                        now=now,
                        response_sla_minutes=sla_response_minutes,
                    )
                    for ckpt_id in escalated_ids:
                        try:
                            escalation_notifier.notify_checkpoint_escalated(
                                checkpoint_id=ckpt_id,
                                ticket_id=ckpt_id,
                                task_name="Production HITL Verification",
                                elapsed_minutes=sla_response_minutes,
                                escalation_sla_minutes=max(0, sla_total_minutes - sla_response_minutes),
                            )
                        except Exception:
                            pass
                except Exception as sla_error:
                    logger.warning("Tier-1 SLA escalation failed: %s", sla_error)

            # Gap 4: tier-2 SLA auto-reject.
            if sla_auto_reject_enabled and sla_total_minutes > 0:
                try:
                    def _on_sla_rejected(checkpoint_id: str, _payload: dict) -> None:
                        try:
                            escalation_notifier.notify_checkpoint_auto_rejected(
                                checkpoint_id=checkpoint_id,
                                ticket_id=checkpoint_id,
                                total_minutes=sla_total_minutes,
                            )
                        except Exception:
                            pass

                    enforce_pending_checkpoint_sla(
                        checkpoint_directory=resolved_checkpoint_dir,
                        now=now,
                        total_sla_minutes=sla_total_minutes,
                        is_auto_reject_enabled=sla_auto_reject_enabled,
                        on_rejected=_on_sla_rejected,
                    )
                except Exception as sla_error:
                    logger.warning("SLA enforcement failed: %s", sla_error)

            # Gap 6: checkpoint file maintenance (roughly hourly).
            if poll_index % maintenance_every_n == 0:
                try:
                    run_checkpoint_maintenance(
                        checkpoint_directory=resolved_checkpoint_dir,
                        store=active_store,
                        now=now,
                        retention_days=maintenance_retention_days,
                    )
                except Exception as maint_error:
                    logger.warning("Checkpoint maintenance failed: %s", maint_error)

            poll_index += 1

            # Discord HITL bridge — resolve checkpoints from DBAI-TestBot / Boss Nass replies.
            if discord_bridge is not None:
                try:
                    bridge_summary = discord_bridge.poll_and_resolve()
                    if any(bridge_summary.values()):
                        print(
                            f"[{_now_str()}] Discord bridge: "
                            f"build_resolved={bridge_summary['build_resolved']} "
                            f"production_resolved={bridge_summary['production_resolved']}"
                        )
                except Exception as bridge_error:
                    logger.warning("Discord bridge poll failed: %s", bridge_error)

            else:
                # Discord bridge is not configured — a real human (or the in-process SimHITL pass
                # below) resolves HITL checkpoints. The Discord gateway bots are no longer required.
                logger.debug("Discord bridge not configured — relying on in-process SimHITL / human review.")

            # In-process SimHITL — resolve the production verification gate here when the operator has
            # the admin-console "Simulated HITL" toggle on, instead of depending on a live Discord
            # gateway bot reply. Runs every cycle BEFORE the production poll so the queued decision is
            # in place when the poll advances the run.
            try:
                from sim_hitl import run_sim_hitl_if_enabled

                sim_summary = run_sim_hitl_if_enabled(active_store, checkpoint_directory=resolved_checkpoint_dir)
                if any(sim_summary.values()):
                    print(f"[{_now_str()}] in-process SimHITL: {sim_summary}")
            except Exception as sim_hitl_error:
                logger.warning("In-process SimHITL pass failed: %s", sim_hitl_error)

            try:
                summary = await run_single_production_poll(active_store, orchestrator)
                if any(summary.values()):
                    print(
                        f"[{_now_str()}] production poll: "
                        f"started={summary['started']} "
                        f"resumed={summary['resumed']} "
                        f"errors={summary['errors']}"
                    )
            except Exception as poll_error:
                logger.error("Production poll iteration failed: %s", poll_error)

            await asyncio.sleep(poll_interval_seconds)
    except KeyboardInterrupt:
        print("Production workflow runner stopped gracefully.")
    finally:
        # Close the LangGraph checkpointer's database connection on shutdown.
        await runner_resource_stack.aclose()


# ── CLI entry point ───────────────────────────────────────────────────────────


def _parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the continuous production workflow runner.")
    parser.add_argument(
        "--poll-interval-seconds", type=float, default=DEFAULT_POLL_INTERVAL_SECONDS,
    )
    parser.add_argument("--checkpoint-dir", type=str, default=None)
    return parser.parse_args()


if __name__ == "__main__":
    parsed_arguments = _parse_arguments()
    asyncio.run(
        run_production_workflow_runner(
            poll_interval_seconds=parsed_arguments.poll_interval_seconds,
            checkpoint_dir=parsed_arguments.checkpoint_dir,
        )
    )
