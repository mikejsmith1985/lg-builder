"""
Unit tests for automated checkpoint/stop-event maintenance.

Verify that only TERMINAL items past the retention window are purged and that pending
human reviews are always preserved.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from checkpoint_maintenance import (
    DEFAULT_CLEANUP_RETENTION_DAYS,
    purge_resolved_checkpoint_files,
    resolve_retention_days,
    run_checkpoint_maintenance,
)


def _write_checkpoint(directory, checkpoint_id: str, approval_status: str, resolved_at: datetime | None):
    payload = {"ticket_id": checkpoint_id, "approval_status": approval_status}
    if resolved_at is not None:
        payload["approval_updated_at"] = resolved_at.isoformat()
    path = os.path.join(str(directory), f"{checkpoint_id}.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle)
    return path


def test_purges_old_terminal_checkpoints_but_keeps_pending_and_recent(tmp_path):
    """GIVEN old-terminal, recent-terminal, and pending checkpoints WHEN purged THEN only the
    old terminal one is deleted; pending is always kept."""
    now = datetime(2026, 5, 29, 12, 0, 0, tzinfo=timezone.utc)
    cutoff = now - timedelta(days=3)

    old_terminal = _write_checkpoint(tmp_path, "old_terminal", "approved", now - timedelta(days=5))
    recent_terminal = _write_checkpoint(tmp_path, "recent_terminal", "rejected", now - timedelta(days=1))
    old_pending = _write_checkpoint(tmp_path, "old_pending", "pending", now - timedelta(days=10))

    purged = purge_resolved_checkpoint_files(str(tmp_path), cutoff)

    assert purged == 1
    assert not os.path.exists(old_terminal)
    assert os.path.exists(recent_terminal)
    assert os.path.exists(old_pending)  # pending is never purged regardless of age


def test_terminal_without_timestamp_falls_back_to_file_mtime(tmp_path):
    """GIVEN a terminal checkpoint with no resolution timestamp WHEN purged THEN file mtime decides."""
    now = datetime(2026, 5, 29, 12, 0, 0, tzinfo=timezone.utc)
    cutoff = now - timedelta(days=3)
    path = _write_checkpoint(tmp_path, "no_ts_terminal", "modified", resolved_at=None)
    old_epoch = (now - timedelta(days=9)).timestamp()
    os.utime(path, (old_epoch, old_epoch))

    purged = purge_resolved_checkpoint_files(str(tmp_path), cutoff)

    assert purged == 1
    assert not os.path.exists(path)


def test_run_checkpoint_maintenance_combines_file_and_store_purges(tmp_path):
    """GIVEN a store WHEN maintenance runs THEN it purges old terminal files and calls the
    store's resolved-event purge with the cutoff."""
    now = datetime(2026, 5, 29, 12, 0, 0, tzinfo=timezone.utc)
    _write_checkpoint(tmp_path, "old_terminal", "approved", now - timedelta(days=5))

    captured = {}

    class _FakeStore:
        def purge_resolved_stop_events_older_than(self, cutoff_timestamp_iso: str) -> int:
            captured["cutoff"] = cutoff_timestamp_iso
            return 7

    files_purged, events_purged = run_checkpoint_maintenance(str(tmp_path), _FakeStore(), now, retention_days=3)

    assert files_purged == 1
    assert events_purged == 7
    assert captured["cutoff"] == (now - timedelta(days=3)).isoformat()


def test_resolve_retention_days_default_and_override():
    """GIVEN env config WHEN resolving retention THEN default is 3 and a valid override wins."""
    env_clean = {k: v for k, v in os.environ.items() if k != "CLEANUP_RETENTION_DAYS"}
    with patch.dict(os.environ, env_clean, clear=True):
        assert resolve_retention_days() == DEFAULT_CLEANUP_RETENTION_DAYS
    with patch.dict(os.environ, {"CLEANUP_RETENTION_DAYS": "10"}):
        assert resolve_retention_days() == 10
    with patch.dict(os.environ, {"CLEANUP_RETENTION_DAYS": "not-a-number"}):
        assert resolve_retention_days() == DEFAULT_CLEANUP_RETENTION_DAYS
