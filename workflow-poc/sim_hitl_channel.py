"""Channel-based SimHITL — the simulated human POSTS a real, visible message (CA Phase 3).

SimHITL exists to *simulate a human in the loop*, and the demo illusion only holds if the simulated
human genuinely posts a message into the comms channel — exactly where a real reviewer would answer.
The original ``sim_hitl.py`` short-circuits that: it writes the resolution straight into the store's
``resume_pending`` columns and posts only a cosmetic FYI, so the "human response" never actually flows
through the channel.

``ChannelSimHitl`` fixes that. For each paused, unanswered checkpoint it posts a **visible decision
message** (carrying the checkpoint id and a parseable decision) through a ``CommsSender`` — which can
be the comms MCP server's ``comms_post_message`` tool, so this works on any platform — and writes
**nothing** to the store. The workflow then advances only because the Phase-1
``resolve_pending_checkpoints`` resolver reads that message back through a ``HumanResponseChannel``,
the identical inbound path a real human's reply takes. SimHITL becomes indistinguishable from a real
human at the seam: it posts, the channel carries it, the resolver resolves.

This module is comms-agnostic by construction (it only knows ``CommsSender.post``) and does not embed
any platform SDK. Cutting the live runner over from store-injection to this post-and-resolve loop —
and retiring the heavy gateway bots — is a live-verified follow-on; this lands the mechanism and pins
the round trip with contract tests.
"""

from __future__ import annotations

import logging
from typing import Optional

from admin_console_store import AdminConsoleStore
from build_production_discord_bridge import _extract_checkpoint_id, _status_str
from comms_mcp_server import CommsSender

logger = logging.getLogger(__name__)

# Workflow status values that mean "paused at a HITL checkpoint" (mirrors sim_hitl / the resolver).
_BUILD_DEV_STATUSES = {"WAITING_DEV", "IMPLEMENTATION_TRACKING"}
_BUILD_REVIEW_STATUSES = {"WAITING_PR_REVIEW", "PR_REVIEW"}
_PRODUCTION_VERIFY_STATUSES = {"VERIFYING_PRODUCTION"}


def _dev_message(checkpoint_id: str, run_id: str, persona: str) -> str:
    """A visible 'PR ready' message — the resolver extracts the URL as the dev_submitted_pr value."""
    pr_url = f"https://github.com/sim-hitl/pr/auto-{run_id[-8:]}"
    return f"{persona}: PR ready for review — {pr_url}\n(checkpoint {checkpoint_id})"


def _review_message(checkpoint_id: str, persona: str) -> str:
    """A visible approval — the resolver maps any positive reply to pr_review_decision=approve."""
    return f"{persona}: approve — looks good, ship it\n(checkpoint {checkpoint_id})"


def _production_message(checkpoint_id: str, persona: str) -> str:
    """A visible verification — the resolver maps this to production_verified=verified."""
    return f"{persona}: verified — production looks healthy\n(checkpoint {checkpoint_id})"


class ChannelSimHitl:
    """Post simulated-human decisions as visible channel messages (no store injection).

    Stateful only to avoid re-posting the same checkpoint each poll cycle: once a visible message is
    posted for a checkpoint, the resolver resolves it on its next pass (setting ``resume_pending``),
    after which this responder skips it anyway — the in-memory guard just prevents duplicate visible
    messages in the window before the resolver runs.
    """

    def __init__(
        self,
        sender: CommsSender,
        platform: str = "discord",
        webhook_url: str = "",
        persona: str = "DBAI-TestBot",
    ):
        self._sender = sender
        self._platform = platform
        self._webhook_url = webhook_url
        self._persona = persona
        self._posted_checkpoints: set[str] = set()

    def _post(self, checkpoint_id: str, text: str) -> bool:
        """Post a visible message once per checkpoint; record it so we never double-post."""
        if checkpoint_id in self._posted_checkpoints:
            return False
        delivered = self._sender.post(self._platform, self._webhook_url, text)
        if delivered:
            self._posted_checkpoints.add(checkpoint_id)
            logger.info(
                "ChannelSimHitl: %s posted a visible decision to %s for checkpoint %s",
                self._persona,
                self._platform,
                checkpoint_id,
            )
        return delivered

    def run_pass(self, store: AdminConsoleStore) -> dict[str, int]:
        """Post visible decision messages for every paused, unanswered checkpoint.

        Returns ``{"build_posted": n, "production_posted": n}``. Writes nothing to the store — the
        resolver advances the workflow by reading these messages back through a HumanResponseChannel.
        """
        build_posted = 0
        production_posted = 0

        # ── Build runs ──────────────────────────────────────────────────────────
        for build_state in store.list_build_runs():
            run_id = build_state.build_run_id
            status = _status_str(build_state.workflow_status)

            if build_state.assigned_developer is None:
                continue  # orchestrator hasn't started yet
            if store.get_build_resume_pending(run_id) is not None:
                continue  # already answered
            if status not in _BUILD_DEV_STATUSES | _BUILD_REVIEW_STATUSES:
                continue

            checkpoint_id = _extract_checkpoint_id(build_state.audit_log)
            if not checkpoint_id:
                continue

            if status in _BUILD_DEV_STATUSES:
                message = _dev_message(checkpoint_id, run_id, self._persona)
            else:
                message = _review_message(checkpoint_id, self._persona)

            if self._post(checkpoint_id, message):
                build_posted += 1

        # ── Production runs ─────────────────────────────────────────────────────
        for production_state in store.list_production_runs():
            run_id = production_state.production_run_id
            status = _status_str(production_state.workflow_status)

            if len(production_state.audit_log) == 0:
                continue  # orchestrator hasn't started yet
            if store.get_production_resume_pending(run_id) is not None:
                continue  # already answered
            if status not in _PRODUCTION_VERIFY_STATUSES:
                continue

            checkpoint_id = _extract_checkpoint_id(production_state.audit_log)
            if not checkpoint_id:
                continue

            message = _production_message(checkpoint_id, self._persona)
            if self._post(checkpoint_id, message):
                production_posted += 1

        return {"build_posted": build_posted, "production_posted": production_posted}
