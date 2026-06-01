"""Verifies that a Discord bot token actually resolves to the expected bot identity.

A silent wrong-token misconfiguration previously went undetected: a leftover
"GithubLink" bot token sat in DISCORD_BOT_TOKEN (instead of DBAI-TestBot's token),
so the reply bridge posted under the wrong identity with no error and no clue in the
logs. This module turns that class of misconfiguration into a loud, fail-fast startup
error by asking Discord who the token belongs to before the bridge is used.

The Discord HTTP call is injectable (fetch_username) so the verification logic is
unit-tested without any network access.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.request
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# Discord "who am I" endpoint — returns the bot account the token authenticates as.
DISCORD_WHOAMI_URL = "https://discord.com/api/v10/users/@me"

# Discord's API (behind Cloudflare) rejects requests that omit a User-Agent with HTTP 403,
# so identity verification MUST send a descriptive one.
DISCORD_API_USER_AGENT = "DBAI-Harness (https://github.com/smithbros/ai-transformation-vision, 1.0)"

# Expected SimHITL bot usernames per role (the names registered in the Discord app portal).
EXPECTED_TESTBOT_USERNAME = "DBAI-TestBot"
EXPECTED_BOSSBOT_USERNAME = "DBAI-BossBot"


class DiscordIdentityError(RuntimeError):
    """Raised when a bot token resolves to an unexpected Discord identity (fail-fast)."""


def is_sim_hitl_mode(environ: Optional[dict] = None) -> bool:
    """Return True when SIM_HITL_MODE is enabled — the only mode that asserts bot identity."""
    source_environment = environ if environ is not None else os.environ
    return (source_environment.get("SIM_HITL_MODE", "") or "").lower() in ("1", "true", "yes")


def _default_fetch_username(bot_token: str) -> str:
    """Call Discord /users/@me with the bot token and return its username."""
    request = urllib.request.Request(
        DISCORD_WHOAMI_URL,
        headers={"Authorization": f"Bot {bot_token}", "User-Agent": DISCORD_API_USER_AGENT},
    )
    with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310 - fixed Discord URL
        payload = json.loads(response.read().decode("utf-8"))
    return str(payload.get("username", ""))


def verify_bot_identity(
    bot_token: str,
    expected_username: str,
    *,
    fail_fast: bool,
    fetch_username: Callable[[str], str] = _default_fetch_username,
) -> Optional[str]:
    """Resolve the token's Discord identity and assert it matches the expected bot.

    Args:
        bot_token: The Discord bot token to verify.
        expected_username: The username the token MUST belong to (e.g. "DBAI-TestBot").
        fail_fast: When True, a CONFIRMED mismatch (the token belongs to a different bot)
            raises DiscordIdentityError so the process stops instead of running under the
            wrong identity. A fetch FAILURE (Discord unreachable) is never fatal — it only
            warns and returns None, so a transient network blip cannot crash the stack.
        fetch_username: Injectable resolver (defaults to a real Discord API call).

    Returns:
        The resolved username, or None when it could not be fetched.

    Raises:
        DiscordIdentityError: Only on a confirmed identity mismatch when fail_fast is True.
    """
    try:
        actual_username = fetch_username(bot_token)
    except Exception as fetch_error:
        # Could not determine the identity — this is not proof of a wrong bot, so do not
        # crash even under fail_fast; a confirmed mismatch below is the only fatal case.
        logger.warning(
            "Could not verify Discord bot identity (expected %r): %s. Continuing without "
            "verification.", expected_username, fetch_error,
        )
        return None

    if actual_username != expected_username:
        mismatch_message = (
            f"Discord bot token resolves to {actual_username!r} but {expected_username!r} was "
            f"expected. A leftover/wrong bot token is the usual cause — check the DBAI_TESTBOT / "
            f"DISCORD_BOT_TOKEN (or DBAI_BOSSBOT) wiring."
        )
        if fail_fast:
            raise DiscordIdentityError(mismatch_message)
        logger.warning(mismatch_message)
        return actual_username

    logger.info("Discord identity verified: token belongs to %s.", actual_username)
    return actual_username
