"""
Simulated HITL (SimHITL) auto-responder for POC and integration testing.

When SimHITL is enabled in the admin console's conversation policy, this module
scans the store each poll cycle for build and production runs that are paused at
a HITL checkpoint and have no human response queued yet.  It injects a simulated
response via the store's resume_pending columns so the runners advance the workflow
automatically — no human needs to act in the Discord channel.

After each auto-response the module POSTs a notification to the configured
escalation webhook URL (e.g. #poc-escalation-chat) so the team can see what
SimHITL did and replay/audit the flow.

Two personas drive the simulated responses so the escalation path can be observed:

  DBAI-TestBot (Route 3 — primary path):
    Responds immediately to UNESCALATED checkpoints via run_sim_hitl_primary_pass.

  DBAI-BossBot (Route 4 — escalation override):
    Responds ONLY to checkpoints already stamped escalation_state == "escalated"
    via run_sim_hitl_escalation_pass, after the SLA timer has had a chance to fire.

Simulated responses per checkpoint:
  WAITING_DEV  (build)       → dev_submitted_pr   / fake PR URL
  WAITING_PR_REVIEW (build)  → pr_review_decision / approve
  VERIFYING_PRODUCTION       → production_verified / verified

Toggle: admin console Runtime → Conversation Policy → Simulate HITL Responses.
The webhook URL is stored in ConversationPolicyConfig.sim_hitl_webhook_url.
"""

from __future__ import annotations

import glob
import json
import logging
import os
from datetime import datetime, timezone
from typing import Optional

import requests

from admin_console_store import AdminConsoleStore

logger = logging.getLogger(__name__)

# Workflow status values that mean "paused at a HITL checkpoint".
_BUILD_DEV_STATUSES = {"WAITING_DEV", "IMPLEMENTATION_TRACKING"}
_BUILD_REVIEW_STATUSES = {"WAITING_PR_REVIEW", "PR_REVIEW"}
_PRODUCTION_VERIFY_STATUSES = {"VERIFYING_PRODUCTION"}

# Checkpoint-file task_name prefixes used to locate the right checkpoint per run.
_BUILD_CHECKPOINT_PREFIX = "build_waiting"
_PRODUCTION_CHECKPOINT_PREFIX = "production_waiting"

# escalation_state stamped onto a checkpoint file once the SLA timer fires and
# escalate_pending_checkpoints() promotes it to the escalation channel.
_ESCALATION_STATE_ESCALATED = "escalated"

