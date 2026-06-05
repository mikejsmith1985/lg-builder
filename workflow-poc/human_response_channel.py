"""Platform-agnostic interface for reading a human's reply to a HITL checkpoint.

This is the seam that un-welds the workflow's human-in-the-loop resolution from any one
comms tool. The orchestration only ever asks one question — "did a human answer checkpoint X,
and what did they say?" — so it depends on this single-method interface, never on Discord (or
Teams, Webex, Slack, or an MCP-backed channel) directly. Each comms platform supplies its own
implementation; adding a platform is a new adapter, not a change to the workflow.

Outbound notification (posting the question into a channel) is already platform-agnostic via
``admin_console_notifications.NotifierFactory``; this completes the picture for inbound (reading
the reply back).
"""

from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class HumanResponseChannel(Protocol):
    """A comms platform that can return a human's reply to a HITL checkpoint.

    One method, so any platform can satisfy it cheaply. ``runtime_checkable`` lets callers and
    tests confirm an object qualifies via ``isinstance``; structural typing means an adapter only
    has to provide ``fetch_reply`` — it need not inherit from this class.
    """

    def fetch_reply(self, checkpoint_id: str) -> Optional[str]:
        """Return the human's reply text for ``checkpoint_id``, or ``None`` if none yet.

        The returned text is the raw human message (e.g. a PR URL, "approve", "verified"); the
        caller normalizes it into a workflow decision. ``None`` means "still waiting" and must
        never be treated as a negative answer.
        """
        ...
