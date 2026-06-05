"""Resume a paused build/production HITL run from a Discord button click.

The Discord Interactions route hands us (checkpoint_id, decision). We resolve it by reusing the
comms-agnostic ``resolve_pending_checkpoints`` resolver via a one-shot ``HumanResponseChannel`` that
returns the clicked decision for exactly that checkpoint — so a button press flows through the SAME
normalization (PR URL / approve|reject_code|reject_requirements / verified|issue_found) and the same
``resume_pending`` seam as any typed reply. The (coexisting) runner then advances the run; once the
runner is retired this becomes fully push-driven.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)


class _OneShotReplyChannel:
    """A HumanResponseChannel returning one decision for one checkpoint (the clicked button)."""

    def __init__(self, checkpoint_id: str, reply: str):
        self._checkpoint_id = checkpoint_id
        self._reply = reply

    def fetch_reply(self, checkpoint_id: str) -> Optional[str]:
        return self._reply if checkpoint_id == self._checkpoint_id else None


async def resume_checkpoint_from_button(checkpoint_id: str, decision: str) -> dict[str, Any]:
    """Resolve a build/production checkpoint with the button's decision via the shared resolver.

    Returns ``{"resolved": bool, "message": str}`` for the Discord ack. ``resolved`` is False when no
    waiting run matches the checkpoint (e.g. it was already answered), which we surface gently rather
    than erroring — Discord just shows the message.
    """
    from admin_console_store import AdminConsoleStore
    from build_production_discord_bridge import resolve_pending_checkpoints

    store = AdminConsoleStore()
    channel = _OneShotReplyChannel(checkpoint_id, decision)
    summary = resolve_pending_checkpoints(store, channel)
    resolved = (summary.get("build_resolved", 0) + summary.get("production_resolved", 0)) > 0
    logger.info(
        "Discord button resume: checkpoint=%s decision=%s resolved=%s", checkpoint_id, decision, resolved
    )
    return {
        "resolved": resolved,
        "message": (
            f"✅ Recorded **{decision}** — the workflow will continue."
            if resolved
            else "That checkpoint isn't waiting anymore (it may already have been answered)."
        ),
    }
