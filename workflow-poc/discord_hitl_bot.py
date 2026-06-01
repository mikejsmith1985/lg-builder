"""
Automated Discord bot that replies to HITL checkpoint messages from the POC workflow.

Run this alongside the workflow runner when you want the bot to automatically
respond to each checkpoint instead of waiting for a human.  It reads the
checkpoint stage from the message and replies with the correct keyword so the
main workflow bridge can pick it up and resume the run.

Required environment variables:
  DISCORD_TEST_BOT_TOKEN  — bot token from the Discord Developer Portal
  DISCORD_CHANNEL_ID      — ID of the channel to watch

Optional:
  SIM_PR_URL_BASE  — base URL used when faking a PR link (default: https://github.com/sim-bot/pr)

Usage:
  pip install discord.py
  DISCORD_TEST_BOT_TOKEN=<token> DISCORD_CHANNEL_ID=<id> python discord_hitl_bot.py
"""

from __future__ import annotations

import os
import re

import discord

# ── Configuration ─────────────────────────────────────────────────────────────

BOT_TOKEN = os.environ.get("DISCORD_TEST_BOT_TOKEN") or os.environ["DISCORD_BOT_TOKEN"]
WATCHED_CHANNEL_ID = int(os.environ["DISCORD_CHANNEL_ID"])
SIM_PR_URL_BASE = os.getenv("SIM_PR_URL_BASE", "https://github.com/sim-bot/pr")

# Regex for build/production checkpoints: Stage: `name` | Checkpoint: `id`
_STAGE_PATTERN = re.compile(r"Stage:\s*`([^`]+)`\s*\|.*Checkpoint:\s*`([^`]+)`", re.IGNORECASE)

# Regex for intake checkpoints: Checkpoint: `waiting_po_input_...`
# These messages use "Workflow paused" instead of "HITL Checkpoint".
_INTAKE_CHECKPOINT_PATTERN = re.compile(r"Checkpoint:\s*`(waiting_po_input_[^`]+)`", re.IGNORECASE)

# Maps checkpoint stage name → what the bot should reply with.
# These keywords match what discord_reply_bridge.py and the workflow orchestrators expect.
_STAGE_REPLIES: dict[str, str] = {
    "build_waiting_dev": "{pr_url}",        # replaced at runtime with a fake PR link
    "build_waiting_pr_review": "approve",
    "production_verification": "verified",
    # Intake DoR checkpoint: SimHITL PO approval — keeps the message minimal so the
    # LLM bridge classifies it as APPROVE on the first pass with no clarify loop.
    "waiting_po_input": "approved",
}

# ── Bot setup ─────────────────────────────────────────────────────────────────

intents = discord.Intents.default()
intents.message_content = True          # required to read message bodies
client = discord.Client(intents=intents)


@client.event
async def on_ready() -> None:
    print(f"[discord-hitl-bot] Logged in as {client.user} — watching channel {WATCHED_CHANNEL_ID}")


@client.event
async def on_message(message: discord.Message) -> None:
    """Fire whenever a message arrives in any channel the bot can see."""
    # Only act on messages in our watched channel.
    if message.channel.id != WATCHED_CHANNEL_ID:
        return

    # Ignore the bot's own messages to prevent a reply loop.
    if message.author == client.user:
        return

    # Build/production checkpoints say "HITL Checkpoint"; intake checkpoints say "Workflow paused".
    is_build_checkpoint = "HITL Checkpoint" in message.content
    is_intake_checkpoint = "Workflow paused" in message.content
    if not is_build_checkpoint and not is_intake_checkpoint:
        return

    # Try build/production stage pattern first (Stage: `name` | Checkpoint: `id`).
    stage_match = _STAGE_PATTERN.search(message.content)
    if stage_match:
        stage_name = stage_match.group(1).lower().strip()
        checkpoint_id = stage_match.group(2).strip()
    else:
        # Intake pattern: Checkpoint: `waiting_po_input_...`
        intake_match = _INTAKE_CHECKPOINT_PATTERN.search(message.content)
        if not intake_match:
            print(f"[discord-hitl-bot] checkpoint message found but could not parse stage — skipping.\n  content: {message.content[:120]}")
            return
        stage_name = "waiting_po_input"
        checkpoint_id = intake_match.group(1).strip()

    reply_template = _STAGE_REPLIES.get(stage_name)
    if reply_template is None:
        print(f"[discord-hitl-bot] Unknown stage '{stage_name}' — no auto-reply configured.")
        return

    # Build the actual reply text (substitute fake PR URL for dev checkpoints).
    reply_text = reply_template.format(pr_url=f"{SIM_PR_URL_BASE}/auto-{checkpoint_id[-8:]}")

    # Reply using Discord's Reply feature so the bridge can match it to the checkpoint.
    await message.reply(reply_text)
    print(f"[discord-hitl-bot] Replied to stage '{stage_name}' checkpoint '{checkpoint_id}': {reply_text}")


# ── Entry point ───────────────────────────────────────────────────────────────

client.run(BOT_TOKEN)
