"""
Tests for the build/production HITL button components (Phase 3c).

Buttons replace polled text replies: each carries a (decision, checkpoint) custom_id that the
interactions endpoint resolves. Pure logic + an injected poster — no Discord/network.
"""

from __future__ import annotations

from discord_hitl_buttons import build_checkpoint_components, post_checkpoint_buttons
from discord_interactions import parse_hitl_custom_id


def _decisions(components):
    """Extract the decisions encoded in a components action-row's button custom_ids."""
    row = components[0]
    return [parse_hitl_custom_id(b["custom_id"])[0] for b in row["components"]]


def test_pr_review_has_approve_and_two_rejects():
    comps = build_checkpoint_components("build_waiting_pr_review_20260605_120000_002", "WAITING_PR_REVIEW")
    assert comps is not None
    assert _decisions(comps) == ["approve", "reject_code", "reject_requirements"]
    # Every button's custom_id round-trips to the right checkpoint.
    for button in comps[0]["components"]:
        assert parse_hitl_custom_id(button["custom_id"])[1] == "build_waiting_pr_review_20260605_120000_002"
        assert len(button["custom_id"]) <= 100


def test_production_verify_has_verified_and_issue_found():
    comps = build_checkpoint_components("production_waiting_verify_20260605_120000_003", "VERIFYING_PRODUCTION")
    assert _decisions(comps) == ["verified", "issue_found"]


def test_waiting_dev_has_no_buttons():
    """PR-URL submission isn't a button decision — falls back to the existing text/modal path."""
    assert build_checkpoint_components("build_waiting_dev_x", "WAITING_DEV") is None


def test_intake_has_no_buttons():
    assert build_checkpoint_components("waiting_po_input_x", "WAITING_PO_INPUT") is None


def test_accepts_enum_like_status():
    class _S:
        value = "VERIFYING_PRODUCTION"

    assert build_checkpoint_components("production_waiting_verify_y", _S()) is not None


def test_post_dispatches_for_decision_checkpoint():
    captured = {}

    def fake_post(bot_token, channel_id, payload):
        captured["token"] = bot_token
        captured["channel"] = channel_id
        captured["payload"] = payload
        return True

    ok = post_checkpoint_buttons(
        "tok", "999", "PR ready for review (checkpoint build_waiting_pr_review_z)",
        "build_waiting_pr_review_z", "WAITING_PR_REVIEW", post_fn=fake_post,
    )
    assert ok is True
    assert captured["channel"] == "999"
    assert "components" in captured["payload"]
    assert captured["payload"]["components"][0]["components"][0]["label"] == "Approve"


def test_post_is_noop_for_non_decision_checkpoint():
    calls = []
    ok = post_checkpoint_buttons(
        "tok", "999", "questions...", "waiting_po_input_z", "WAITING_PO_INPUT",
        post_fn=lambda *a: calls.append(a) or True,
    )
    assert ok is False
    assert calls == []
