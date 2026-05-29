"""
Automated maintenance that keeps the HITL queue from growing without bound.

Two independent, safe sweeps run on the same retention window:
  * disk hygiene  — delete resolved/rejected checkpoint FILES older than the window
  * queue hygiene — delete resolved stop EVENTS older than the window from the store

Only TERMINAL items are ever removed. Pending human reviews (checkpoints still
awaiting a Product Owner, stop events with requires_response = 1) are never touched —
expiring those is a Workflow Builder SLA decision, not the janitor's job.
"""

from __future__ import annotations

import glob
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Protocol

logger = logging.getLogger(__name__)

CLEANUP_RETENTION_DAYS_ENV_VAR = "CLEANUP_RETENTION_DAYS"
DEFAULT_CLEANUP_RETENTION_DAYS = 3

# A checkpoint is safe to delete once the human decision is final.
TERMINAL_APPROVAL_STATUSES = frozenset({"approved", "modified", "rejected"})


class _ResolvedStopEventPurger(Protocol):
    """Store capability the janitor needs to prune resolved stop events."""

    def purge_resolved_stop_events_older_than(self, cutoff_timestamp_iso: str) -> int:
        ...


def resolve_retention_days() -> int:
    """Return the cleanup retention window in days from config, defaulting to 3."""
    raw_value = (os.getenv(CLEANUP_RETENTION_DAYS_ENV_VAR) or "").strip()
    if raw_value:
        try:
            parsed_days = int(raw_value)
            if parsed_days > 0:
                return parsed_days
        except ValueError:
            logger.warning("Invalid %s=%r; using default of %d days.", CLEANUP_RETENTION_DAYS_ENV_VAR, raw_value, DEFAULT_CLEANUP_RETENTION_DAYS)
    return DEFAULT_CLEANUP_RETENTION_DAYS


def _parse_iso_timestamp(raw_timestamp: Any) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp into a timezone-aware datetime, or None."""
    if not isinstance(raw_timestamp, str) or not raw_timestamp.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def purge_resolved_checkpoint_files(checkpoint_directory: str, cutoff: datetime) -> int:
    """Delete terminal checkpoint files whose resolution is older than the cutoff.

    A checkpoint is eligible only when its approval_status is terminal. Resolution time
    comes from approval_updated_at, falling back to file mtime when that field is absent.
    Pending checkpoints are skipped entirely. Returns the count of files removed.
    """
    purged_count = 0
    for checkpoint_path in glob.glob(os.path.join(checkpoint_directory, "*.json")):
        try:
            with open(checkpoint_path, "r", encoding="utf-8") as checkpoint_file:
                checkpoint_payload = json.load(checkpoint_file)
        except (OSError, json.JSONDecodeError):
            continue

        approval_status = str(checkpoint_payload.get("approval_status", "pending")).lower()
        if approval_status not in TERMINAL_APPROVAL_STATUSES:
            continue  # never remove pending work

        resolved_at = _parse_iso_timestamp(checkpoint_payload.get("approval_updated_at"))
        if resolved_at is None:
            resolved_at = datetime.fromtimestamp(os.path.getmtime(checkpoint_path), tz=timezone.utc)
        if resolved_at > cutoff:
            continue

        try:
            os.remove(checkpoint_path)
        except OSError:
            continue
        purged_count += 1

    return purged_count


def run_checkpoint_maintenance(
    checkpoint_directory: str,
    store: Optional[_ResolvedStopEventPurger],
    now: datetime,
    retention_days: int,
) -> tuple[int, int]:
    """Run both maintenance sweeps for the given retention window.

    Returns (checkpoint_files_purged, resolved_stop_events_purged). Logs a summary only
    when something was actually cleaned so quiet cycles stay quiet.
    """
    cutoff = now - timedelta(days=retention_days)
    files_purged = purge_resolved_checkpoint_files(checkpoint_directory, cutoff)

    events_purged = 0
    if store is not None:
        events_purged = store.purge_resolved_stop_events_older_than(cutoff.isoformat())

    if files_purged or events_purged:
        logger.info(
            "Checkpoint maintenance purged %d resolved checkpoint file(s) and %d resolved "
            "stop event(s) older than %d day(s).",
            files_purged,
            events_purged,
            retention_days,
        )
    return files_purged, events_purged
