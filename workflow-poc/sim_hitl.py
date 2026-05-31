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

Simulated responses per checkpoint:
  WAITING_DEV  (build)       → dev_submitted_pr   / fake PR URL
  WAITING_PR_REVIEW (build)  → pr_review_decision / approve
  VERIFYING_PRODUCTION       → production_verified / verified

Toggle: admin console Runtime → Conversation Policy → Simulate HITL Responses.
The webhook URL is stored in ConversationPolicyConfig.sim_hitl_webhook_url.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

import requests

from admin_console_store import AdminConsoleStore

logger = logging.getLogger(__name__)

# Workflow status values that mean "paused at a HITL checkpoint".
_BUILD_DEV_STATUSES = {"WAITING_DEV", "IMPLEMENTATION_TRACKING"}
_BUILD_REVIEW_STATUSES = {"WAITING_PR_REVIEW", "PR_REVIEW"}
_PRODUCTION_VERIFY_STATUSES = {"VERIFYING_PRODUCTION"}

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


def run_sim_hitl_pass(
    store: AdminConsoleStore,
    webhook_url: str = "",
) -> dict[str, int]:
    """Scan the store for HITL-paused runs and inject simulated responses.

    Called once per poll cycle from each runner when SimHITL is enabled.
    Returns a summary dict: {"build_auto_responded": n, "production_auto_responded": n}.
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

        if status in _BUILD_DEV_STATUSES:
            fake_pr_url = f"https://github.com/sim-hitl/pr/auto-{run_id[-8:]}"
            store.set_build_resume_pending(run_id, "dev_submitted_pr", fake_pr_url)
            logger.info("SimHITL: auto-submitted PR for build run %s", run_id)
            _post_to_webhook(
                webhook_url,
                f"🤖 **SimHITL** auto-submitted PR for build run `{run_id[-16:]}`\n"
                f"Checkpoint: `dev_submitted_pr` → `{fake_pr_url}`",
            )
            build_count += 1

        elif status in _BUILD_REVIEW_STATUSES:
            store.set_build_resume_pending(run_id, "pr_review_decision", "approve")
            logger.info("SimHITL: auto-approved PR review for build run %s", run_id)
            _post_to_webhook(
                webhook_url,
                f"🤖 **SimHITL** auto-approved PR review for build run `{run_id[-16:]}`\n"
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

        if status in _PRODUCTION_VERIFY_STATUSES:
            store.set_production_resume_pending(run_id, "production_verified", "verified")
            logger.info("SimHITL: auto-verified production run %s", run_id)
            _post_to_webhook(
                webhook_url,
                f"🤖 **SimHITL** auto-verified production run `{run_id[-16:]}`\n"
                f"Checkpoint: `production_verified` → `verified`",
            )
            production_count += 1

    return {"build_auto_responded": build_count, "production_auto_responded": production_count}
