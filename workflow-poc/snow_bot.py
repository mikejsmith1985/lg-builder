"""
Standalone ServiceNow incident-creation bot — runs locally, no workflow engine needed.

Team members post a command in the configured Discord channel and the bot opens a
ServiceNow incident and replies in-thread with the URL:

    !snow incident "Login page broken" "Mobile users can't sign in" priority:High category:Software

Setup:
    1. Create a dedicated Discord bot application at https://discord.com/developers/applications
       - New Application → Bot → Reset Token → copy the token
       - Bot → Privileged Gateway Intents → enable Message Content Intent
       - OAuth2 → URL Generator → scopes: bot → permissions: Read Messages, Send Messages → invite URL
    2. Copy snow_bot.env.example to .env and fill in your values,
       OR use start-snow-bot.ps1 which loads credentials automatically.
    3. cd workflow-poc && python snow_bot.py

Required environment variables:
    DISCORD_SNOW_BOT_TOKEN          Token for the dedicated snow-incident Discord application
    DISCORD_SNOW_COMMAND_CHANNEL_ID Channel to watch (falls back to DISCORD_CHANNEL_ID)
    SNOW_DEV_ADMIN_URL              ServiceNow instance base URL
    SNOW_DEV_ADMIN_USERNAME         ServiceNow admin username
    SNOW_DEV_ADMIN_PASSWORD         ServiceNow admin password
"""

from __future__ import annotations

import os
import sys

from dotenv import load_dotenv

load_dotenv()

# ServiceNowApiClient uses direct HTTP — no MCP server is running locally.
if not os.environ.get("INTEGRATION_MODE"):
    os.environ["INTEGRATION_MODE"] = "rest"

if __name__ == "__main__":
    from discord_command_listener import run_snow_discord_bot

    try:
        run_snow_discord_bot()
    except RuntimeError as configuration_error:
        print(f"[snow-bot] Configuration error: {configuration_error}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("[snow-bot] Stopped.")
