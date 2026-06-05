"""
Tests for the platform-agnostic HITL inbound seam — Channel-Adapter Phase 1.

The workflow's HITL resolution must not be welded to Discord. These tests prove that the
build/production checkpoint resolver depends only on the ``HumanResponseChannel`` interface
(``fetch_reply(checkpoint_id) -> reply text``), so ANY comms platform — Discord today, Teams /
Webex / an MCP-backed channel tomorrow — can resolve a paused run by implementing one method.

A ``FakeResponseChannel`` (no Discord, no network) drives the resolver and we assert the run's
``resume_pending`` is written with the correct normalized decision. This is the contract every
real channel adapter must satisfy.

RED first: ``human_response_channel`` and ``resolve_pending_checkpoints`` do not exist yet.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone

from admin_console_store import AdminConsoleStore
from human_response_channel import HumanResponseChannel
from build_production_discord_bridge import resolve_pending_checkpoints
from schemas import BuildState, ProductionState, WorkflowStatus


# ── Helpers ─────────────────────────────────────────────────────────────────────


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_store(directory: str) -> AdminConsoleStore:
    return AdminConsoleStore(database_path=f"{directory}/admin.sqlite3")


def _build_state_at_waiting_dev(checkpoint_id: str) -> BuildState:
    return BuildState(
        build_run_id="build_001",
        intake_ticket_id="SNow-1",
        jira_issue_id="PROJ-1",
        workflow_status=WorkflowStatus.WAITING_DEV,
        assigned_developer="dev@example.com",
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
        audit_log=[{"event": "WAITING_DEV", "details": f"Checkpoint: {checkpoint_id}"}],
    )


def _build_state_at_pr_review(checkpoint_id: str) -> BuildState:
    return BuildState(
        build_run_id="build_002",
        intake_ticket_id="SNow-2",
        jira_issue_id="PROJ-2",
        workflow_status=WorkflowStatus.WAITING_PR_REVIEW,
        assigned_developer="dev@example.com",
        pr_url="https://github.com/org/repo/pull/1",
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
        audit_log=[{"event": "WAITING_PR_REVIEW", "details": f"Checkpoint: {checkpoint_id}"}],
    )


def _production_state_at_verifying(checkpoint_id: str) -> ProductionState:
    return ProductionState(
        production_run_id="prod_001",
        build_run_id="build_001",
        jira_issue_id="PROJ-1",
        workflow_status=WorkflowStatus.VERIFYING_PRODUCTION,
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
        audit_log=[{"event": "WAITING_PRODUCTION_VERIFY", "details": f"Checkpoint: {checkpoint_id}"}],
    )


class FakeResponseChannel:
    """A non-Discord HumanResponseChannel: returns a canned reply per checkpoint id.

    Proves the resolver is platform-agnostic — it never touches Discord, only the interface.
    """

    def __init__(self, replies_by_checkpoint: dict[str, str]):
        self._replies = replies_by_checkpoint
        self.fetched: list[str] = []

    def fetch_reply(self, checkpoint_id: str) -> str | None:
        self.fetched.append(checkpoint_id)
        return self._replies.get(checkpoint_id)


# ── Tests ───────────────────────────────────────────────────────────────────────


def test_fake_channel_satisfies_the_protocol():
    """A plain object with fetch_reply is a structural HumanResponseChannel (Protocol)."""
    channel = FakeResponseChannel({})
    assert isinstance(channel, HumanResponseChannel)


def test_resolver_resolves_waiting_dev_via_any_channel():
    """A PR-URL reply from a non-Discord channel resolves a WAITING_DEV build run."""
    checkpoint_id = "build_waiting_dev_20260604_120000_001"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        store.upsert_build_run(_build_state_at_waiting_dev(checkpoint_id))
        channel = FakeResponseChannel({checkpoint_id: "https://github.com/org/repo/pull/42"})

        summary = resolve_pending_checkpoints(store, channel)

        assert summary["build_resolved"] == 1
        context, response = store.get_build_resume_pending("build_001")
        assert context == "dev_submitted_pr"
        assert "github.com" in response


def test_resolver_resolves_pr_review_via_any_channel():
    """An 'approve' reply from a non-Discord channel resolves a WAITING_PR_REVIEW build run."""
    checkpoint_id = "build_waiting_pr_review_20260604_120000_002"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        store.upsert_build_run(_build_state_at_pr_review(checkpoint_id))
        channel = FakeResponseChannel({checkpoint_id: "approve"})

        summary = resolve_pending_checkpoints(store, channel)

        assert summary["build_resolved"] == 1
        context, response = store.get_build_resume_pending("build_002")
        assert context == "pr_review_decision"
        assert response == "approve"


def test_resolver_resolves_production_verify_via_any_channel():
    """A 'verified' reply from a non-Discord channel resolves a VERIFYING_PRODUCTION run."""
    checkpoint_id = "production_verification_20260604_120000_003"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        store.upsert_production_run(_production_state_at_verifying(checkpoint_id))
        channel = FakeResponseChannel({checkpoint_id: "verified"})

        summary = resolve_pending_checkpoints(store, channel)

        assert summary["production_resolved"] == 1
        context, response = store.get_production_resume_pending("prod_001")
        assert context == "production_verified"
        assert response == "verified"


def test_resolver_no_reply_leaves_run_pending():
    """When the channel has no reply for the checkpoint, nothing is resolved."""
    checkpoint_id = "build_waiting_dev_20260604_120000_004"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        store.upsert_build_run(_build_state_at_waiting_dev(checkpoint_id))
        channel = FakeResponseChannel({})  # no replies

        summary = resolve_pending_checkpoints(store, channel)

        assert summary["build_resolved"] == 0
        assert store.get_build_resume_pending("build_001") is None


def test_resolver_skips_unstarted_run_without_querying_channel():
    """A run with no assigned developer is not yet started — the channel is never queried for it."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        store.upsert_build_run(
            BuildState(
                build_run_id="build_unstarted",
                intake_ticket_id="SNow-9",
                jira_issue_id="PROJ-9",
                workflow_status=WorkflowStatus.ASSIGNED,
                assigned_developer=None,
                created_timestamp=_now_iso(),
                updated_timestamp=_now_iso(),
            )
        )
        channel = FakeResponseChannel({})

        summary = resolve_pending_checkpoints(store, channel)

        assert summary["build_resolved"] == 0
        assert channel.fetched == []  # never queried the channel for an unstarted run


def test_discord_bridge_is_a_human_response_channel():
    """The existing Discord bridge implements the interface (fetch_reply), so it slots in."""
    from build_production_discord_bridge import BuildProductionDiscordBridge

    with tempfile.TemporaryDirectory() as tmpdir:
        store = _make_store(tmpdir)
        bridge = BuildProductionDiscordBridge(
            primary_bot_token="fake-token",
            primary_channel_id="chan",
            store=store,
            allow_bot_replies=True,
        )
        assert isinstance(bridge, HumanResponseChannel)
        assert hasattr(bridge, "fetch_reply")
