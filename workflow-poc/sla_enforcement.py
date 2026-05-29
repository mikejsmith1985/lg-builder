"""
Enforce the Product Owner response SLA on pending HITL checkpoints.

The admin console lets a Product Owner configure (conversation policy) how long to wait for a
response, how long after escalation before giving up, and whether to auto-reject when that
window elapses. This module enforces that rule **non-blockingly**: each poll cycle it
auto-rejects pending checkpoints whose unanswered age exceeds the configured window, writing
the same terminal "rejected" payload the runner already understands. The runner's normal
resolution path then finalizes the ticket and removes it from the poll — so unanswered tickets
reach a terminal state instead of piling up forever.

This complements `checkpoint_maintenance` (which purges already-resolved items): this one
resolves *pending* items per the SLA; the janitor later purges the resulting terminal records.
"""

from __future__ import annotations

import glob
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

logger = logging.getLogger(__name__)

# A checkpoint is still awaiting a human while its status is pending (or not yet set).
_PENDING_APPROVAL_STATUSES = frozenset({"", "pending"})


def resolve_response_sla_total_minutes(response_sla_minutes: int, escalation_sla_minutes: int) -> int:
    """Total minutes to wait — the response window plus the post-escalation window — before
    a checkpoint with no Product Owner decision is auto-rejected."""
    return max(0, int(response_sla_minutes)) + max(0, int(escalation_sla_minutes))


def _parse_iso_timestamp(raw_timestamp: Any) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp into a timezone-aware datetime, or None if unusable."""
    if not isinstance(raw_timestamp, str) or not raw_timestamp.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw_timestamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _pending_since(checkpoint_path: str, checkpoint_payload: dict[str, Any]) -> datetime:
    """When this checkpoint began waiting — prefer an explicit timestamp, else the file mtime
    (a pending checkpoint file isn't rewritten until it resolves, so mtime is the pause time)."""
    for timestamp_field in ("paused_at", "created_at", "checkpoint_created_at"):
        parsed = _parse_iso_timestamp(checkpoint_payload.get(timestamp_field))
        if parsed is not None:
            return parsed
    return datetime.fromtimestamp(os.path.getmtime(checkpoint_path), tz=timezone.utc)


def build_sla_timeout_payload(now: datetime, total_sla_minutes: int) -> dict[str, Any]:
    """The terminal auto-reject fields written when the response SLA elapses with no decision."""
    timestamp = now.isoformat()
    return {
        "approval_status": "rejected",
        "approval_notes": (
            f"Auto-rejected by runtime: no Product Owner response within the configured "
            f"{total_sla_minutes}-minute SLA."
        ),
        "approval_source": "runner_sla_timeout",
        "approval_responder_name": "workflow_runner",
        "approval_updated_at": timestamp,
        "po_response_timestamp": timestamp,
        "conversation_status": "rejected",
        "escalation_state": "timed_out",
    }


def enforce_pending_checkpoint_sla(
    checkpoint_directory: str,
    now: datetime,
    total_sla_minutes: int,
    is_auto_reject_enabled: bool,
) -> list[str]:
    """Auto-reject pending checkpoints whose unanswered age exceeds the SLA window.

    Returns the checkpoint ids that were auto-rejected. Does nothing when auto-reject is
    disabled or the SLA is 0 (treated as "wait forever"). Already-resolved checkpoints are
    never touched; original fields (e.g. po_questions) are preserved and only the approval
    fields are set, so the runner finalizes the ticket as rejected on its next cycle.
    """
    if not is_auto_reject_enabled or total_sla_minutes <= 0:
        return []

    cutoff = now - timedelta(minutes=total_sla_minutes)
    auto_rejected_checkpoint_ids: list[str] = []

    for checkpoint_path in glob.glob(os.path.join(checkpoint_directory, "*.json")):
        try:
            with open(checkpoint_path, "r", encoding="utf-8") as checkpoint_file:
                checkpoint_payload = json.load(checkpoint_file)
        except (OSError, json.JSONDecodeError):
            continue

        approval_status = str(checkpoint_payload.get("approval_status", "pending")).lower()
        if approval_status not in _PENDING_APPROVAL_STATUSES:
            continue  # already resolved — leave it for the maintenance janitor
        if _pending_since(checkpoint_path, checkpoint_payload) > cutoff:
            continue  # still within the SLA window

        checkpoint_payload.update(build_sla_timeout_payload(now, total_sla_minutes))
        checkpoint_id = os.path.splitext(os.path.basename(checkpoint_path))[0]
        temporary_path = f"{checkpoint_path}.tmp"
        try:
            with open(temporary_path, "w", encoding="utf-8") as temporary_file:
                json.dump(checkpoint_payload, temporary_file, indent=2, sort_keys=True)
            os.replace(temporary_path, checkpoint_path)
        except OSError:
            continue

        auto_rejected_checkpoint_ids.append(checkpoint_id)
        logger.info(
            "Response SLA elapsed (%d min) with no decision — auto-rejected checkpoint %s.",
            total_sla_minutes,
            checkpoint_id,
        )

    return auto_rejected_checkpoint_ids
