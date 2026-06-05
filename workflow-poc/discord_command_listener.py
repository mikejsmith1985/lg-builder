"""
Discord gateway bot for ServiceNow incident creation via chat commands.

Follows the same discord.py WebSocket-gateway pattern as discord_hitl_bot.py.
Watches the configured channel for !snow incident commands, creates incidents
via ServiceNowApiClient, and replies in-thread with the incident number and URL.

A dedicated Discord bot application is required (separate from DBAI-TestBot/BossBot)
because two processes cannot share a gateway token simultaneously — Discord disconnects
the first session when a second one opens with the same token.

Required environment variables:
    DISCORD_SNOW_BOT_TOKEN          Token for the dedicated snow-incident Discord app.
    DISCORD_SNOW_COMMAND_CHANNEL_ID Channel ID to watch for !snow commands.
                                    Falls back to DISCORD_CHANNEL_ID if not set.
"""

from __future__ import annotations

import os
from typing import Optional

import discord

from intake_logic import ServiceNowApiClient
from snow_command_parser import SnowCommandParser

DISCORD_SNOW_BOT_TOKEN_ENV_VAR = "DISCORD_SNOW_BOT_TOKEN"
DISCORD_SNOW_COMMAND_CHANNEL_ID_ENV_VAR = "DISCORD_SNOW_COMMAND_CHANNEL_ID"
DISCORD_PRIMARY_CHANNEL_ID_ENV_VAR = "DISCORD_CHANNEL_ID"

INCIDENT_URL_TEMPLATE = "{instance_base_url}/nav_to.do?uri=incident.do?number={incident_number}"
REPLY_SUCCESS_TEMPLATE = "✅ Created {incident_number}\n{incident_url}"
REPLY_FAILURE_TEMPLATE = "❌ Failed to create incident: {error_message}"


def process_snow_command(
    message_content: str,
    requester_display_name: str,
    command_parser: SnowCommandParser,
    snow_api_client: ServiceNowApiClient,
) -> str:
    """
    Parse a !snow incident command, create the ServiceNow incident, and return the reply text.

    Extracted from the event handler so it is unit-testable without discord.py objects.
    Raises ValueError when message_content is not a recognised !snow command — callers
    should check this before calling so non-command messages are ignored cheaply.
    """
    parsed_command = command_parser.parse_command(message_content)
    if parsed_command is None:
        raise ValueError(f"Not a !snow command: {message_content!r}")

    try:
        created_record = snow_api_client.create_incident(
            short_description=parsed_command.short_description,
            description=parsed_command.description,
            priority_code=parsed_command.priority_code,
            category=parsed_command.category,
        )
        incident_number = created_record.get("number", "")
        incident_url = INCIDENT_URL_TEMPLATE.format(
            instance_base_url=snow_api_client.instance_base_url,
            incident_number=incident_number,
        )
        print(
            f"[snow-bot] Created {incident_number} for {requester_display_name}: {incident_url}"
        )
        return REPLY_SUCCESS_TEMPLATE.format(
            incident_number=incident_number,
            incident_url=incident_url,
        )
    except Exception as creation_error:
        print(f"[snow-bot] Failed to create incident for {requester_display_name}: {creation_error}")
        return REPLY_FAILURE_TEMPLATE.format(error_message=str(creation_error))


def build_snow_discord_client(
    watched_channel_id: int,
    snow_api_client: Optional[ServiceNowApiClient] = None,
) -> discord.Client:
    """
    Create a Discord gateway client that watches a channel for !snow incident commands.

    Uses intents.message_content=True (must be enabled in the Discord Developer Portal
    under Bot → Privileged Gateway Intents → Message Content Intent).
    """
    active_snow_client = snow_api_client or ServiceNowApiClient()
    command_parser = SnowCommandParser()

    intents = discord.Intents.default()
    intents.message_content = True
    client = discord.Client(intents=intents)

    @client.event
    async def on_ready() -> None:
        print(
            f"[snow-bot] Logged in as {client.user} — "
            f"watching channel {watched_channel_id} for !snow incident commands"
        )

    @client.event
    async def on_message(message: discord.Message) -> None:
        if message.channel.id != watched_channel_id:
            return
        if message.author == client.user:
            return
        if message.author.bot:
            return

        # Only attempt parsing when the message starts with !snow to avoid
        # running the parser on every message in the channel.
        if not message.content.strip().lower().startswith("!snow"):
            return

        try:
            reply_text = process_snow_command(
                message_content=message.content,
                requester_display_name=message.author.display_name,
                command_parser=command_parser,
                snow_api_client=active_snow_client,
            )
        except ValueError:
            # Not a recognised !snow subcommand — ignore silently.
            return

        await message.reply(reply_text)

    return client


def run_snow_discord_bot(snow_api_client: Optional[ServiceNowApiClient] = None) -> None:
    """Build and run the snow bot from environment variables. Blocks until stopped."""
    bot_token = os.getenv(DISCORD_SNOW_BOT_TOKEN_ENV_VAR)
    channel_id_str = os.getenv(DISCORD_SNOW_COMMAND_CHANNEL_ID_ENV_VAR) or os.getenv(
        DISCORD_PRIMARY_CHANNEL_ID_ENV_VAR
    )

    if not bot_token:
        raise RuntimeError(
            f"{DISCORD_SNOW_BOT_TOKEN_ENV_VAR} is not set. "
            "Create a dedicated Discord bot application at https://discord.com/developers/applications, "
            "copy its token, and set it in your .env or launch script."
        )
    if not channel_id_str:
        raise RuntimeError(
            f"No channel ID set. Configure {DISCORD_SNOW_COMMAND_CHANNEL_ID_ENV_VAR} "
            "or DISCORD_CHANNEL_ID."
        )

    client = build_snow_discord_client(
        watched_channel_id=int(channel_id_str),
        snow_api_client=snow_api_client,
    )
    client.run(bot_token)
