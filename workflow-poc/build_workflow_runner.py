"""
Continuous runner for the AI-Augmented Build Workflow.

Polls the admin console store for:
  1. Newly created build runs (workflow_status=ASSIGNED, assigned_developer=None)
  2. Interrupted build runs with a pending HITL resume (resume_pending_context IS NOT NULL)

Gap fixes applied (vs original Phase 6 implementation):
  1. jira_content: fetches real Jira ticket fields before run_workflow so AI planning
     receives the actual story summary/description, not an empty dict.
  2. HITL notifications: HITLCoordinator wired with the store-configured notification
     adapter so developers/reviewers are alerted when a checkpoint is created.
  3. Observability: WorkflowObservabilityTracer created from environment for Langfuse.
  4. SLA enforcement: auto-rejects + escalates overdue HITL pauses each poll cycle.
  5. Jira credentials hydrated from store: env vars populated from admin-console DB
     so JQL-mode assignment and Jira content fetching work without shell env setup.
  6. Checkpoint maintenance: purges stale checkpoint files roughly hourly.
  7. Config reload: re-reads BuildWorkflowConfig each poll cycle and rebuilds the
     orchestrator when it changes so admin-console changes take effect without restart.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from typing import Any, Optional

from admin_console_models import BuildWorkflowConfig
from github_integration import GithubPrPoller
from schemas import BuildState, WorkflowStatus
from build_production_discord_bridge import BuildProductionDiscordBridge, build_discord_bridge_from_environment
from admin_console_notifications import ConsoleNotifier
from admin_console_store import AdminConsoleStore
from build_agent_services import create_build_agent_service
from build_workflow_orchestrator import BuildWorkflowOrchestrator
from checkpoint_maintenance import resolve_retention_days, run_checkpoint_maintenance
from checkpointer_factory import build_checkpointer
from hitl_coordinator import HITLCoordinator
from langgraph.checkpoint.base import BaseCheckpointSaver
from observability import WorkflowObservabilityTracer
from sla_enforcement import (
    enforce_pending_checkpoint_sla,
    escalate_pending_checkpoints,
    resolve_response_sla_total_minutes,
)

logger = logging.getLogger(__name__)

DEFAULT_POLL_INTERVAL_SECONDS = 15.0
DEFAULT_CHECKPOINT_DIR = ".build_workflow_state"
CHECKPOINT_DIR_ENV_NAME = "BUILD_WORKFLOW_CHECKPOINT_DIR"
# Dedicated SQLite file for the build graph's LangGraph-native checkpointer (durable workflow
# state), kept distinct from the intake/production checkpoint databases so each runner's
# persistence is independent.
LANGGRAPH_CHECKPOINT_DATABASE_FILE_NAME = "langgraph_build_checkpoints.sqlite3"

# ── Helpers ───────────────────────────────────────────────────────────────────


def _now_str() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S")


def _resolve_checkpoint_directory(configured: Optional[str] = None) -> str:
    if configured:
        return configured
    return os.getenv(CHECKPOINT_DIR_ENV_NAME, DEFAULT_CHECKPOINT_DIR)


def _apply_jira_credentials_from_store(store: AdminConsoleStore) -> None:
    """Gap 5 — hydrate Jira env vars from the admin-console store when not already set.

    Env vars always win (set explicitly in the shell or by Forge Vault); the store
    values are only applied when the env var is absent.  This lets operators save
    Jira credentials in the admin console UI and have the runner pick them up without
    a process restart.
    """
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
            logger.info("Build runner: loaded %d HITL notification channel(s).", len(notifiers))
            return MultiChannelNotifier(notifiers)
    except Exception as load_error:
        logger.warning("Could not load HITL notification channels: %s", load_error)
    return ConsoleNotifier()


def _fetch_jira_content(jira_issue_id: str, jira_adapter: Any) -> dict[str, Any]:
    """Gap 1 — fetch real Jira issue fields so AI planning has actual ticket context.

    Returns a dict keyed by the fields AIPlanningAgentService expects:
    'summary', 'description', 'acceptance_criteria'.  Falls back to {} on any error
    so the runner never blocks when Jira is unavailable.
    """
    try:
        raw_issue = jira_adapter.get_issue(jira_issue_id)
        fields = raw_issue.get("fields", {}) if isinstance(raw_issue, dict) else {}
        return {
            "summary": str(fields.get("summary", "") or ""),
            "description": str(fields.get("description", "") or ""),
            "acceptance_criteria": fields.get("customfield_10137", "") or "",
        }
    except Exception as jira_error:
        logger.warning(
            "Could not fetch Jira content for %s (AI planning will use fallback plan): %s",
            jira_issue_id,
            jira_error,
        )
        return {}


# ── Orchestrator factory ──────────────────────────────────────────────────────


def build_orchestrator_from_store(
    store: AdminConsoleStore,
    checkpoint_dir: str,
    observability_tracer: Optional[Any] = None,
    workflow_checkpointer: Optional[BaseCheckpointSaver] = None,
) -> BuildWorkflowOrchestrator:
    """Create a BuildWorkflowOrchestrator backed by store-loaded configuration.

    Gap 2: wires HITLCoordinator with the store-configured notification adapter.
    Gap 3: accepts an observability_tracer for Langfuse tracing.

    The LangGraph-native ``workflow_checkpointer`` (durable workflow state) is created ONCE at
    runner startup and threaded in here, so the Gap-7 config-reload rebuild reuses the same saver
    rather than constructing a fresh one — which would orphan in-flight suspended runs.
    """
    build_config = store.get_build_workflow_config()

    hitl_coordinator = HITLCoordinator(
        checkpoint_directory=checkpoint_dir,
        notification_adapter=_build_hitl_notification_adapter(store, checkpoint_dir),
        admin_console_store=store,
    )

    assignment_service = create_build_agent_service(
        agent_role="build_assignment",
        build_config=build_config,
    )
    planning_service = create_build_agent_service(
        agent_role="ai_planning",
        build_config=build_config,
    )

    # Wire in the ACA deployment service when SIM_BUILD_MODE is enabled and
    # the hello-world app name is configured.  Absent in normal production operation.
    aca_deployment_service = None
    if os.getenv("SIM_BUILD_MODE", "").lower() in ("true", "1", "yes"):
        try:
            from hello_world_aca_deployment import HelloWorldACADeploymentService
            aca_deployment_service = HelloWorldACADeploymentService()
            logger.info("ACA deployment service wired in (SIM_BUILD_MODE=true).")
        except Exception as aca_init_error:
            logger.warning("Could not initialise ACA deployment service: %s", aca_init_error)

    # Demo gate: when DEMO_INTRODUCE_BUG is on, the initial feature build genuinely deploys
    # the buggy hello-world so real App Insights detects a failed_request; bug-fix builds
    # always deploy clean. Off in normal operation (every deploy clean).
    is_demo_defect_enabled = os.getenv("DEMO_INTRODUCE_BUG", "").lower() in ("true", "1", "yes")
    if is_demo_defect_enabled:
        logger.info("Demo defect gate enabled (DEMO_INTRODUCE_BUG=true) — initial build will deploy the buggy app.")

    return BuildWorkflowOrchestrator(
        assignment_service=assignment_service,
        planning_service=planning_service,
        hitl_coordinator=hitl_coordinator,
        admin_console_store=store,
        observability_tracer=observability_tracer,
        build_config=build_config,
        aca_deployment_service=aca_deployment_service,
        is_demo_defect_enabled=is_demo_defect_enabled,
        workflow_checkpointer=workflow_checkpointer,
    )


def _build_jira_adapter() -> Optional[Any]:
    """Create the Jira integration adapter for content fetching, or None if unavailable."""
    try:
        from integration_adapters import JiraIntegrationAdapter
        return JiraIntegrationAdapter.create()
    except Exception as adapter_error:
        logger.warning("Could not create Jira adapter (Jira content fetch disabled): %s", adapter_error)
        return None


def _transition_jira_safely(jira_issue_id: Optional[str], transition_name: str) -> None:
    """Best-effort auto-transition of the Jira issue as the build lifecycle advances.

    A2 — keeps the Jira board in sync without manual clicks (PR detected → In Progress,
    deploying → In Review).  Never raises: a missing transition, a synthetic defect ID,
    or an unavailable Jira simply logs and is skipped so the build is never blocked.
    """
    if not jira_issue_id or not str(jira_issue_id).strip():
        return
    adapter = _build_jira_adapter()
    if adapter is None or not hasattr(adapter, "transition_issue"):
        return
    try:
        adapter.transition_issue(jira_issue_id, transition_name)
        logger.info("[%s] Jira %s → '%s'", _now_str(), jira_issue_id, transition_name)
    except Exception as transition_error:
        logger.warning(
            "[%s] Jira transition of %s to '%s' skipped: %s",
            _now_str(), jira_issue_id, transition_name, transition_error,
        )


# ── Phase handoff helpers ─────────────────────────────────────────────────────


def _transition_jira_to_done(jira_issue_id: Optional[str]) -> bool:
    """Best-effort transition of the Jira issue to a done status — deploy is the SDLC terminal.

    Tries the common done-transition names in order and returns True on the first that succeeds, so
    the close-the-loop trigger (which closes the originating ServiceNow ticket once Jira reaches a
    done status) fires. Never raises — an unavailable transition or Jira simply logs and returns False.
    """
    if not jira_issue_id or not str(jira_issue_id).strip():
        return False
    adapter = _build_jira_adapter()
    if adapter is None or not hasattr(adapter, "transition_issue"):
        return False
    for transition_name in ("Done", "Close Issue", "Closed"):
        try:
            adapter.transition_issue(jira_issue_id, transition_name)
            logger.info("[%s] Jira %s → '%s' (SDLC terminal: deployed).", _now_str(), jira_issue_id, transition_name)
            return True
        except Exception as transition_error:
            logger.debug(
                "[%s] Jira transition '%s' for %s not available: %s",
                _now_str(), transition_name, jira_issue_id, transition_error,
            )
    logger.warning(
        "[%s] No done-transition available for Jira %s; close-the-loop may not fire.",
        _now_str(), jira_issue_id,
    )
    return False


def _finalize_deployed_sdlc_ticket(store: AdminConsoleStore, build_state: BuildState) -> None:
    """Deterministic SDLC terminal — deploy is 'done'.

    When a build run reaches DEPLOYING (its code is live in production), the SDLC ticket is COMPLETE.
    We deliberately do NOT chain into a separate production-monitoring workflow: that made the
    ticket's terminal non-deterministic ("after monitoring" had no fixed end — after the SLA? one
    defect? N? never?). Instead we transition the Jira issue to a done status so the close-the-loop
    trigger closes the originating ServiceNow ticket.

    Ongoing production health is watched separately and continuously by the production monitoring
    watcher (ProductionMonitoringTrigger), which raises a NEW ServiceNow incident on a detected
    defect — so a production defect simply re-enters the existing intake → SDLC workflow as its own
    bounded run, rather than keeping the original ticket open forever.

    Best-effort: a Jira/transition hiccup logs and is skipped so the build is never blocked.
    """
    try:
        _transition_jira_to_done(build_state.jira_issue_id)
        # Stamp the terminal DEPLOYED status so the pipeline shows "complete" instead of a perpetual
        # "deploying" (the build graph's last state is DEPLOYING = deploy-in-progress). Idempotent.
        if build_state.workflow_status != WorkflowStatus.DEPLOYED:
            build_state.workflow_status = WorkflowStatus.DEPLOYED
            build_state.updated_timestamp = datetime.now(timezone.utc).isoformat()
            store.upsert_build_run(build_state)
        logger.info(
            "SDLC terminal: build_run_id=%s deployed → ticket complete (status=DEPLOYED, no production workflow spawned).",
            build_state.build_run_id,
        )
    except Exception as finalize_error:
        logger.warning(
            "SDLC terminal finalize failed for build_run_id=%s: %s",
            build_state.build_run_id,
            finalize_error,
        )


# ── Single poll iteration ─────────────────────────────────────────────────────


async def run_single_build_poll(
    store: AdminConsoleStore,
    orchestrator: BuildWorkflowOrchestrator,
    jira_adapter: Optional[Any] = None,
) -> dict[str, int]:
    """Process one poll cycle: start new runs and drive pending resumes.

    Gap 1: when jira_adapter is provided, fetches real Jira ticket content before
    calling run_workflow so AIPlanningAgentService receives the actual story fields.
    """
    started = 0
    resumed = 0
    errors = 0

    # Member-targeted test runs (point-to-any-repo) are driven by the ACA Jobs executor + the result
    # callback, NOT the SDLC orchestrator — resolve any that hung past their time bound to 'aborted'
    # so no run hangs (SC-006), then skip them below.
    aborted_repo_runs = set(store.sweep_expired_repo_test_runs())
    if aborted_repo_runs:
        logger.info("[%s] aborted %d hung repo-test run(s)", _now_str(), len(aborted_repo_runs))

    all_build_runs = store.list_build_runs()

    for build_state in all_build_runs:
        run_id = build_state.build_run_id

        # A repo-test run is not an SDLC build — never drive it through the orchestrator.
        if store.get_build_run_repo_target(run_id) is not None:
            continue

        # ── Pending HITL resume (highest priority) ────────────────────────────
        pending = store.get_build_resume_pending(run_id)
        if pending is not None:
            resume_context, resume_response = pending
            try:
                result = await orchestrator.resume_workflow(
                    run_id=run_id,
                    responder_input=resume_response,
                    resume_context=resume_context,
                )
                store.clear_build_resume_pending(run_id)
                if result.is_interrupted:
                    logger.info(
                        "[%s] build run=%s resumed → re-interrupted checkpoint=%s",
                        _now_str(), run_id, result.checkpoint_id,
                    )
                else:
                    logger.info(
                        "[%s] build run=%s resumed → completed status=%s",
                        _now_str(), run_id, result.build_state.workflow_status,
                    )
                    if result.build_state.workflow_status in (WorkflowStatus.DEPLOYING, "DEPLOYING"):
                        _finalize_deployed_sdlc_ticket(store, result.build_state)
                resumed += 1
            except Exception as resume_error:
                logger.error("[%s] build run=%s resume failed: %s", _now_str(), run_id, resume_error)
                errors += 1
            continue

        # ── New run ───────────────────────────────────────────────────────────
        if build_state.assigned_developer is None:
            # Gap 1: fetch real ticket content; falls back to {} if Jira is unavailable.
            jira_content = (
                _fetch_jira_content(build_state.jira_issue_id, jira_adapter)
                if jira_adapter is not None
                else {}
            )
            try:
                result = await orchestrator.run_workflow(
                    jira_issue_id=build_state.jira_issue_id,
                    jira_issue_url=build_state.jira_issue_url,
                    jira_content=jira_content,
                    intake_ticket_id=build_state.intake_ticket_id,
                    existing_run_id=run_id,
                )
                if result.is_interrupted:
                    logger.info(
                        "[%s] build run=%s started → HITL pause checkpoint=%s",
                        _now_str(), run_id, result.checkpoint_id,
                    )
                else:
                    logger.info(
                        "[%s] build run=%s started → completed status=%s",
                        _now_str(), run_id, result.build_state.workflow_status,
                    )
                    if result.build_state.workflow_status in (WorkflowStatus.DEPLOYING, "DEPLOYING"):
                        _finalize_deployed_sdlc_ticket(store, result.build_state)
                started += 1
            except Exception as start_error:
                logger.error("[%s] build run=%s start failed: %s", _now_str(), run_id, start_error)
                errors += 1

    return {"started": started, "resumed": resumed, "errors": errors}


def _poll_github_for_pr_and_inject(
    store: AdminConsoleStore,
    build_config: BuildWorkflowConfig,
    all_build_runs: list[BuildState],
) -> int:
    """Check GitHub for open PRs matching any build run in WAITING_DEV status.

    When a matching PR is found the PR URL is injected into the build run's
    resume-pending slot so the orchestrator advances automatically on the next
    poll cycle — no manual Discord reply needed from the developer.

    Returns the count of PRs detected and injected this cycle.
    """
    if not build_config.github_api_token or not build_config.github_repo_url:
        return 0

    poller = GithubPrPoller(
        api_token=build_config.github_api_token,
        repo=build_config.github_repo_url,
    )
    injected = 0

    for build_state in all_build_runs:
        if build_state.workflow_status not in (WorkflowStatus.WAITING_DEV, "WAITING_DEV"):
            continue
        # Skip runs that already have a resume queued — don't overwrite a human reply.
        if store.get_build_resume_pending(build_state.build_run_id) is not None:
            continue
        # Skip if the PR URL was already detected and injected — prevents re-injection
        # on every poll cycle which causes a notification loop.
        if build_state.pr_url:
            continue
        if not build_state.jira_issue_id:
            continue

        pr_url = poller.find_pr_url_for_jira_id(build_state.jira_issue_id)
        if pr_url:
            store.set_build_resume_pending(
                build_state.build_run_id, "dev_submitted_pr", pr_url
            )
            logger.info(
                "[%s] GitHub PR detected for %s → %s — queued for resume",
                _now_str(), build_state.jira_issue_id, pr_url,
            )
            # A2: a PR now exists for this ticket — advance Jira to "In Progress".
            _transition_jira_safely(build_state.jira_issue_id, "In Progress")
            _send_pr_detected_notification(build_state, pr_url)
            injected += 1

    return injected


def _send_pr_detected_notification(build_state: BuildState, pr_url: str) -> None:
    """Post a one-way Discord notification when a PR is auto-detected for a build run."""
    webhook_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not webhook_url:
        return
    try:
        import requests as _requests
        jira_link = (
            f"[{build_state.jira_issue_id}]({build_state.jira_issue_url})"
            if build_state.jira_issue_url
            else build_state.jira_issue_id
        )
        message = (
            f"🔍 **PR auto-detected** for {jira_link}\n"
            f"PR: {pr_url}\n"
            f"Ticket: {build_state.intake_ticket_id} — entering code review."
        )
        _requests.post(
            webhook_url,
            json={"content": message, "username": "DBAI Workflow"},
            timeout=10.0,
        )
    except Exception as notify_error:
        logger.debug("PR-detected notification failed: %s", notify_error)


# ── SLA helpers ───────────────────────────────────────────────────────────────


def _load_sla_settings(store: AdminConsoleStore) -> tuple[int, int, bool]:
    """Return (response_sla_minutes, total_sla_minutes, auto_reject_enabled) from store config."""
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


async def run_build_workflow_runner(
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    checkpoint_dir: Optional[str] = None,
    store: Optional[AdminConsoleStore] = None,
) -> None:
    """Run the build workflow poll loop until interrupted by the operator.

    Incorporates all 7 gap fixes:
      1. Jira content fetch before run_workflow
      2. HITL notifications via HITLCoordinator
      3. Observability tracer for Langfuse
      4. SLA enforcement per poll cycle
      5. Jira credentials hydrated from store each cycle
      6. Checkpoint file maintenance roughly hourly
      7. Config reload — orchestrator rebuilt when BuildWorkflowConfig changes
    """
    resolved_checkpoint_dir = _resolve_checkpoint_directory(checkpoint_dir)
    os.makedirs(resolved_checkpoint_dir, exist_ok=True)
    active_store = store or AdminConsoleStore()

    # Gap 5: hydrate credentials from store before first use.
    _apply_jira_credentials_from_store(active_store)

    # Gap 3: create observability tracer once; share across orchestrator lifetime.
    observability_tracer = WorkflowObservabilityTracer.from_environment()

    # LangGraph-native durable checkpointer — the single source of truth for build workflow state.
    # Held open for the whole runner lifetime via an async exit stack (the saver owns a live
    # aiosqlite connection) and threaded into every orchestrator build so state persists per
    # super-step under thread_id == build_run_id, surviving a config-reload rebuild and a restart.
    runner_resource_stack = AsyncExitStack()
    langgraph_checkpoint_database_path = os.path.join(
        resolved_checkpoint_dir, LANGGRAPH_CHECKPOINT_DATABASE_FILE_NAME
    )
    workflow_checkpointer = await runner_resource_stack.enter_async_context(
        build_checkpointer(database_path=langgraph_checkpoint_database_path)
    )

    # Gap 7: track config for change detection.
    current_build_config = active_store.get_build_workflow_config()
    orchestrator = build_orchestrator_from_store(
        active_store, resolved_checkpoint_dir, observability_tracer, workflow_checkpointer
    )

    # Gap 1: create Jira adapter for content fetching (None if Jira not configured).
    jira_adapter = _build_jira_adapter()

    # Discord bridge: resolves build/production HITL checkpoints from Discord replies.
    # Primary channel = poc-chat (DBAI-TestBot); escalation = poc-escalation-chat (Boss Nass).
    discord_bridge = build_discord_bridge_from_environment(active_store)
    if discord_bridge:
        print("Discord HITL bridge active (primary channel wired; Boss Nass escalation channel: "
              f"{'configured' if os.getenv('DISCORD_ESCALATION_CHANNEL_ID') else 'not yet set'}).")

    # Gap 4 / 6: SLA and maintenance cadence.
    sla_response_minutes, sla_total_minutes, sla_auto_reject_enabled = _load_sla_settings(active_store)
    maintenance_retention_days = resolve_retention_days()
    maintenance_every_n = max(1, int(3600 / max(1, poll_interval_seconds)))
    poll_index = 0

    # Gap 4: escalation notifier (falls back to ConsoleNotifier).
    try:
        from admin_console_notifications import build_escalation_notifier_from_environment
        escalation_notifier = build_escalation_notifier_from_environment() or ConsoleNotifier()
    except Exception:
        escalation_notifier = ConsoleNotifier()

    print(
        f"Build workflow runner started "
        f"(poll_interval={poll_interval_seconds}s, "
        f"checkpoint_dir={resolved_checkpoint_dir}, "
        f"sla_total_minutes={sla_total_minutes}, "
        f"jira_content_fetch={'enabled' if jira_adapter else 'disabled (Jira not configured)'}). "
        "Press Ctrl+C to stop."
    )

    try:
        while True:
            now = datetime.now(timezone.utc)

            # Gap 5: re-hydrate Jira credentials each cycle so UI-saved creds take effect.
            _apply_jira_credentials_from_store(active_store)

            # Gap 7: detect config change and rebuild orchestrator.
            new_build_config = active_store.get_build_workflow_config()
            if new_build_config != current_build_config:
                logger.info("BuildWorkflowConfig changed — rebuilding orchestrator.")
                current_build_config = new_build_config
                orchestrator = build_orchestrator_from_store(
                    active_store, resolved_checkpoint_dir, observability_tracer, workflow_checkpointer
                )
                # Rebuild Jira adapter in case integration mode changed.
                jira_adapter = _build_jira_adapter()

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
                                task_name="Build HITL Review",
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

            # In-process SimHITL — resolve build/production decision gates here when the operator has
            # the admin-console "Simulated HITL" toggle on (auto-submit PR, approve review, verify
            # deployment), instead of depending on a live Discord gateway bot reply. Runs every cycle
            # BEFORE the build poll so a queued decision is in place when the poll advances the run.
            try:
                from sim_hitl import run_sim_hitl_if_enabled

                sim_summary = run_sim_hitl_if_enabled(active_store, checkpoint_directory=resolved_checkpoint_dir)
                if any(sim_summary.values()):
                    print(f"[{_now_str()}] in-process SimHITL: {sim_summary}")
            except Exception as sim_hitl_error:
                logger.warning("In-process SimHITL pass failed: %s", sim_hitl_error)

            # GitHub PR auto-detection — runs every cycle before the build poll
            # so that a detected PR is in the resume-pending slot before
            # run_single_build_poll picks it up and advances the workflow.
            try:
                all_runs_for_github = active_store.list_build_runs()
                pr_injected = _poll_github_for_pr_and_inject(
                    active_store, current_build_config, all_runs_for_github
                )
                if pr_injected:
                    logger.info("[%s] GitHub: %d PR(s) detected and queued for resume.", _now_str(), pr_injected)
            except Exception as github_poll_error:
                logger.warning("GitHub PR poll failed: %s", github_poll_error)

            try:
                summary = await run_single_build_poll(active_store, orchestrator, jira_adapter)
                if any(summary.values()):
                    print(
                        f"[{_now_str()}] build poll: "
                        f"started={summary['started']} "
                        f"resumed={summary['resumed']} "
                        f"errors={summary['errors']}"
                    )
            except Exception as poll_error:
                logger.error("Build poll iteration failed: %s", poll_error)

            await asyncio.sleep(poll_interval_seconds)
    except KeyboardInterrupt:
        print("Build workflow runner stopped gracefully.")
    finally:
        # Close the LangGraph checkpointer's database connection on shutdown.
        await runner_resource_stack.aclose()


# ── CLI entry point ───────────────────────────────────────────────────────────


def _parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the continuous build workflow runner.")
    parser.add_argument(
        "--poll-interval-seconds", type=float, default=DEFAULT_POLL_INTERVAL_SECONDS,
        help="Seconds between store poll cycles.",
    )
    parser.add_argument(
        "--checkpoint-dir", type=str, default=None,
        help="Directory for workflow state checkpoint files.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    parsed_arguments = _parse_arguments()
    asyncio.run(
        run_build_workflow_runner(
            poll_interval_seconds=parsed_arguments.poll_interval_seconds,
            checkpoint_dir=parsed_arguments.checkpoint_dir,
        )
    )
