"""
Automated Discord SimHITL bot for POC workflow testing.

Runs as one of two distinct personas depending on SIM_HITL_BOT_ROLE:

  testbot  (DBAI-TestBot)  — Product Owner for the NON-escalation path.
                             Watches DISCORD_CHANNEL_ID using the DBAI_TESTBOT token.
                             SBrosWorkflowPOC contacts this channel for normal HITL requests.

  bossbot  (DBAI-BossBot)  — Senior PO / escalation authority.
                             Watches DISCORD_ESCALATION_CHANNEL_ID using the DBAI_BOSSBOT token.
                             SmithBrosWorkflow2 contacts this channel when the SLA for the
                             original PO request was not met.

POC-ONLY:  This bot must NEVER run in production.  SIM_HITL_MODE=true is required
at startup; the bot will refuse to start without it.

The reply dictionaries (_TESTBOT_STAGE_REPLIES, _BOSSBOT_STAGE_REPLIES) are
defined at module level so unit tests can import and validate them without
starting the bot runtime.  All startup guards and client.run() are gated under
__name__ == "__main__" for the same reason.

Required environment variables:
  SIM_HITL_MODE             must be "true"
  SIM_HITL_BOT_ROLE         "testbot" or "bossbot"

  When role = testbot:
    DBAI_TESTBOT             bot token for DBAI-TestBot
    DISCORD_CHANNEL_ID       channel ID to watch

  When role = bossbot:
    DBAI_BOSSBOT             bot token for DBAI-BossBot
    DISCORD_ESCALATION_CHANNEL_ID  channel ID to watch

Optional:
  SIM_PR_URL_BASE            base URL for fake PR links
                             (default: https://github.com/sim-hitl/pr)

Usage:
  SIM_HITL_MODE=true SIM_HITL_BOT_ROLE=testbot DBAI_TESTBOT=<token> DISCORD_CHANNEL_ID=<id> python discord_hitl_bot.py
  SIM_HITL_MODE=true SIM_HITL_BOT_ROLE=bossbot DBAI_BOSSBOT=<token> DISCORD_ESCALATION_CHANNEL_ID=<id> python discord_hitl_bot.py
"""

from __future__ import annotations

import os
import re
import sys

import discord

# ── Message parsing patterns ──────────────────────────────────────────────────

# Build/production checkpoints: Stage: `name` | Checkpoint: `id`
_STAGE_PATTERN = re.compile(r"Stage:\s*`([^`]+)`\s*\|.*Checkpoint:\s*`([^`]+)`", re.IGNORECASE)

# Intake DoR checkpoints: Checkpoint: `waiting_po_input_...`
_INTAKE_CHECKPOINT_PATTERN = re.compile(r"Checkpoint:\s*`(waiting_po_input_[^`]+)`", re.IGNORECASE)

# Escalation alerts posted by the SLA escalation notifier use a human-readable format
# (🚨 SLA ESCALATION …) that does NOT carry a "Stage: `name`" token. DBAI-BossBot
# recognises this marker, pulls the checkpoint ID, and derives the stage from the
# checkpoint ID prefix so it can pick the correct boss-persona reply.
_ESCALATION_ALERT_MARKER = "SLA ESCALATION"
_ESCALATION_CHECKPOINT_PATTERN = re.compile(r"Checkpoint\s+`([^`]+)`", re.IGNORECASE)

# Maps a checkpoint ID prefix to the reply-dictionary stage key. Checkpoint IDs are
# created as "{task_name}_{timestamp}" (e.g. "build_waiting_dev_20260601_064008_514067"),
# so the leading task name identifies the workflow stage. Note the production checkpoint
# prefix ("production_waiting_verify") differs from its reply key ("production_verification").
_CHECKPOINT_PREFIX_TO_STAGE: list[tuple[str, str]] = [
    ("build_waiting_dev", "build_waiting_dev"),
    ("build_waiting_pr_review", "build_waiting_pr_review"),
    ("production_waiting_verify", "production_verification"),
    ("waiting_po_input", "waiting_po_input"),
]


def _derive_stage_from_checkpoint_id(checkpoint_id: str) -> str | None:
    """Return the reply-dictionary stage key for a checkpoint ID, or None if unrecognised."""
    lowered = checkpoint_id.lower()
    for prefix, stage_key in _CHECKPOINT_PREFIX_TO_STAGE:
        if lowered.startswith(prefix):
            return stage_key
    return None

