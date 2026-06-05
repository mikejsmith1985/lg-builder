"""A HumanResponseChannel that reads HITL replies through a comms MCP tool, not a platform SDK.

This is the comms-agnostic, MCP-first inbound adapter: instead of knowing how to read Discord (or
Teams, or Webex), the workflow calls the ``comms_fetch_reply`` tool on a comms MCP server and lets
the server pick the platform. The MCP tool call is injected as a plain callable, so the deterministic
background runner never has to embed an MCP transport, and tests substitute a fake — the same seam
that keeps the workflow decoupled from any one comms tool.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

# The injected transport: given an MCP tool name and its arguments, return the tool's result.
# Kept as a bare callable so the runner can back it with any MCP client (or a fake in tests).
McpToolCaller = Callable[[str, dict[str, Any]], Any]

# Tool name exposed by the comms MCP server for reading a human's reply to a checkpoint.
COMMS_FETCH_REPLY_TOOL = "comms_fetch_reply"


class McpResponseChannel:
    """Read a human's checkpoint reply via the comms MCP server (implements HumanResponseChannel)."""

    def __init__(self, tool_caller: McpToolCaller, platform: str = "discord"):
        """Wire the adapter to an MCP tool transport for one platform.

        Args:
            tool_caller: Callable that invokes a comms MCP tool and returns its result. Injected so
                the runner stays transport-agnostic and tests use a fake.
            platform: Which platform the comms server should read from (e.g. "discord", "teams").
        """
        self._tool_caller = tool_caller
        self._platform = platform

    def fetch_reply(self, checkpoint_id: str) -> Optional[str]:
        """Return the human's reply for ``checkpoint_id`` via the MCP tool, or None if none yet.

        Accepts either a ``{"reply": text|None}`` mapping or a bare string from the tool, so the
        server's exact result shape can evolve without breaking callers. A missing/empty reply
        becomes ``None`` (still waiting) — never a fabricated decision.
        """
        result = self._tool_caller(
            COMMS_FETCH_REPLY_TOOL,
            {"platform": self._platform, "checkpoint_id": checkpoint_id},
        )
        if result is None:
            return None
        if isinstance(result, str):
            return result or None
        if isinstance(result, dict):
            reply = result.get("reply")
            return reply if reply else None
        return None
