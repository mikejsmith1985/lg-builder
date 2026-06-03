"""
Tests for BuildProductionDiscordBridge.

All Discord API calls are mocked — these tests verify the bridge's logic for:
- Parsing checkpoint IDs from audit logs
- Matching Discord replies to checkpoint IDs
- Deriving the correct resume context and response value
- Calling the right store method when a reply is found
- Returning None / empty when nothing is configured or no reply exists
"""

from __future__ import annotations

import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from admin_console_store import AdminConsoleStore
from schemas import BuildState, ProductionState, WorkflowStatus
from build_production_discord_bridge import (
    BuildProductionDiscordBridge,
    _extract_checkpoint_id,
    _find_reply_for_checkpoint,
    _looks_like_decision,
    _parse_pr_review_decision,
    _parse_production_decision,
    _parse_pr_url,
    build_discord_bridge_from_environment,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_store(tmpdir: str) -> AdminConsoleStore:
    return AdminConsoleStore(database_path=str(Path(tmpdir) / "bridge_test.db"))


def _build_state_at_waiting_dev(run_id: str = "build_001", checkpoint_id: str = "build_waiting_dev_20250531_120000_000001") -> BuildState:
    return BuildState(
        build_run_id=run_id,
        intake_ticket_id="SNow-1",
        jira_issue_id="PROJ-1",
        workflow_status=WorkflowStatus.WAITING_DEV,
        assigned_developer="alice@example.com",
        audit_log=[{"stage": "WAITING_DEV", "detail": f"Paused. Checkpoint: {checkpoint_id}", "timestamp": _now_iso()}],
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
    )


def _build_state_at_pr_review(run_id: str = "build_002", checkpoint_id: str = "build_waiting_pr_review_20250531_120000_000002") -> BuildState:
    return BuildState(
        build_run_id=run_id,
        intake_ticket_id="SNow-2",
        jira_issue_id="PROJ-2",
        workflow_status=WorkflowStatus.WAITING_PR_REVIEW,
        assigned_developer="bob@example.com",
        pr_url="https://github.com/pr/1",
        audit_log=[
            {"stage": "WAITING_DEV", "detail": "prev entry", "timestamp": _now_iso()},
            {"stage": "WAITING_PR_REVIEW", "detail": f"Paused. Checkpoint: {checkpoint_id}", "timestamp": _now_iso()},
        ],
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
    )


def _production_state_at_verifying(run_id: str = "prod_001", checkpoint_id: str = "production_verification_20250531_120000_000003") -> ProductionState:
    return ProductionState(
        production_run_id=run_id,
        build_run_id="build_001",
        jira_issue_id="PROJ-1",
        workflow_status=WorkflowStatus.VERIFYING_PRODUCTION,
        audit_log=[{"stage": "VERIFYING", "detail": f"Paused. Checkpoint: {checkpoint_id}", "timestamp": _now_iso()}],
        created_timestamp=_now_iso(),
        updated_timestamp=_now_iso(),
    )


def _discord_message(content: str, checkpoint_id: str, is_bot: bool = True) -> dict:
    """Build a minimal Discord message dict that references a checkpoint."""
    return {
        "id": "999",
        "content": content,
        "author": {"id": "bot123", "username": "DBAI-TestBot", "bot": is_bot},
        "referenced_message": {
            "id": "888",
            "content": f"HITL Checkpoint — Checkpoint: `{checkpoint_id}`",
        },
        "message_reference": {"message_id": "888"},
        "timestamp": _now_iso(),
    }


# ── Parsing helpers ───────────────────────────────────────────────────────────


class TestParsers:
    def test_extract_checkpoint_id_from_audit_log(self):
        audit = [{"detail": "Paused. Checkpoint: build_waiting_dev_20250531_120000_123456"}]
        assert _extract_checkpoint_id(audit) == "build_waiting_dev_20250531_120000_123456"

    def test_extract_checkpoint_id_returns_last_entry(self):
        audit = [
            {"detail": "Checkpoint: build_waiting_dev_000"},
            {"detail": "Checkpoint: build_waiting_pr_review_111"},
        ]
        assert _extract_checkpoint_id(audit) == "build_waiting_pr_review_111"

    def test_extract_checkpoint_id_returns_none_when_absent(self):
        assert _extract_checkpoint_id([{"detail": "No checkpoint here"}]) is None
        assert _extract_checkpoint_id([]) is None

    def test_parse_pr_url_extracts_url(self):
        assert _parse_pr_url("Here is my PR: https://github.com/org/repo/pull/42") == "https://github.com/org/repo/pull/42"

    def test_parse_pr_url_returns_content_when_no_url(self):
        result = _parse_pr_url("approving")
        assert result == "approving"

    @pytest.mark.parametrize("content,expected", [
        ("approve", "approve"),
        ("lgtm", "approve"),
        ("reject_code", "reject_code"),
        ("reject because of code quality", "reject_code"),
        ("reject_requirements", "reject_requirements"),
    ])
    def test_parse_pr_review_decision(self, content, expected):
        assert _parse_pr_review_decision(content) == expected

    @pytest.mark.parametrize("content,expected", [
        ("verified", "verified"),
        ("looks good", "verified"),
        ("issue_found", "issue_found"),
        ("found a defect", "issue_found"),
        ("fail", "issue_found"),
    ])
    def test_parse_production_decision(self, content, expected):
        assert _parse_production_decision(content) == expected


# ── Bridge behaviour ──────────────────────────────────────────────────────────


class TestBridgePollAndResolve:
    def _make_bridge(self, store: AdminConsoleStore) -> BuildProductionDiscordBridge:
        return BuildProductionDiscordBridge(
            primary_bot_token="fake-token",
            primary_channel_id="chan-primary",
            store=store,
            allow_bot_replies=True,
        )

    def test_resolves_waiting_dev_with_pr_url(self):
        """When a bot replies with a PR URL to a build_waiting_dev checkpoint, set_build_resume_pending is called."""
        ckpt_id = "build_waiting_dev_20250531_120000_001"
        reply_msg = _discord_message("https://github.com/org/repo/pull/42", ckpt_id, is_bot=True)

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            build_state = _build_state_at_waiting_dev(checkpoint_id=ckpt_id)
            store.upsert_build_run(build_state)

            bridge = self._make_bridge(store)

            with patch.object(bridge, "_search_for_reply", return_value="https://github.com/org/repo/pull/42"):
                summary = bridge.poll_and_resolve()

            assert summary["build_resolved"] == 1
            pending = store.get_build_resume_pending("build_001")
            assert pending is not None
            context, response = pending
            assert context == "dev_submitted_pr"
            assert "github.com" in response

    def test_resolves_waiting_pr_review_with_approve(self):
        """When a bot replies 'approve', set_build_resume_pending is called with pr_review_decision/approve."""
        ckpt_id = "build_waiting_pr_review_20250531_120000_002"

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            build_state = _build_state_at_pr_review(checkpoint_id=ckpt_id)
            store.upsert_build_run(build_state)

            bridge = self._make_bridge(store)

            with patch.object(bridge, "_search_for_reply", return_value="approve"):
                summary = bridge.poll_and_resolve()

            assert summary["build_resolved"] == 1
            context, response = store.get_build_resume_pending("build_002")
            assert context == "pr_review_decision"
            assert response == "approve"

    def test_resolves_verifying_production_with_verified(self):
        """When Boss Nass replies 'verified', set_production_resume_pending is called."""
        ckpt_id = "production_verification_20250531_120000_003"

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            prod_state = _production_state_at_verifying(checkpoint_id=ckpt_id)
            store.upsert_production_run(prod_state)

            bridge = self._make_bridge(store)

            with patch.object(bridge, "_search_for_reply", return_value="verified"):
                summary = bridge.poll_and_resolve()

            assert summary["production_resolved"] == 1
            context, response = store.get_production_resume_pending("prod_001")
            assert context == "production_verified"
            assert response == "verified"

    def test_skips_run_with_no_assigned_developer(self):
        """A run where assigned_developer=None (not yet started) is skipped."""
        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            build_state = BuildState(
                build_run_id="build_unstarted",
                intake_ticket_id="SNow-9",
                jira_issue_id="PROJ-9",
                workflow_status=WorkflowStatus.ASSIGNED,
                assigned_developer=None,
                created_timestamp=_now_iso(),
                updated_timestamp=_now_iso(),
            )
            store.upsert_build_run(build_state)

            bridge = self._make_bridge(store)
            with patch.object(bridge, "_search_for_reply", return_value="approve") as mock_search:
                summary = bridge.poll_and_resolve()

            mock_search.assert_not_called()
            assert summary["build_resolved"] == 0

    def test_skips_run_with_pending_resume_already_queued(self):
        """A run that already has a resume pending is not re-resolved."""
        ckpt_id = "build_waiting_pr_review_20250531_120000_005"

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            build_state = _build_state_at_pr_review(checkpoint_id=ckpt_id)
            store.upsert_build_run(build_state)
            store.set_build_resume_pending("build_002", "pr_review_decision", "approve")

            bridge = self._make_bridge(store)
            with patch.object(bridge, "_search_for_reply", return_value="approve") as mock_search:
                summary = bridge.poll_and_resolve()

            mock_search.assert_not_called()
            assert summary["build_resolved"] == 0

    def test_returns_zeros_when_no_reply_found(self):
        """When Discord has no reply for the checkpoint, nothing is resolved."""
        ckpt_id = "build_waiting_dev_20250531_120000_006"

        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            build_state = _build_state_at_waiting_dev(checkpoint_id=ckpt_id)
            store.upsert_build_run(build_state)

            bridge = self._make_bridge(store)
            with patch.object(bridge, "_search_for_reply", return_value=None):
                summary = bridge.poll_and_resolve()

            assert summary["build_resolved"] == 0
            assert store.get_build_resume_pending("build_001") is None


# ── Factory ───────────────────────────────────────────────────────────────────


class TestFactory:
    def test_returns_none_when_not_configured(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            with patch.dict("os.environ", {}, clear=False):
                import os
                os.environ.pop("DISCORD_BOT_TOKEN", None)
                os.environ.pop("DISCORD_CHANNEL_ID", None)
                bridge = build_discord_bridge_from_environment(store)
            assert bridge is None

    def test_returns_bridge_when_configured(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            # Clear the higher-precedence token vars so this exercises the legacy
            # DISCORD_BOT_TOKEN fallback deterministically (no ambient leakage).
            env = {
                "SIM_HITL_MODE": "",
                "DBAI_TESTBOT": "",
                "DISCORD_TEST_BOT_TOKEN": "",
                "DISCORD_BOT_TOKEN": "fake-token",
                "DISCORD_CHANNEL_ID": "123456789",
                "DISCORD_TEST_ALLOW_BOT_REPLIES": "true",
            }
            with patch.dict("os.environ", env):
                bridge = build_discord_bridge_from_environment(store)
            assert bridge is not None
            assert bridge._primary_token == "fake-token"
            assert bridge._primary_channel == "123456789"
            assert bridge._allow_bot_replies is True

    def test_primary_token_prefers_dbai_testbot_over_legacy_discord_bot_token(self):
        # Robust precedence: the correctly-named DBAI_TESTBOT must win over the legacy
        # DISCORD_BOT_TOKEN, so a stale DISCORD_BOT_TOKEN can never hijack the bridge.
        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            env = {
                "SIM_HITL_MODE": "",
                "DBAI_TESTBOT": "dbai-testbot-token",
                "DISCORD_TEST_BOT_TOKEN": "team-env-testbot-token",
                "DISCORD_BOT_TOKEN": "legacy-githublink-token",
                "DISCORD_CHANNEL_ID": "123456789",
            }
            with patch.dict("os.environ", env):
                bridge = build_discord_bridge_from_environment(store)
            assert bridge is not None
            assert bridge._primary_token == "dbai-testbot-token"

    def test_escalation_token_from_boss_nass_bot_token(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            env = {
                "DISCORD_BOT_TOKEN": "dbai-token",
                "DISCORD_CHANNEL_ID": "111",
                "BOSS_NASS_BOT_TOKEN": "explicit-token",
                "DISCORD_ESCALATION_CHANNEL_ID": "222",
                "DISCORD_TEST_ALLOW_BOT_REPLIES": "true",
            }
            with patch.dict("os.environ", env):
                bridge = build_discord_bridge_from_environment(store)
            assert bridge._escalation_token == "explicit-token"
            assert bridge._escalation_channel == "222"

    def test_escalation_token_from_dbai_bossbot_vault(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            env = {
                "DISCORD_BOT_TOKEN": "dbai-token",
                "DISCORD_CHANNEL_ID": "111",
                "DBAI_BOSSBOT": "vault-injected-token",
                "DISCORD_ESCALATION_CHANNEL_ID": "222",
                "DISCORD_TEST_ALLOW_BOT_REPLIES": "true",
            }
            with patch.dict("os.environ", env):
                bridge = build_discord_bridge_from_environment(store)
            assert bridge._escalation_token == "vault-injected-token"

    def test_escalation_token_precedence(self):
        """BOSS_NASS_BOT_TOKEN > DBAI_BOSSBOT > fallback"""
        with tempfile.TemporaryDirectory() as tmpdir:
            store = _make_store(tmpdir)
            env = {
                "DISCORD_BOT_TOKEN": "fallback",
                "DISCORD_CHANNEL_ID": "111",
                "DBAI_BOSSBOT": "new-vault",
                "BOSS_NASS_BOT_TOKEN": "explicit",
            }
            with patch.dict("os.environ", env):
                bridge = build_discord_bridge_from_environment(store)
            assert bridge._escalation_token == "explicit"


# ── U5: standalone (non-reply) human messages ─────────────────────────────────


def _bot_notification(checkpoint_id: str) -> dict:
    """A top-level bot notification announcing a checkpoint (Discord format, no reply ref)."""
    return {
        "id": f"notif_{checkpoint_id}",
        "content": f"⏸ HITL Checkpoint — action required\nCheckpoint: `{checkpoint_id}`",
        "author": {"id": "botX", "username": "DBAI-TestBot", "bot": True},
        "timestamp": _now_iso(),
    }


def _human_standalone(content: str, user_id: str = "human1") -> dict:
    """A plain human message — no Discord reply, no checkpoint id quoted."""
    return {
        "id": f"msg_{user_id}_{content[:6]}",
        "content": content,
        "author": {"id": user_id, "username": "alice", "bot": False},
        "timestamp": _now_iso(),
    }


class TestStandaloneHumanReply:
    """U5 — a human's natural standalone reply (no Discord 'Reply', no id) should resolve the
    most recent pending checkpoint, while staying safe against unrelated chatter and multiple
    open checkpoints."""

    def test_standalone_message_after_notification_is_matched(self):
        ckpt = "production_waiting_verify_20260601_000001"
        # Newest-first: human reply, then the checkpoint notification.
        messages = [_human_standalone("verified"), _bot_notification(ckpt)]
        match = _find_reply_for_checkpoint(messages, ckpt, own_bot_user_id=None, allow_bot_replies=False)
        assert match is not None and match["content"] == "verified"

    def test_standalone_message_without_notification_is_ignored(self):
        # No checkpoint notification in the channel → nothing to anchor the reply to.
        messages = [_human_standalone("verified")]
        match = _find_reply_for_checkpoint(messages, "ckpt_absent", own_bot_user_id=None, allow_bot_replies=False)
        assert match is None

    def test_unrelated_chatter_is_not_treated_as_a_decision(self):
        ckpt = "production_waiting_verify_20260601_000002"
        messages = [_human_standalone("brb getting coffee ☕"), _bot_notification(ckpt)]
        match = _find_reply_for_checkpoint(messages, ckpt, own_bot_user_id=None, allow_bot_replies=False)
        assert match is None

    def test_message_before_notification_is_ignored(self):
        ckpt = "production_waiting_verify_20260601_000003"
        # Notification is newest (index 0); the human "verified" is older (index 1) → posted
        # before the prompt, so it cannot be a response to it.
        messages = [_bot_notification(ckpt), _human_standalone("verified")]
        match = _find_reply_for_checkpoint(messages, ckpt, own_bot_user_id=None, allow_bot_replies=False)
        assert match is None

    def test_ambiguous_reply_resolves_only_the_most_recent_checkpoint(self):
        older = "build_waiting_pr_review_20260601_000004"
        newer = "production_waiting_verify_20260601_000005"
        # Newest-first: human "approve", newer checkpoint notif, older checkpoint notif.
        messages = [
            _human_standalone("approve"),
            _bot_notification(newer),
            _bot_notification(older),
        ]
        # The newer checkpoint owns the standalone reply...
        newer_match = _find_reply_for_checkpoint(messages, newer, own_bot_user_id=None, allow_bot_replies=False)
        assert newer_match is not None and newer_match["content"] == "approve"
        # ...and the older one must NOT also be resolved by the same message.
        older_match = _find_reply_for_checkpoint(messages, older, own_bot_user_id=None, allow_bot_replies=False)
        assert older_match is None

    def test_pr_url_standalone_counts_as_a_decision(self):
        ckpt = "build_waiting_dev_20260601_000006"
        messages = [_human_standalone("https://github.com/org/repo/pull/7"), _bot_notification(ckpt)]
        match = _find_reply_for_checkpoint(messages, ckpt, own_bot_user_id=None, allow_bot_replies=False)
        assert match is not None and "github.com" in match["content"]

    def test_looks_like_decision_guard(self):
        assert _looks_like_decision("approve") is True
        assert _looks_like_decision("verified") is True
        assert _looks_like_decision("issue found") is True
        assert _looks_like_decision("https://github.com/x/y/pull/1") is True
        assert _looks_like_decision("just chatting here") is False
        assert _looks_like_decision("") is False
