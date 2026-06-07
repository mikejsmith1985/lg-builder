"""
Unit tests for Product Owner response SLA enforcement.

Verify that pending checkpoints past the configured SLA are auto-rejected (so they finalize
and leave the poll), while within-SLA and already-resolved checkpoints are left untouched and
the auto-reject toggle / "wait forever" (SLA 0) are respected.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

from sla_enforcement import (
    enforce_pending_checkpoint_sla,
    resolve_response_sla_total_minutes,
)


def _write_checkpoint(directory, checkpoint_id: str, approval_status: str, paused_at: datetime | None):
    payload = {"ticket_id": checkpoint_id, "approval_status": approval_status, "po_questions": ["Q1?"]}
    if paused_at is not None:
        payload["paused_at"] = paused_at.isoformat()
    path = os.path.join(str(directory), f"{checkpoint_id}.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    return path


def _status(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["approval_status"]


def test_total_sla_is_response_plus_escalation():
    assert resolve_response_sla_total_minutes(60, 240) == 300
    assert resolve_response_sla_total_minutes(0, 0) == 0


def test_auto_rejects_only_pending_past_the_sla(tmp_path):
    """GIVEN pending-overdue, pending-recent, and already-resolved checkpoints WHEN the SLA is
    enforced THEN only the overdue pending one is auto-rejected; the others are untouched."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    total_sla_minutes = 300  # 5 hours

    overdue = _write_checkpoint(tmp_path, "overdue", "pending", now - timedelta(minutes=400))
    recent = _write_checkpoint(tmp_path, "recent", "pending", now - timedelta(minutes=30))
    resolved = _write_checkpoint(tmp_path, "already", "approved", now - timedelta(minutes=999))

    rejected_ids = enforce_pending_checkpoint_sla(str(tmp_path), now, total_sla_minutes, is_auto_reject_enabled=True)

    assert rejected_ids == ["overdue"]
    assert _status(overdue) == "rejected"
    assert _status(recent) == "pending"      # within SLA
    assert _status(resolved) == "approved"   # already resolved, never touched


def test_preserves_original_fields_when_auto_rejecting(tmp_path):
    """GIVEN an overdue checkpoint WHEN auto-rejected THEN original fields (po_questions) survive
    and the terminal audit fields are added."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    path = _write_checkpoint(tmp_path, "overdue", "pending", now - timedelta(minutes=600))

    enforce_pending_checkpoint_sla(str(tmp_path), now, 300, is_auto_reject_enabled=True)

    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    assert payload["approval_status"] == "rejected"
    assert payload["approval_source"] == "runner_sla_timeout"
    assert payload["po_questions"] == ["Q1?"]  # original content preserved
    assert "300-minute SLA" in payload["approval_notes"]


def test_disabled_auto_reject_leaves_everything_pending(tmp_path):
    """GIVEN auto-reject disabled WHEN enforcing THEN overdue checkpoints stay pending."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    overdue = _write_checkpoint(tmp_path, "overdue", "pending", now - timedelta(minutes=999))

    rejected_ids = enforce_pending_checkpoint_sla(str(tmp_path), now, 300, is_auto_reject_enabled=False)

    assert rejected_ids == []
    assert _status(overdue) == "pending"


def test_zero_sla_means_wait_forever(tmp_path):
    """GIVEN an SLA of 0 (wait forever) WHEN enforcing THEN nothing is auto-rejected."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    overdue = _write_checkpoint(tmp_path, "overdue", "pending", now - timedelta(minutes=99999))

    rejected_ids = enforce_pending_checkpoint_sla(str(tmp_path), now, 0, is_auto_reject_enabled=True)

    assert rejected_ids == []
    assert _status(overdue) == "pending"


def test_on_rejected_callback_fires_for_each_auto_rejected_checkpoint(tmp_path):
    """GIVEN two overdue checkpoints WHEN auto-rejected THEN on_rejected fires once per checkpoint."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    _write_checkpoint(tmp_path, "cp_a", "pending", now - timedelta(minutes=500))
    _write_checkpoint(tmp_path, "cp_b", "pending", now - timedelta(minutes=600))

    fired: list[str] = []
    enforce_pending_checkpoint_sla(
        str(tmp_path), now, 300, is_auto_reject_enabled=True,
        on_rejected=lambda cid, _payload: fired.append(cid),
    )

    assert sorted(fired) == ["cp_a", "cp_b"]


