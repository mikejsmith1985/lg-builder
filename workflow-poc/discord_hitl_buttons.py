"""Discord action buttons for build/production HITL checkpoints (Phase 3c).

A reviewer resolves a checkpoint by clicking a button instead of typing a reply that a bot has to
poll for. Each button's ``custom_id`` encodes the decision + checkpoint (via
``discord_interactions.build_hitl_custom_id``); clicking it POSTs an interaction to
``/api/webhooks/discord-interactions`` (Phase 3a/3b), which resumes the run. The buttoned message is
posted **as the bot** (components require an application author), via an injected ``post_fn`` so the
logic is unit-testable without Discord.

Buttons fit the *decision* checkpoints (PR review, production verify). The PR-URL submission
(``WAITING_DEV``) and intake free-text answers need a modal, handled separately.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from typing import Any, Callable, Optional

from discord_interactions import build_hitl_custom_id

logger = logging.getLogger(__name__)

_DISCORD_API_BASE = "https://discord.com/api/v10"

# Discord component constants
_ACTION_ROW = 1
_BUTTON = 2
_STYLE_SUCCESS = 3  # green
_STYLE_DANGER = 4  # red

_BUILD_PR_REVIEW_STATUSES = {"WAITING_PR_REVIEW", "PR_REVIEW"}
_PRODUCTION_VERIFY_STATUSES = {"VERIFYING_PRODUCTION"}

# Injected HTTP poster: (bot_token, channel_id, payload) -> bool delivered.
ButtonPoster = Callable[[str, str, dict[str, Any]], bool]


def _button(label: str, style: int, decision: str, checkpoint_id: str) -> dict[str, Any]:
    return {
        "type": _BUTTON,
        "style": style,
        "label": label,
        "custom_id": build_hitl_custom_id(decision, checkpoint_id),
    }


def build_checkpoint_components(checkpoint_id: str, status: Any) -> Optional[list[dict[str, Any]]]:
    """Return Discord components (one action row of buttons) for a decision checkpoint, or None.

    None means "this checkpoint type has no button form" (e.g. WAITING_DEV / intake), so the caller
    falls back to the existing text path.
    """
    status_value = (status if isinstance(status, str) else getattr(status, "value", str(status))).upper()

    if status_value in _BUILD_PR_REVIEW_STATUSES:
        buttons = [
            _button("Approve", _STYLE_SUCCESS, "approve", checkpoint_id),
            _button("Reject — code", _STYLE_DANGER, "reject_code", checkpoint_id),
            _button("Reject — requirements", _STYLE_DANGER, "reject_requirements", checkpoint_id),
        ]
    elif status_value in _PRODUCTION_VERIFY_STATUSES:
        buttons = [
            _button("Verified", _STYLE_SUCCESS, "verified", checkpoint_id),
            _button("Issue found", _STYLE_DANGER, "issue_found", checkpoint_id),
        ]
    else:
        return None

    return [{"type": _ACTION_ROW, "components": buttons}]


def _default_post(bot_token: str, channel_id: str, payload: dict[str, Any]) -> bool:
    """Post a message (with components) to a channel as the bot via the Discord REST API."""
    if not bot_token or not channel_id:
        return False
    request = urllib.request.Request(
        f"{_DISCORD_API_BASE}/channels/{channel_id}/messages",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={"Authorization": f"Bot {bot_token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return 200 <= response.status < 300
    except Exception as post_error:
        logger.warning("Discord button post to channel %s failed: %s", channel_id, post_error)
        return False


def post_checkpoint_buttons(
    bot_token: str,
    channel_id: str,
    content: str,
    checkpoint_id: str,
    status: Any,
    *,
    post_fn: Optional[ButtonPoster] = None,
) -> bool:
    """Post a buttoned checkpoint message as the bot. Returns False (no-op) for non-decision statuses.

    ``content`` should carry the human-readable prompt + the checkpoint id (so a reviewer can still
    read context); the buttons carry the machine-resolvable decision.
    """
    components = build_checkpoint_components(checkpoint_id, status)
    if components is None:
        return False
    payload = {"content": content, "components": components}
    poster = post_fn or _default_post
    return poster(bot_token, channel_id, payload)