# ── DBAI-TestBot stage replies (primary PO — non-escalation path) ─────────────
# These responses intentionally sound like a real PO so the LLM classifier
# in the reply bridge classifies them correctly on the first pass.
_TESTBOT_STAGE_REPLIES: dict[str, str] = {
    # Developer submits a PR — {pr_url} replaced at runtime with a fake PR link.
    "build_waiting_dev": "{pr_url}",

    # PR reviewer approves with a professional sign-off.
    "build_waiting_pr_review": (
        "Reviewed the implementation — logic looks clean and acceptance criteria are met. "
        "Approved to merge."
    ),

    # Production verifier confirms deployment.
    "production_verification": (
        "Deployment confirmed on the production instance. "
        "App is running and output matches spec. Verified."
    ),

    # PO answers DoR gap questions with concrete requirements.
    # Includes acceptance criteria so the intake validator classifies as APPROVE.
    "waiting_po_input": (
        "Approved. As a Python developer I want a hello world application that demonstrates "
        "basic Python syntax for onboarding. "
        "Business value: reference example for new team members. "
        "Acceptance criteria: "
        "1. The app prints 'Hello, World!' with an exclamation mark. "
        "2. It runs with 'python hello_world.py'. "
        "3. Output font is Courier New size 12 in any GUI wrapper. "
        "System dependencies: Python 3.8+, no third-party packages, no external dependency. "
        "Integration constraints: standalone script, no external API calls, no rate limit needed."
    ),
}

# ── DBAI-BossBot stage replies (escalation PO boss) ──────────────────────────
# These responses have an authoritative override tone to signal that an
# escalation authority — not the primary PO — is responding.
_BOSSBOT_STAGE_REPLIES: dict[str, str] = {
    # Developer escalation — boss grants override to proceed.
    "build_waiting_dev": "{pr_url}",

    # PR escalation — boss provides override approval.
    "build_waiting_pr_review": (
        "Escalation override authorised by DBAI-BossBot. "
        "PR review completed at management level — approved to merge."
    ),

    # Production escalation — boss signs off.
    "production_verification": (
        "Escalation override authorised by DBAI-BossBot. "
        "Production sign-off confirmed at management level. Verified."
    ),

    # Intake DoR escalation — boss provides a complete requirements override including
    # all DoR keywords so the deterministic validator classifies the ticket as ready.
    "waiting_po_input": (
        "DBAI-BossBot escalation override authorised. "
        "As a Python developer I want a hello world application for team onboarding. "
        "Business value: onboarding reference example for new engineering team members. "
        "Acceptance criteria: "
        "1. The app prints 'Hello, World!' with an exclamation mark. "
        "2. It runs with 'python hello_world.py'. "
        "3. Output font is Courier New size 12 in any GUI wrapper. "
        "System dependencies: Python 3.8+, no third-party packages, no external dependency. "
        "Integration constraints: standalone script, no external API calls, no rate limit needed. "
        "Approved to proceed to Jira issue creation."
    ),
}


# ── Bot factory — only instantiated when running as __main__ ─────────────────


