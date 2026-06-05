"""
Discord reply bridge for build and production workflow HITL checkpoints.

Polls one or more Discord channels for replies to HITL checkpoint notifications
and resolves the corresponding build/production runs via the admin-console store's
resume_pending mechanism — so build_workflow_runner and production_workflow_runner
advance automatically when a bot (or human) replies in Discord.

Architecture
────────────
All HITL notifications (intake, build, production) go to the primary Discord
channel (poc-chat) via the configured HITLCoordinator notification adapter.

  poc-chat:
    DBAI-TestBot reads the notification and either replies (normal path) or
    stays silent until the SLA fires (escalation test path).

  When SLA fires:
    The runner posts an escalation alert to poc-escalation-chat (via the
    escalation_channel_webhook_url in ConversationPolicyConfig).

    Boss Nass reads the escalation alert in poc-escalation-chat and replies
    with the approval decision, resolving the run.

This bridge polls both channels, matches replies to run checkpoint IDs, and
calls set_build_resume_pending / set_production_resume_pending so the runner
picks up the response on its next 15-second poll cycle.

Reply formats expected from DBAI-TestBot / Boss Nass
────────────────────────────────────────────────────
  build_waiting_dev         → a GitHub/GitLab PR URL (any https:// URL)
  build_waiting_pr_review   → "approve" | "reject_code" | "reject_requirements"
  production_verification   → "verified" | "issue_found"

The Discord notification message (admin_console_notifications.py) now includes
these instructions explicitly so the bots know what to reply.

Configuration (environment variables)
──────────────────────────────────────
  DISCORD_BOT_TOKEN              — bot token for reading poc-chat (DBAI-TestBot's token)
  DISCORD_CHANNEL_ID             — numeric ID of poc-chat
  BOSS_NASS_BOT_TOKEN            — Boss Nass's bot token (if different); falls back to DISCORD_BOT_TOKEN
  DISCORD_ESCALATION_CHANNEL_ID  — numeric ID of poc-escalation-chat
  DISCORD_TEST_ALLOW_BOT_REPLIES — set to "true" to accept replies from bot accounts
"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from typing import Optional

import requests

from admin_console_store import AdminConsoleStore
from human_response_channel import HumanResponseChannel
from discord_identity import (
    EXPECTED_BOSSBOT_USERNAME,
    EXPECTED_TESTBOT_USERNAME,
    is_sim_hitl_mode,
    verify_bot_identity,
)

logger = logging.getLogger(__name__)

DISCORD_API_BASE = "https://discord.com/api/v10"
_FETCH_LIMIT = 50
_REQUEST_TIMEOUT = 10.0

# Regex to extract a checkpoint ID from audit log text OR a Discord notification. The optional
# backtick lets it match both the plain audit-log form ("Checkpoint: id") and the Discord
# message form ("Checkpoint: `id`").
_CHECKPOINT_ID_RE = re.compile(r"Checkpoint:\s*`?([A-Za-z0-9_]+)")
# URL pattern for PR submissions.
_URL_RE = re.compile(r"https?://\S+")

# Status values that mean "waiting at a HITL checkpoint".
_BUILD_DEV_STATUSES = {"WAITING_DEV", "IMPLEMENTATION_TRACKING"}
_BUILD_REVIEW_STATUSES = {"WAITING_PR_REVIEW", "PR_REVIEW"}
_PRODUCTION_VERIFY_STATUSES = {"VERIFYING_PRODUCTION"}


def _status_str(status: object) -> str:
    return getattr(status, "value", str(status))


# ── Decision parsers ──────────────────────────────────────────────────────────


def _parse_pr_url(content: str) -> str:
    """Extract the first URL from a message, falling back to a placeholder."""
    match = _URL_RE.search(content)
    return match.group(0) if match else content.strip()


def _parse_pr_review_decision(content: str) -> str:
    """Map free-text reply to a valid pr_review_decision value."""
    lower = content.strip().lower()
    if "reject_requirements" in lower:
        return "reject_requirements"
    if "reject_code" in lower or "reject" in lower:
        return "reject_code"
    return "approve"  # any positive reply (approve, lgtm, looks good, etc.)


def _parse_production_decision(content: str) -> str:
    """Map free-text reply to verified or issue_found."""
    lower = content.strip().lower()
    if any(kw in lower for kw in ("issue_found", "issue found", "fail", "defect", "problem", "no")):
        return "issue_found"
    return "verified"


# ── Channel fetch helpers ─────────────────────────────────────────────────────


def _fetch_messages(bot_token: str, channel_id: str) -> list[dict]:
    """Return the most recent messages from a Discord channel."""
    response = requests.get(
        f"{DISCORD_API_BASE}/channels/{channel_id}/messages",
        headers={"Authorization": f"Bot {bot_token}"},
        params={"limit": _FETCH_LIMIT},
        timeout=_REQUEST_TIMEOUT,
    )
    response.raise_for_status()
    return list(response.json())


def _resolve_own_bot_user_id(bot_token: str) -> Optional[str]:
    """Return the Discord user ID for this bot token (to prevent self-reply loops)."""
    try:
        response = requests.get(
            f"{DISCORD_API_BASE}/users/@me",
            headers={"Authorization": f"Bot {bot_token}"},
            timeout=_REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        return str(response.json().get("id") or "")
    except Exception as fetch_error:
        logger.warning("Could not resolve bot user ID: %s", fetch_error)
        return None


def _find_reply_for_checkpoint(
    messages: list[dict],
    checkpoint_id: str,
    own_bot_user_id: Optional[str],
    allow_bot_replies: bool,
) -> Optional[dict]:
    """Return the first message that references checkpoint_id, or None.

    Matches by:
    - Checkpoint ID appearing in the message body
    - Checkpoint ID appearing in the referenced (replied-to) message body
      (Discord's native reply threading puts the parent message in message_reference)
    """
    for msg in messages:
        author = msg.get("author") or {}
        author_id = str(author.get("id") or "")
        is_bot = bool(author.get("bot"))

        if is_bot:
            # Self-reply exclusion is only meaningful when the reader token also POSTS
            # to the channel. This bridge never posts to Discord (it writes resolutions
            # to the store), so a message authored by the read token is not a loop risk.
            # In SimHITL mode the escalation channel is read with DBAI-BossBot's own token
            # AND DBAI-BossBot is the responder — applying self-exclusion here would skip
            # exactly the reply we need. So skip the self-check when bot replies are allowed.
            if not allow_bot_replies:
                if own_bot_user_id and author_id == own_bot_user_id:
                    continue  # never accept self-replies in human-responder (production) mode
                continue  # in production, ignore all bot messages — humans are the responders
            # Top-level bot posts are notifications (they carry the checkpoint id but are not
            # answers); only threaded replies (message_reference set) are real responses.
            if not msg.get("message_reference"):
                continue

        content = str(msg.get("content") or "")
        ref_content = str((msg.get("referenced_message") or {}).get("content") or "")
        cid_lower = checkpoint_id.lower()

        if cid_lower not in content.lower() and cid_lower not in ref_content.lower():
            continue

        return msg

    # U5: no checkpoint-id-bearing reply found. Fall back to a human's *natural* standalone
    # message (no Discord "Reply", no id quoted) — the common case where someone just types
    # "verified" or "approve" in the channel after the prompt.
    return _find_standalone_human_reply(messages, checkpoint_id)


# Decision-ish words that mark a free-text message as an actual checkpoint response (so the
# U5 fallback never mistakes unrelated channel chatter for a decision). PR submissions arrive
# as a URL, so a bare link also counts.
_DECISION_KEYWORDS = (
    "approve", "approved", "lgtm", "looks good", "ship it", "ship", "merge",
    "reject", "reject_code", "reject_requirements",
    "verified", "verify", "issue_found", "issue found", "issue",
    "fail", "failed", "defect", "problem", "broken", "yes", "no",
)


def _looks_like_decision(content: str) -> bool:
    """Return True when free text reads like a checkpoint response, not idle chatter."""
    lower = content.strip().lower()
    if not lower:
        return False
    if _URL_RE.search(content):
        return True  # a PR URL is a dev-checkpoint response
    return any(keyword in lower for keyword in _DECISION_KEYWORDS)


def _find_standalone_human_reply(messages: list[dict], checkpoint_id: str) -> Optional[dict]:
    """Match a human's plain standalone reply to the checkpoint when no id is quoted (U5).

    Discord returns messages newest-first. A standalone reply only counts when it was posted
    *after* this checkpoint's notification (a lower index) AND no *other* checkpoint was
    prompted in between — that guarantees a single ambiguous "approve" resolves only the most
    recent pending checkpoint instead of every open one. Only non-bot, non-threaded messages
    that read like a decision qualify.
    """
    cid_lower = checkpoint_id.lower()
    notification_index = next(
        (index for index, msg in enumerate(messages)
         if cid_lower in str(msg.get("content") or "").lower()),
        None,
    )
    if notification_index is None:
        return None  # this checkpoint was never announced in this channel

    for human_index, msg in enumerate(messages[:notification_index]):
        author = msg.get("author") or {}
        if bool(author.get("bot")):
            continue  # bots respond via threaded replies, handled by the strict pass
        if msg.get("message_reference"):
            continue  # threaded replies are handled above
        if not _looks_like_decision(str(msg.get("content") or "")):
            continue
        # Bail if a DIFFERENT checkpoint was prompted between this reply and our notification —
        # that newer checkpoint owns the reply, not this one.
        messages_in_between = messages[human_index + 1:notification_index]
        has_intervening_checkpoint = any(
            other_id.lower() != cid_lower
            for between_msg in messages_in_between
            for other_id in _CHECKPOINT_ID_RE.findall(str(between_msg.get("content") or ""))
        )
        if has_intervening_checkpoint:
            continue
        return msg

    return None


# ── Audit log helpers ─────────────────────────────────────────────────────────


def _extract_checkpoint_id(audit_log: list) -> Optional[str]:
    """Parse the most recent checkpoint ID from a run's audit_log."""
    try:
        audit_str = json.dumps(audit_log)
    except Exception:
        return None
    matches = _CHECKPOINT_ID_RE.findall(audit_str)
    return matches[-1] if matches else None


# ── Platform-agnostic checkpoint resolver ──────────────────────────────────────


def resolve_pending_checkpoints(
    store: AdminConsoleStore,
    channel: HumanResponseChannel,
) -> dict[str, int]:
    """Resolve build/production HITL checkpoints using ANY comms platform.

    This is the inbound HITL logic with Discord factored out: it iterates the paused build and
    production runs, asks the supplied ``channel`` whether a human has replied to each run's
    checkpoint (``channel.fetch_reply``), normalizes the reply into a workflow decision, and writes
    it to the store's ``resume_pending`` so the runner advances on its next poll. Because it depends
    only on ``HumanResponseChannel``, Discord / Teams / Webex / an MCP-backed channel all work
    unchanged — the platform lives entirely behind ``fetch_reply``.

    Returns ``{"build_resolved": n, "production_resolved": n, "errors": n}``.
    """
    build_resolved = 0
    production_resolved = 0
    errors = 0

    # ── Build runs ────────────────────────────────────────────────────────────
    for build_state in store.list_build_runs():
        run_id = build_state.build_run_id
        status = _status_str(build_state.workflow_status)

        if build_state.assigned_developer is None:
            continue  # orchestrator hasn't started yet
        if store.get_build_resume_pending(run_id) is not None:
            continue  # response already queued
        if status not in _BUILD_DEV_STATUSES | _BUILD_REVIEW_STATUSES:
            continue

        checkpoint_id = _extract_checkpoint_id(build_state.audit_log)
        if not checkpoint_id:
            continue

        reply_content = channel.fetch_reply(checkpoint_id)
        if not reply_content:
            continue

        try:
            if status in _BUILD_DEV_STATUSES:
                pr_url = _parse_pr_url(reply_content)
                store.set_build_resume_pending(run_id, "dev_submitted_pr", pr_url)
                logger.info("Checkpoint resolver: resolved WAITING_DEV for %s → PR=%s", run_id, pr_url)
            else:
                decision = _parse_pr_review_decision(reply_content)
                store.set_build_resume_pending(run_id, "pr_review_decision", decision)
                logger.info("Checkpoint resolver: resolved WAITING_PR_REVIEW for %s → %s", run_id, decision)
            build_resolved += 1
        except Exception as resolve_error:
            logger.warning("Checkpoint resolver: failed to resolve build run %s: %s", run_id, resolve_error)
            errors += 1

    # ── Production runs ─────────────────────────────────────────────────────────
    for production_state in store.list_production_runs():
        run_id = production_state.production_run_id
        status = _status_str(production_state.workflow_status)

        if len(production_state.audit_log) == 0:
            continue  # orchestrator hasn't started yet
        if store.get_production_resume_pending(run_id) is not None:
            continue  # response already queued
        if status not in _PRODUCTION_VERIFY_STATUSES:
            continue

        checkpoint_id = _extract_checkpoint_id(production_state.audit_log)
        if not checkpoint_id:
            continue

        reply_content = channel.fetch_reply(checkpoint_id)
        if not reply_content:
            continue

        try:
            decision = _parse_production_decision(reply_content)
            store.set_production_resume_pending(run_id, "production_verified", decision)
            logger.info("Checkpoint resolver: resolved VERIFYING_PRODUCTION for %s → %s", run_id, decision)
            production_resolved += 1
        except Exception as resolve_error:
            logger.warning("Checkpoint resolver: failed to resolve production run %s: %s", run_id, resolve_error)
            errors += 1

    return {"build_resolved": build_resolved, "production_resolved": production_resolved, "errors": errors}


# ── Bridge ────────────────────────────────────────────────────────────────────


class BuildProductionDiscordBridge:
    """Poll Discord channels and resolve build/production HITL checkpoints.

    Instantiate once per runner and call poll_and_resolve() each poll cycle.
    """

    def __init__(
        self,
        primary_bot_token: str,
        primary_channel_id: str,
        store: AdminConsoleStore,
        escalation_bot_token: str = "",
        escalation_channel_id: str = "",
        allow_bot_replies: bool = True,
    ):
        self._primary_token = primary_bot_token
        self._primary_channel = primary_channel_id
        self._store = store
        self._escalation_token = escalation_bot_token or primary_bot_token
        self._escalation_channel = escalation_channel_id
        self._allow_bot_replies = allow_bot_replies
        # Lazily resolved — avoid API calls at construction time.
        self._primary_own_id: Optional[str] = None
        self._escalation_own_id: Optional[str] = None

    def _get_primary_own_id(self) -> Optional[str]:
        if self._primary_own_id is None:
            self._primary_own_id = _resolve_own_bot_user_id(self._primary_token)
        return self._primary_own_id

    def _get_escalation_own_id(self) -> Optional[str]:
        if self._escalation_own_id is None:
            self._escalation_own_id = _resolve_own_bot_user_id(self._escalation_token)
        return self._escalation_own_id

    def fetch_reply(self, checkpoint_id: str) -> Optional[str]:
        """Return a human's Discord reply for this checkpoint, or None — the HumanResponseChannel API.

        This is the one method the platform-agnostic ``resolve_pending_checkpoints`` depends on, so
        the Discord bridge plugs into the same resolver as any future Teams/Webex/MCP channel.
        """
        return self._search_for_reply(checkpoint_id)

    def _search_for_reply(self, checkpoint_id: str) -> Optional[str]:
        """Search primary then escalation channel for a reply to this checkpoint.

        Returns the message content string if found, else None.
        """
        # Primary channel (poc-chat — DBAI-TestBot)
        try:
            msgs = _fetch_messages(self._primary_token, self._primary_channel)
            match = _find_reply_for_checkpoint(
                msgs, checkpoint_id, self._get_primary_own_id(), self._allow_bot_replies
            )
            if match:
                logger.info(
                    "Discord bridge: reply found in primary channel for checkpoint %s by %s",
                    checkpoint_id,
                    (match.get("author") or {}).get("username", "unknown"),
                )
                return str(match.get("content") or "")
        except Exception as primary_error:
            logger.warning("Discord bridge: primary channel fetch failed: %s", primary_error)

        # Escalation channel (poc-escalation-chat — Boss Nass)
        if self._escalation_channel:
            try:
                msgs = _fetch_messages(self._escalation_token, self._escalation_channel)
                match = _find_reply_for_checkpoint(
                    msgs, checkpoint_id, self._get_escalation_own_id(), self._allow_bot_replies
                )
                if match:
                    logger.info(
                        "Discord bridge: reply found in escalation channel for checkpoint %s by %s",
                        checkpoint_id,
                        (match.get("author") or {}).get("username", "Boss Nass"),
                    )
                    return str(match.get("content") or "")
            except Exception as esc_error:
                logger.warning("Discord bridge: escalation channel fetch failed: %s", esc_error)

        return None

    def poll_and_resolve(self) -> dict[str, int]:
        """One pass: scan pending runs, read Discord replies, resolve any that have a reply.

        Delegates to the platform-agnostic ``resolve_pending_checkpoints``, passing itself as the
        ``HumanResponseChannel`` (this bridge reads Discord). The resolution logic is shared with
        every other channel; only the ``fetch_reply`` transport is Discord-specific.

        Returns {"build_resolved": n, "production_resolved": n, "errors": n}.
        """
        return resolve_pending_checkpoints(self._store, self)


# ── Factory ───────────────────────────────────────────────────────────────────


def build_discord_bridge_from_environment(store: AdminConsoleStore) -> Optional[BuildProductionDiscordBridge]:
    """Create a bridge from environment variables, or None when Discord is not configured.

    Required env vars:
      DISCORD_BOT_TOKEN        — bot token (DBAI-TestBot) for reading poc-chat
      DISCORD_CHANNEL_ID       — numeric channel ID for poc-chat

    Optional env vars (for escalation HITL via DBAI-BossBot):
      BOSS_NASS_BOT_TOKEN            — explicit escalation bot token
      DBAI_BOSSBOT                   — Forge Vault auto-inject alias for DBAI-BossBot (preferred)
                                       Precedence: BOSS_NASS_BOT_TOKEN > DBAI_BOSSBOT > DISCORD_BOT_TOKEN
      DISCORD_ESCALATION_CHANNEL_ID  — numeric channel ID for poc-escalation-chat (1510437633455558717)
      DISCORD_TEST_ALLOW_BOT_REPLIES — "true" to accept bot replies (needed for DBAI-TestBot/DBAI-BossBot)
    """
    # Resolve DBAI-TestBot's token by preference: vault-injected DBAI_TESTBOT, then the team.env
    # DISCORD_TEST_BOT_TOKEN (also DBAI-TestBot), then the legacy DISCORD_BOT_TOKEN (which has
    # historically carried a stale/wrong GithubLink token).
    bot_token = (
        os.getenv("DBAI_TESTBOT", "").strip()
        or os.getenv("DISCORD_TEST_BOT_TOKEN", "").strip()
        or os.getenv("DISCORD_BOT_TOKEN", "").strip()
    )
    channel_id = os.getenv("DISCORD_CHANNEL_ID", "").strip()
    if not bot_token or not channel_id:
        logger.debug(
            "Discord bridge not configured — set DBAI_TESTBOT (or DISCORD_BOT_TOKEN) and DISCORD_CHANNEL_ID to enable."
        )
        return None

    # Fail fast in SimHITL mode if the primary/escalation tokens are not the expected bots —
    # a wrong identity (e.g. a leftover GithubLink bot) must stop the run, not silently read
    # and post under the wrong account.
    if is_sim_hitl_mode():
        verify_bot_identity(bot_token, EXPECTED_TESTBOT_USERNAME, fail_fast=True)

    # In SimHITL mode the build/production decisions (PR URL, approve, verified) are posted by the
    # DBAI-TestBot / DBAI-BossBot — bots — so the bridge MUST accept bot replies or build_waiting_dev /
    # PR-review / production-verify checkpoints never resolve. SimHITL mode is authoritative (matching
    # the runner and the intake reply bridge); the env var stays an explicit override for non-SimHITL.
    allow_bot_replies = is_sim_hitl_mode() or os.getenv("DISCORD_TEST_ALLOW_BOT_REPLIES", "").lower() in ("1", "true", "yes")

    # Resolve escalation bot token: explicit env var > vault entries > primary bot token.
    escalation_bot_token = (
        os.getenv("BOSS_NASS_BOT_TOKEN", "").strip()
        or os.getenv("DBAI_BOSSBOT", "").strip()
        or bot_token
    )
    if is_sim_hitl_mode() and escalation_bot_token != bot_token:
        verify_bot_identity(escalation_bot_token, EXPECTED_BOSSBOT_USERNAME, fail_fast=True)

    # Escalation channel ID — hardcoded default is poc-escalation-chat; override via env var.
    escalation_channel_id = (
        os.getenv("DISCORD_ESCALATION_CHANNEL_ID", "").strip()
        or "1510437633455558717"
    )

    bridge = BuildProductionDiscordBridge(
        primary_bot_token=bot_token,
        primary_channel_id=channel_id,
        store=store,
        escalation_bot_token=escalation_bot_token,
        escalation_channel_id=escalation_channel_id,
        allow_bot_replies=allow_bot_replies,
    )
    # Determine which escalation token source is active for logging.
    escalation_source = (
        "BOSS_NASS_BOT_TOKEN (explicit)"
        if os.getenv("BOSS_NASS_BOT_TOKEN")
        else "DBAI_BOSSBOT (vault auto-inject)" if os.getenv("DBAI_BOSSBOT")
        else "DISCORD_BOT_TOKEN (fallback)"
    )
    logger.info(
        "Discord bridge configured: primary_channel=%s escalation_channel=%s escalation_token_source=%s allow_bot_replies=%s",
        channel_id,
        escalation_channel_id,
        escalation_source,
        allow_bot_replies,
    )
    return bridge