def test_on_rejected_callback_not_fired_when_auto_reject_disabled(tmp_path):
    """GIVEN auto-reject disabled WHEN enforcing THEN on_rejected is never called."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    _write_checkpoint(tmp_path, "overdue", "pending", now - timedelta(minutes=999))

    fired: list[str] = []
    enforce_pending_checkpoint_sla(
        str(tmp_path), now, 300, is_auto_reject_enabled=False,
        on_rejected=lambda cid, _payload: fired.append(cid),
    )

    assert fired == []


def test_on_rejected_callback_failure_does_not_abort_remaining_checkpoints(tmp_path):
    """GIVEN a callback that raises WHEN enforcing THEN the other checkpoints are still processed."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    p_a = _write_checkpoint(tmp_path, "cp_a", "pending", now - timedelta(minutes=400))
    p_b = _write_checkpoint(tmp_path, "cp_b", "pending", now - timedelta(minutes=500))

    def _exploding_callback(cid: str, _payload: dict) -> None:
        raise RuntimeError("simulated webhook failure")

    rejected_ids = enforce_pending_checkpoint_sla(
        str(tmp_path), now, 300, is_auto_reject_enabled=True,
        on_rejected=_exploding_callback,
    )

    assert len(rejected_ids) == 2
    assert _status(p_a) == "rejected"
    assert _status(p_b) == "rejected"


# ── escalate_pending_checkpoints ───────────────────────────────────────────────

from sla_enforcement import escalate_pending_checkpoints  # noqa: E402 (appended below existing imports)


def test_escalate_stamps_escalation_state_on_overdue_pending_checkpoint(tmp_path):
    """GIVEN a checkpoint past response_sla_minutes WHEN escalated THEN escalation_state is set."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    path = _write_checkpoint(tmp_path, "cp1", "pending", now - timedelta(minutes=90))

    escalated = escalate_pending_checkpoints(str(tmp_path), now, response_sla_minutes=60)

    assert escalated == ["cp1"]
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)
    assert payload["escalation_state"] == "escalated"
    assert "escalation_notified_at" in payload


def test_escalate_skips_checkpoint_within_response_sla(tmp_path):
    """GIVEN a checkpoint still within the response window WHEN escalated THEN it is not touched."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    path = _write_checkpoint(tmp_path, "recent", "pending", now - timedelta(minutes=30))

    escalated = escalate_pending_checkpoints(str(tmp_path), now, response_sla_minutes=60)

    assert escalated == []
    with open(path, encoding="utf-8") as f:
        assert "escalation_state" not in json.load(f)


def test_escalate_is_idempotent_when_already_escalated(tmp_path):
    """GIVEN a checkpoint already stamped escalated WHEN escalate runs again THEN it is skipped."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    path = _write_checkpoint(tmp_path, "already", "pending", now - timedelta(minutes=200))
    with open(path, encoding="utf-8") as f:
        payload = json.load(f)
    payload["escalation_state"] = "escalated"
    payload["escalation_notified_at"] = (now - timedelta(minutes=30)).isoformat()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f)

    escalated = escalate_pending_checkpoints(str(tmp_path), now, response_sla_minutes=60)

    assert escalated == []


def test_escalate_skips_already_rejected_checkpoints(tmp_path):
    """GIVEN a checkpoint already auto-rejected WHEN escalating THEN it is not re-escalated."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    path = _write_checkpoint(tmp_path, "done", "rejected", now - timedelta(minutes=999))

    escalated = escalate_pending_checkpoints(str(tmp_path), now, response_sla_minutes=60)

    assert escalated == []
    with open(path, encoding="utf-8") as f:
        assert "escalation_state" not in json.load(f)