_WEBHOOK_TIMEOUT_SECONDS = 5.0


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _post_to_webhook(webhook_url: str, content: str) -> None:
    """POST a message to the Discord webhook URL.  Failures are logged, never raised."""
    if not webhook_url:
        return
    try:
        response = requests.post(
            webhook_url,
            json={"content": content, "username": "SimHITL Bot"},
            timeout=_WEBHOOK_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except Exception as webhook_error:
        logger.warning("SimHITL webhook post failed: %s", webhook_error)


def _status_str(status: object) -> str:
    """Return the string value of a WorkflowStatus regardless of enum vs string."""
    return getattr(status, "value", str(status))


def _checkpoint_is_escalated(
    checkpoint_directory: str,
    run_id: str,
    task_name_prefix: str,
) -> bool:
    """Return True when any checkpoint file for this run has escalation_state == 'escalated'.

    Scans checkpoint_directory for JSON files (e.g. build_waiting_dev_20260601_064008_514067.json)
    whose task_output mentions the run_id and whose escalation_state is "escalated".  This is the
    handoff signal between the two personas: the primary pass (DBAI-TestBot) must NOT answer an
    escalated checkpoint, and the escalation pass (DBAI-BossBot) must ONLY answer escalated ones.
    """
    search_glob = os.path.join(checkpoint_directory, f"{task_name_prefix}*.json")
    for checkpoint_path in glob.glob(search_glob):
        try:
            with open(checkpoint_path, "r", encoding="utf-8") as checkpoint_file:
                checkpoint_data = json.load(checkpoint_file)
        except Exception as read_error:
            logger.debug("SimHITL could not read checkpoint %s: %s", checkpoint_path, read_error)
            continue

        task_output = str(checkpoint_data.get("task_output", ""))
        if run_id not in task_output:
            continue

        if checkpoint_data.get("escalation_state") == _ESCALATION_STATE_ESCALATED:
            return True

    return False


def _resolve_pending_stop_events_for_run(
    store: AdminConsoleStore,
    build_run_id: str | None,
    checkpoint_prefix: str,
) -> None:
    """Mark the admin-console stop events for a SimHITL-resolved build/production gate as resolved.

    The runners advance a run by consuming a resume-pending decision, but the ``workflow_stop_events``
    rows the dashboard / review-queue / pipeline status read are NOT touched by that path — so a
    resolved gate keeps showing "pending" forever. Each build/production checkpoint carries its
    originating ``build_run_id`` in its stop-event payload (production runs link back via
    ``production_state.build_run_id``), so resolve every pending stop event that matches this run and
    the given checkpoint-id prefix (``build_`` or ``production_``). Best-effort and fail-safe.
    """
    if not build_run_id:
        return
    try:
        for stop_event in store.list_pending_stop_events():
            if (stop_event.payload or {}).get("build_run_id") != build_run_id:
                continue
            if not str(stop_event.checkpoint_id or "").startswith(checkpoint_prefix):
                continue
            store.resolve_stop_event(stop_event.stop_event_id)
    except Exception as resolve_error:
        logger.warning("SimHITL: could not resolve stop events for run %s: %s", build_run_id, resolve_error)


def run_sim_hitl_primary_pass(
    store: AdminConsoleStore,
    webhook_url: str = "",
    checkpoint_directory: str | None = None,
) -> dict[str, int]:
    """DBAI-TestBot (Route 3) — respond immediately to UNESCALATED checkpoints only.

    Skips any run whose checkpoint file already has escalation_state == "escalated"
    so that DBAI-BossBot (run_sim_hitl_escalation_pass) can own those instead.
    When checkpoint_directory is None, all paused runs are responded to (legacy behaviour).
    """
    build_count = 0
    production_count = 0

    # ── Build runs ──────────────────────────────────────────────────────────────

    for build_state in store.list_build_runs():
        run_id = build_state.build_run_id
        status = _status_str(build_state.workflow_status)

        # Skip if orchestrator hasn't started yet (no assigned developer).
        if build_state.assigned_developer is None:
            continue

        # Skip if a human response is already queued.
        if store.get_build_resume_pending(run_id) is not None:
            continue

        # Escalated checkpoints belong to DBAI-BossBot — leave them for the escalation pass.
        if checkpoint_directory is not None and _checkpoint_is_escalated(
            checkpoint_directory, run_id, _BUILD_CHECKPOINT_PREFIX
        ):
            continue

        if status in _BUILD_DEV_STATUSES:
            fake_pr_url = f"https://github.com/sim-hitl/pr/auto-{run_id[-8:]}"
            store.set_build_resume_pending(run_id, "dev_submitted_pr", fake_pr_url)
            _resolve_pending_stop_events_for_run(store, run_id, "build_")
            logger.info("SimHITL: auto-submitted PR for build run %s", run_id)
            _post_to_webhook(
                webhook_url,
                f"🤖 **DBAI-TestBot** (primary path) auto-submitted PR for build run `{run_id[-16:]}`\n"
                f"Checkpoint: `dev_submitted_pr` → `{fake_pr_url}`",
            )
            build_count += 1

        elif status in _BUILD_REVIEW_STATUSES:
            store.set_build_resume_pending(run_id, "pr_review_decision", "approve")
            _resolve_pending_stop_events_for_run(store, run_id, "build_")
            logger.info("SimHITL: auto-approved PR review for build run %s", run_id)
            _post_to_webhook(
                webhook_url,
                f"🤖 **DBAI-TestBot** (primary path) auto-approved PR review for build run `{run_id[-16:]}`\n"
                f"Checkpoint: `pr_review_decision` → `approve`",
            )
            build_count += 1

    # ── Production runs ─────────────────────────────────────────────────────────

    for production_state in store.list_production_runs():
        run_id = production_state.production_run_id
        status = _status_str(production_state.workflow_status)

        # Skip if orchestrator hasn't started yet (empty audit_log).
        if len(production_state.audit_log) == 0:
            continue

        # Skip if a human response is already queued.
        if store.get_production_resume_pending(run_id) is not None:
            continue

        # Escalated checkpoints belong to DBAI-BossBot — leave them for the escalation pass.
        if checkpoint_directory is not None and _checkpoint_is_escalated(
            checkpoint_directory, run_id, _PRODUCTION_CHECKPOINT_PREFIX
        ):
            continue

        if status in _PRODUCTION_VERIFY_STATUSES:
            store.set_production_resume_pending(run_id, "production_verified", "verified")
            _resolve_pending_stop_events_for_run(
                store, getattr(production_state, "build_run_id", None), "production_"
            )
            logger.info("SimHITL: auto-verified production run %s", run_id)
            _post_to_webhook(
                webhook_url,
                f"🤖 **DBAI-TestBot** (primary path) auto-verified production run `{run_id[-16:]}`\n"
                f"Checkpoint: `production_verified` → `verified`",
            )
            production_count += 1

    return {"build_auto_responded": build_count, "production_auto_responded": production_count}


def run_sim_hitl_escalation_pass(
    store: AdminConsoleStore,
    webhook_url: str = "",
    checkpoint_directory: str | None = None,
) -> dict[str, int]:
    """DBAI-BossBot (Route 4) — respond ONLY to checkpoints already stamped escalated.

    Called after escalate_pending_checkpoints() has had the opportunity to fire.
    Returns zero counts immediately when checkpoint_directory is not provided, because
    without the directory we cannot verify escalation state.

    Responses use boss-level language to distinguish them from primary-path responses.
    """
    # Without the checkpoint directory we cannot verify escalation_state, so do nothing.
    if checkpoint_directory is None:
        return {"build_auto_responded": 0, "production_auto_responded": 0}

    build_count = 0
    production_count = 0

    # ── Build runs ──────────────────────────────────────────────────────────────

    for build_state in store.list_build_runs():
        run_id = build_state.build_run_id
        status = _status_str(build_state.workflow_status)

        # Skip if orchestrator hasn't started yet (no assigned developer).
        if build_state.assigned_developer is None:
            continue

        # Skip if a human response is already queued.
        if store.get_build_resume_pending(run_id) is not None:
            continue

        # Boss only acts on checkpoints the SLA timer already escalated.
        if not _checkpoint_is_escalated(checkpoint_directory, run_id, _BUILD_CHECKPOINT_PREFIX):
            continue

        if status in _BUILD_DEV_STATUSES:
            boss_pr_url = f"https://github.com/sim-hitl/escalation-boss/{run_id[-8:]}"
            store.set_build_resume_pending(run_id, "dev_submitted_pr", boss_pr_url)
            _resolve_pending_stop_events_for_run(store, run_id, "build_")
            logger.info("SimHITL: BossBot escalation-submitted PR for build run %s", run_id)
            _post_to_webhook(
                webhook_url,
                f"🤖 **DBAI-BossBot** (escalation override) submitted PR for build run `{run_id[-16:]}`\n"
                f"Checkpoint: `dev_submitted_pr` → `{boss_pr_url}`",
            )
            build_count += 1

        elif status in _BUILD_REVIEW_STATUSES:
            store.set_build_resume_pending(run_id, "pr_review_decision", "approve")
            _resolve_pending_stop_events_for_run(store, run_id, "build_")
            logger.info("SimHITL: BossBot escalation-approved PR review for build run %s", run_id)
            _post_to_webhook(
                webhook_url,
                f"🤖 **DBAI-BossBot** (escalation override) approved PR review for build run `{run_id[-16:]}`\n"
                f"Checkpoint: `pr_review_decision` → `approve`",
            )
            build_count += 1

    # ── Production runs ─────────────────────────────────────────────────────────

    for production_state in store.list_production_runs():
        run_id = production_state.production_run_id
        status = _status_str(production_state.workflow_status)

        # Skip if orchestrator hasn't started yet (empty audit_log).
        if len(production_state.audit_log) == 0:
            continue

        # Skip if a human response is already queued.
        if store.get_production_resume_pending(run_id) is not None:
            continue

        # Boss only acts on checkpoints the SLA timer already escalated.
        if not _checkpoint_is_escalated(checkpoint_directory, run_id, _PRODUCTION_CHECKPOINT_PREFIX):
            continue

        if status in _PRODUCTION_VERIFY_STATUSES:
            store.set_production_resume_pending(run_id, "production_verified", "verified")
            _resolve_pending_stop_events_for_run(
                store, getattr(production_state, "build_run_id", None), "production_"
            )
            logger.info("SimHITL: BossBot escalation-verified production run %s", run_id)
            _post_to_webhook(
                webhook_url,
                f"🤖 **DBAI-BossBot** (escalation override) verified production run `{run_id[-16:]}`\n"
                f"Checkpoint: `production_verified` → `verified`",
            )
            production_count += 1

    return {"build_auto_responded": build_count, "production_auto_responded": production_count}


def run_sim_hitl_pass(
    store: AdminConsoleStore,
    webhook_url: str = "",
    checkpoint_directory: str | None = None,
) -> dict[str, int]:
    """Backward-compatible wrapper — calls primary_pass only (responds to everything)."""
    return run_sim_hitl_primary_pass(store, webhook_url, checkpoint_directory)


def run_sim_hitl_if_enabled(
    store: AdminConsoleStore,
    checkpoint_directory: str | None = None,
    webhook_url: str = "",
) -> dict[str, int]:
    """Resolve build/production HITL gates in-process when the admin-console SimHITL toggle is on.

    This is what lets a simulated workflow reach production WITHOUT a live Discord gateway bot: the
    build and production runners call this each cycle, and when the operator has "Simulated HITL"
    switched on it auto-submits PRs, approves reviews, and verifies deployments directly in the store
    (the runners already consume those resume-pending decisions). Runs the primary pass for normal
    checkpoints and the escalation pass for any already-escalated ones, so neither the happy path nor
    an SLA-escalated checkpoint can stall.

    No-op (returns zero counts) when the toggle is off, so real human-in-the-loop testing is
    unaffected. Reads the toggle live each call, mirroring the Discord bot, so an operator can switch
    simulated/real HITL from the console with no runner restart. Fails safe on any error.
    """
    empty_counts = {"build_auto_responded": 0, "production_auto_responded": 0}
    try:
        # Imported lazily so this module does not pull in the Discord SDK at import time.
        from discord_hitl_bot import is_sim_hitl_response_enabled

        if not is_sim_hitl_response_enabled(store):
            return empty_counts

        primary_counts = run_sim_hitl_primary_pass(store, webhook_url, checkpoint_directory)
        escalation_counts = run_sim_hitl_escalation_pass(store, webhook_url, checkpoint_directory)
        return {
            "build_auto_responded": primary_counts.get("build_auto_responded", 0)
            + escalation_counts.get("build_auto_responded", 0),
            "production_auto_responded": primary_counts.get("production_auto_responded", 0)
            + escalation_counts.get("production_auto_responded", 0),
        }
    except Exception as sim_hitl_error:
        logger.warning("In-process SimHITL pass failed: %s", sim_hitl_error)
        return empty_counts
