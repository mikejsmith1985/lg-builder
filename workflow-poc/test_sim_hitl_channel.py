"""
Tests for channel-based SimHITL — the simulated human POSTS a real, visible message (CA Phase 3).

The whole point of SimHITL is to *simulate a human in the loop*: the demo illusion only holds if the
simulated human actually posts a message into the comms channel, and the workflow then resolves by
**reading that message back through the same inbound path a real human's reply takes** — not by a
silent store injection.

``ChannelSimHitl`` does exactly that: for each paused, unanswered checkpoint it posts a visible
decision message (referencing the checkpoint id) through a ``CommsSender`` — which can be the comms
MCP server's ``comms_post_message`` — and writes **nothing** to the store. Resolution is then the job
of the Phase-1 ``resolve_pending_checkpoints`` resolver over a ``HumanResponseChannel``, identical to
a real human answering from Discord/Teams.

The headline test wires a single in-memory "channel medium" that is BOTH the sender (post) and the
``HumanResponseChannel`` (fetch_reply) — proving the post→read→resolve loop with zero store injection.

RED first: ``sim_hitl_channel`` does not exist yet.
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone

from admin_console_store import AdminConsoleStore
from build_production_discord_bridge import resolve_pending_checkpoints
from schemas import BuildState, ProductionState, WorkflowStatus
from sim_hitl_channel import ChannelSimHitl


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class FakeChannelMedium:
    """An in-memory comms channel: messages posted to it can be read back by checkpoint id.

    Implements BOTH ``CommsSender.post`` (outbound) and ``HumanResponseChannel.fetch_reply``
    (inbound), so it stands in for a real channel where a posted message later becomes a readable
    reply — exactly the round trip SimHITL must make visible.
    """

    def __init__(self):
        self.messages: list[tuple[str, str]] = []  # (platform, text)

    def post(self, platform: str, webhook_url: str, text: str) -> bool:
        self.messages.append((platform, text))
        return True

    def fetch_reply(self, checkpoint_id: str):
        for _platform, text in reversed(self.messages):
            if checkpoint_id.lower() in text.lower():
                return text
        return None


def _store_with_build_run(tmpdir, *, status, checkpoint_id, assigned="dev@example.com"):
    store = AdminConsoleStore(database_path=f"{tmpdir}/admin.sqlite3")
    store.upsert_build_run(
        BuildState(
            build_run_id="build_001",
            intake_ticket_id="SNow-1",
            jira_issue_id="PROJ-1",
            workflow_status=status,
            assigned_developer=assigned,
            created_timestamp=_now_iso(),
            updated_timestamp=_now_iso(),
            audit_log=[{"event": status.value, "details": f"Checkpoint: {checkpoint_id}"}],
        )
    )
    return store


def _store_with_production_run(tmpdir, *, checkpoint_id):
    store = AdminConsoleStore(database_path=f"{tmpdir}/admin.sqlite3")
    store.upsert_production_run(
        ProductionState(
            production_run_id="prod_001",
            build_run_id="build_001",
            jira_issue_id="PROJ-9",
            workflow_status=WorkflowStatus.VERIFYING_PRODUCTION,
            created_timestamp=_now_iso(),
            updated_timestamp=_now_iso(),
            audit_log=[{"event": "VERIFYING_PRODUCTION", "details": f"Checkpoint: {checkpoint_id}"}],
        )
    )
    return store


# ── The headline proof: visible post → same inbound path resolves ────────────────


def test_sim_hitl_posts_a_visible_message_and_resolver_reads_it_back():
    checkpoint_id = "build_waiting_dev_20260605_120000_001"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _store_with_build_run(tmpdir, status=WorkflowStatus.WAITING_DEV, checkpoint_id=checkpoint_id)
        medium = FakeChannelMedium()
        sim = ChannelSimHitl(sender=medium, platform="discord")

        posted = sim.run_pass(store)

        # SimHITL POSTED a real, visible message referencing the checkpoint — and injected NOTHING.
        assert posted["build_posted"] == 1
        assert len(medium.messages) == 1
        platform, text = medium.messages[0]
        assert platform == "discord"
        assert checkpoint_id in text
        assert store.get_build_resume_pending("build_001") is None  # no silent injection

        # The SAME inbound path a real human uses now resolves the run from the posted message.
        summary = resolve_pending_checkpoints(store, medium)
        assert summary["build_resolved"] == 1
        context, response = store.get_build_resume_pending("build_001")
        assert context == "dev_submitted_pr"
        assert "github.com" in response


def test_sim_hitl_review_post_resolves_to_approve():
    checkpoint_id = "build_waiting_pr_review_20260605_120000_002"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _store_with_build_run(
            tmpdir, status=WorkflowStatus.WAITING_PR_REVIEW, checkpoint_id=checkpoint_id
        )
        medium = FakeChannelMedium()
        ChannelSimHitl(sender=medium, platform="discord").run_pass(store)
        summary = resolve_pending_checkpoints(store, medium)
        assert summary["build_resolved"] == 1
        context, response = store.get_build_resume_pending("build_001")
        assert context == "pr_review_decision"
        assert response == "approve"


def test_sim_hitl_production_post_resolves_to_verified():
    checkpoint_id = "production_waiting_verify_20260605_120000_003"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _store_with_production_run(tmpdir, checkpoint_id=checkpoint_id)
        medium = FakeChannelMedium()
        posted = ChannelSimHitl(sender=medium, platform="discord").run_pass(store)
        assert posted["production_posted"] == 1
        summary = resolve_pending_checkpoints(store, medium)
        assert summary["production_resolved"] == 1
        context, response = store.get_production_resume_pending("prod_001")
        assert context == "production_verified"
        assert response == "verified"


# ── Visibility + content ─────────────────────────────────────────────────────────


def test_posted_message_names_the_persona_for_visibility():
    checkpoint_id = "build_waiting_dev_persona"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _store_with_build_run(tmpdir, status=WorkflowStatus.WAITING_DEV, checkpoint_id=checkpoint_id)
        medium = FakeChannelMedium()
        ChannelSimHitl(sender=medium, platform="teams", persona="DBAI-BossBot").run_pass(store)
        platform, text = medium.messages[0]
        assert platform == "teams"
        assert "DBAI-BossBot" in text


# ── Gating: never post for runs that shouldn't be answered ───────────────────────


def test_does_not_post_when_a_response_is_already_queued():
    checkpoint_id = "build_waiting_dev_already"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _store_with_build_run(tmpdir, status=WorkflowStatus.WAITING_DEV, checkpoint_id=checkpoint_id)
        store.set_build_resume_pending("build_001", "dev_submitted_pr", "https://example/pr/1")
        medium = FakeChannelMedium()
        posted = ChannelSimHitl(sender=medium, platform="discord").run_pass(store)
        assert posted["build_posted"] == 0
        assert medium.messages == []


def test_does_not_post_before_the_orchestrator_has_started():
    checkpoint_id = "build_waiting_dev_unstarted"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _store_with_build_run(
            tmpdir, status=WorkflowStatus.WAITING_DEV, checkpoint_id=checkpoint_id, assigned=None
        )
        medium = FakeChannelMedium()
        posted = ChannelSimHitl(sender=medium, platform="discord").run_pass(store)
        assert posted["build_posted"] == 0
        assert medium.messages == []


def test_does_not_repost_the_same_checkpoint_on_a_second_pass():
    """Posting the visible message once per checkpoint avoids spamming the channel each poll."""
    checkpoint_id = "build_waiting_dev_idempotent"
    with tempfile.TemporaryDirectory() as tmpdir:
        store = _store_with_build_run(tmpdir, status=WorkflowStatus.WAITING_DEV, checkpoint_id=checkpoint_id)
        medium = FakeChannelMedium()
        sim = ChannelSimHitl(sender=medium, platform="discord")
        first = sim.run_pass(store)
        second = sim.run_pass(store)  # store unchanged (resolver hasn't run); must not double-post
        assert first["build_posted"] == 1
        assert second["build_posted"] == 0
        assert len(medium.messages) == 1