def test_escalate_zero_sla_escalates_nothing(tmp_path):
    """GIVEN response_sla_minutes=0 (wait forever) WHEN escalating THEN nothing is escalated."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    _write_checkpoint(tmp_path, "overdue", "pending", now - timedelta(minutes=99999))

    escalated = escalate_pending_checkpoints(str(tmp_path), now, response_sla_minutes=0)

    assert escalated == []


# ── escalation grants a fresh review window before auto-reject ──────────────────


def _write_escalated_checkpoint(directory, checkpoint_id, paused_at, escalation_notified_at):
    """Write a pending checkpoint already stamped escalated at a given moment."""
    payload = {
        "ticket_id": checkpoint_id,
        "approval_status": "pending",
        "po_questions": ["Q1?"],
        "paused_at": paused_at.isoformat(),
        "escalation_state": "escalated",
        "escalation_notified_at": escalation_notified_at.isoformat(),
    }
    path = os.path.join(str(directory), f"{checkpoint_id}.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    return path


def test_escalation_window_defers_auto_reject_until_reviewer_window_elapses(tmp_path):
    """GIVEN an escalated checkpoint whose base SLA has elapsed but whose post-escalation reviewer
    window has NOT WHEN enforcing with an escalation window THEN it is not auto-rejected — the
    senior reviewer is not rejected out from under their reply."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    # Paused 4 min ago, escalated 30 s ago. total_sla = 3 (base elapsed), escalation window = 2 min.
    path = _write_escalated_checkpoint(
        tmp_path, "cp_escalated", paused_at=now - timedelta(minutes=4),
        escalation_notified_at=now - timedelta(seconds=30),
    )

    rejected = enforce_pending_checkpoint_sla(
        str(tmp_path), now, total_sla_minutes=3, is_auto_reject_enabled=True,
        escalation_window_minutes=2,
    )

    assert rejected == []
    assert _status(path) == "pending"  # reviewer still has time after being alerted


def test_escalation_window_auto_rejects_after_reviewer_window_elapses(tmp_path):
    """GIVEN an escalated checkpoint whose post-escalation reviewer window has also elapsed
    WHEN enforcing THEN it is auto-rejected."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    path = _write_escalated_checkpoint(
        tmp_path, "cp_escalated", paused_at=now - timedelta(minutes=10),
        escalation_notified_at=now - timedelta(minutes=5),
    )

    rejected = enforce_pending_checkpoint_sla(
        str(tmp_path), now, total_sla_minutes=3, is_auto_reject_enabled=True,
        escalation_window_minutes=2,
    )

    assert rejected == ["cp_escalated"]
    assert _status(path) == "rejected"


def test_escalation_window_never_rejects_earlier_than_base_sla(tmp_path):
    """GIVEN escalation fired LATE (so escalated_at + window is still later than paused_at + total)
    WHEN enforcing THEN the later (escalation) deadline wins — never earlier than the base SLA."""
    now = datetime(2026, 5, 29, 18, 0, 0, tzinfo=timezone.utc)
    # Base SLA (paused + 3) elapsed at -1 min, but escalation only fired 30 s ago → +2 window
    # pushes the deadline to +90 s from now, so it must NOT be rejected yet.
    path = _write_escalated_checkpoint(
        tmp_path, "cp_late_escalation", paused_at=now - timedelta(minutes=4),
        escalation_notified_at=now - timedelta(seconds=30),
    )

    rejected = enforce_pending_checkpoint_sla(
        str(tmp_path), now, total_sla_minutes=3, is_auto_reject_enabled=True,
        escalation_window_minutes=2,
    )

    assert rejected == []
    assert _status(path) == "pending"