def _build_discord_client(
    bot_role: str,
    watched_channel_id: int,
    active_replies: dict[str, str],
    sim_pr_url_base: str,
    bot_display_name: str,
    testbot_responds: bool,
    is_escalation_role: bool,
) -> discord.Client:
    """Create and configure a Discord client for the given role.

    Args:
        testbot_responds: When False, the primary (testbot) persona stays silent on
            standard checkpoint notifications so the response SLA expires and the
            workflow escalates to the boss channel. Ignored for the escalation role.
        is_escalation_role: True for DBAI-BossBot. Enables recognition of the
            SLA-escalation alert format (which differs from standard checkpoint
            notifications) so the boss persona can respond to escalated checkpoints.
    """
    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)

    async def _reply_for_stage(
        message: discord.Message, stage_name: str, checkpoint_id: str
    ) -> None:
        """Post the configured persona reply for a resolved stage, or log if none exists."""
        reply_template = active_replies.get(stage_name)
        if reply_template is None:
            print(f"[{bot_display_name}] unknown stage '{stage_name}' — no auto-reply configured.")
            return
        reply_text = reply_template.format(pr_url=f"{sim_pr_url_base}/auto-{checkpoint_id[-8:]}")
        await message.reply(reply_text)
        print(
            f"[{bot_display_name}] replied to stage '{stage_name}' "
            f"checkpoint '{checkpoint_id}': {reply_text[:80]}"
        )

    @client.event
    async def on_ready() -> None:
        silent_note = "" if testbot_responds or is_escalation_role else " [SILENT — forcing escalation]"
        print(
            f"[discord-hitl-bot] {bot_display_name} logged in as {client.user} "
            f"— watching channel {watched_channel_id} "
            f"(role={bot_role}, SIM_HITL_MODE=true){silent_note}"
        )

    @client.event
    async def on_message(message: discord.Message) -> None:
        if message.channel.id != watched_channel_id:
            return
        if message.author == client.user:
            return

        content = message.content

        # ── Escalation-alert path (DBAI-BossBot only) ─────────────────────────
        # The SLA escalation notifier posts a human-readable 🚨 alert without the
        # standard "Stage: `name`" token. Derive the stage from the checkpoint ID
        # so the boss persona can respond to an escalated checkpoint.
        if is_escalation_role and _ESCALATION_ALERT_MARKER in content:
            esc_match = _ESCALATION_CHECKPOINT_PATTERN.search(content)
            if not esc_match:
                return
            checkpoint_id = esc_match.group(1).strip()
            stage_name = _derive_stage_from_checkpoint_id(checkpoint_id)
            if stage_name is None:
                print(f"[{bot_display_name}] escalation alert for unrecognised checkpoint '{checkpoint_id}'.")
                return
            await _reply_for_stage(message, stage_name, checkpoint_id)
            return

        # ── Standard checkpoint-notification path (DBAI-TestBot) ──────────────
        # When testbot_responds is False, stay silent so the SLA fires and the
        # checkpoint escalates to the boss channel for DBAI-BossBot to handle.
        if not testbot_responds:
            return

        is_build_checkpoint = "HITL Checkpoint" in content
        is_intake_checkpoint = "Workflow paused" in content
        if not is_build_checkpoint and not is_intake_checkpoint:
            return

        stage_match = _STAGE_PATTERN.search(content)
        if stage_match:
            stage_name = stage_match.group(1).lower().strip()
            checkpoint_id = stage_match.group(2).strip()
        else:
            intake_match = _INTAKE_CHECKPOINT_PATTERN.search(content)
            if not intake_match:
                print(
                    f"[{bot_display_name}] checkpoint message found but could not parse stage.\n"
                    f"  content: {content[:120]}"
                )
                return
            stage_name = "waiting_po_input"
            checkpoint_id = intake_match.group(1).strip()

        await _reply_for_stage(message, stage_name, checkpoint_id)

    return client


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # POC guard — must never run in production.
    _is_sim_mode = os.getenv("SIM_HITL_MODE", "").lower() in ("true", "1", "yes")
    if not _is_sim_mode:
        print(
            "[discord-hitl-bot] ERROR: SIM_HITL_MODE is not set to 'true'.\n"
            "This bot is POC-only and must be explicitly enabled before it can start.\n"
            "Set SIM_HITL_MODE=true in your environment and retry."
        )
        sys.exit(1)

    _bot_role = os.getenv("SIM_HITL_BOT_ROLE", "testbot").strip().lower()
    if _bot_role not in ("testbot", "bossbot"):
        print(
            f"[discord-hitl-bot] ERROR: SIM_HITL_BOT_ROLE='{_bot_role}' is not recognised.\n"
            "Valid values: testbot | bossbot"
        )
        sys.exit(1)

    if _bot_role == "testbot":
        _bot_token = (
            os.environ.get("DBAI_TESTBOT")
            or os.environ.get("DISCORD_TEST_BOT_TOKEN")
            or os.environ.get("DISCORD_BOT_TOKEN")
            or ""
        )
        _channel_id_str = os.environ.get("DISCORD_CHANNEL_ID", "")
        _display_name = "DBAI-TestBot"
        _active_replies = _TESTBOT_STAGE_REPLIES
    else:
        _bot_token = (
            os.environ.get("DBAI_BOSSBOT")
            or os.environ.get("DISCORD_BOSS_BOT_TOKEN")
            or ""
        )
        _channel_id_str = (
            os.environ.get("DISCORD_ESCALATION_CHANNEL_ID")
            or os.environ.get("DISCORD_CHANNEL_ID", "")
        )
        _display_name = "DBAI-BossBot"
        _active_replies = _BOSSBOT_STAGE_REPLIES

    if not _bot_token:
        print(
            f"[discord-hitl-bot] ERROR: No bot token found for role '{_bot_role}'.\n"
            "Set DBAI_TESTBOT (testbot) or DBAI_BOSSBOT (bossbot)."
        )
        sys.exit(1)

    if not _channel_id_str:
        print(
            f"[discord-hitl-bot] ERROR: No channel ID found for role '{_bot_role}'.\n"
            "Set DISCORD_CHANNEL_ID (testbot) or DISCORD_ESCALATION_CHANNEL_ID (bossbot)."
        )
        sys.exit(1)

    _sim_pr_base = os.getenv("SIM_PR_URL_BASE", "https://github.com/sim-hitl/pr")

    # SIM_HITL_TESTBOT_RESPONDS controls the demo path:
    #   true  (default) → DBAI-TestBot answers in poc-chat; no escalation (happy path)
    #   false           → DBAI-TestBot stays silent; SLA fires; DBAI-BossBot handles
    #                     the escalation in poc-escalation-chat (escalation path demo)
    _testbot_responds = os.getenv("SIM_HITL_TESTBOT_RESPONDS", "true").lower() in ("true", "1", "yes")
    _is_escalation_role = _bot_role == "bossbot"

    _client = _build_discord_client(
        bot_role=_bot_role,
        watched_channel_id=int(_channel_id_str),
        active_replies=_active_replies,
        sim_pr_url_base=_sim_pr_base,
        bot_display_name=_display_name,
        testbot_responds=_testbot_responds,
        is_escalation_role=_is_escalation_role,
    )
    _client.run(_bot_token)
