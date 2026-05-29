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
