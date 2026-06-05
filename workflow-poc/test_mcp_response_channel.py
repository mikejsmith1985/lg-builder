"""
Tests for McpResponseChannel — reading HITL replies through a comms MCP tool (CA Phase 2).

McpResponseChannel is a ``HumanResponseChannel`` whose ``fetch_reply`` calls a comms MCP server's
tool instead of a platform SDK directly. That is what makes the workflow truly comms-agnostic: the
orchestration calls one MCP tool and the server decides which platform actually fetched the reply.

The MCP tool call is injected as a plain callable, so (1) the deterministic runner never couples to
an MCP transport and (2) these tests use a fake transport — no network, no MCP process. The headline
test drives the Phase-1 ``resolve_pending_checkpoints`` resolver THROUGH McpResponseChannel, proving
the whole inbound path works over MCP end-to-end.

RED first: ``mcp_response_channel`` does not exist yet.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone

from admin_console_store import AdminConsoleStore
from human_response_channel import HumanResponseChannel
from mcp_response_channel import McpResponseChannel
from build_production_discord_bridge import resolve_pending_checkpoints
from schemas import BuildState, WorkflowStatus


# ── Fake MCP transport ──────────────────────────────────────────────────────────


class FakeMcpToolCaller:
    """Stand-in for a comms MCP tool call: records calls and returns canned tool results."""

    def __init__(self, results_by_checkpoint: dict[str, str]):
        self._results = results_by_checkpoint
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, tool_name: str, arguments: dict):
        self.calls.append((tool_name, arguments))
        if tool_name == "comms_fetch_reply":
            reply = self._results.get(arguments.get("checkpoint_id", ""))
            return {"reply": reply}
        if tool_name == "comms_post_message":
            return {"posted": True}
        raise AssertionError(f"unexpected tool {tool_name}")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Tests ───────────────────────────────────────────────────────────────────────


def test_mcp_channel_is_a_human_response_channel():
    """McpResponseChannel structurally satisfies the HumanResponseChannel protocol."""
    channel = McpResponseChannel(tool_caller=FakeMcpToolCaller({}), platform="discord")
    assert isinstance(channel, HumanResponseChannel)


def test_fetch_reply_calls_the_mcp_tool_with_platform_and_checkpoint():
    """fetch_reply invokes comms_fetch_reply with the configured platform and the checkpoint id."""
    caller = FakeMcpToolCaller({"ckpt_1": "approve"})
    channel = McpResponseChannel(tool_caller=caller, platform="teams")

    reply = channel.fetch_reply("ckpt_1")

    assert reply == "approve"
    assert caller.calls == [("comms_fetch_reply", {"platform": "teams", "checkpoint_id": "ckpt_1"})]


def test_fetch_reply_returns_none_when_no_reply_yet():
    """A tool result with no reply maps to None (still waiting), never a false decision."""
    channel = McpResponseChannel(tool_caller=FakeMcpToolCaller({}), platform="discord")
    assert channel.fetch_reply("ckpt_missing") is None


def test_fetch_reply_tolerates_bare_string_tool_result():
    """The adapter accepts either {"reply": text} or a bare string from the tool."""
    def bare_caller(tool_name, arguments):
        return "verified"

    channel = McpResponseChannel(tool_caller=bare_caller, platform="discord")
    assert channel.fetch_reply("ckpt_x") == "verified"


def test_resolver_drives_resolution_over_mcp_end_to_end():
    """THE proof: the Phase-1 resolver resolves a paused run THROUGH McpResponseChannel.

    resolve_pending_checkpoints depends only on HumanResponseChannel, so pointing it at an
    MCP-backed channel resolves the run with no Discord code in the path — exactly the
    comms-agnostic, MCP-first goal.
    """
    checkpoint_id = "build_waiting_dev_20260605_120000_001"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = AdminConsoleStore(database_path=f"{tmpdir}/admin.sqlite3")
        store.upsert_build_run(
            BuildState(
                build_run_id="build_001",
                intake_ticket_id="SNow-1",
                jira_issue_id="PROJ-1",
                workflow_status=WorkflowStatus.WAITING_DEV,
                assigned_developer="dev@example.com",
                created_timestamp=_now_iso(),
                updated_timestamp=_now_iso(),
                audit_log=[{"event": "WAITING_DEV", "details": f"Checkpoint: {checkpoint_id}"}],
            )
        )
        caller = FakeMcpToolCaller({checkpoint_id: "https://github.com/org/repo/pull/7"})
        channel = McpResponseChannel(tool_caller=caller, platform="discord")

        summary = resolve_pending_checkpoints(store, channel)

        assert summary["build_resolved"] == 1
        context, response = store.get_build_resume_pending("build_001")
        assert context == "dev_submitted_pr"
        assert "github.com" in response
        # The resolution genuinely went through the MCP tool.
        assert ("comms_fetch_reply", {"platform": "discord", "checkpoint_id": checkpoint_id}) in caller.calls
