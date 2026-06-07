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
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

# A checkpoint is still awaiting a human while its status is pending (or not yet set).
_PENDING_APPROVAL_STATUSES = frozenset({"", "pending"})


def _is_hitl_checkpoint_payload(payload: dict[str, Any]) -> bool:
    """Return True only for genuine HITL checkpoint files, not other JSON in the directory.

    The checkpoint directory can contain non-checkpoint JSON files (keyed by run id, e.g.
    "esc_496c1a92.json") that have no `approval_status` field, so a naive
    `.get("approval_status", "pending")` would treat them as pending checkpoints and wrongly
    auto-reject them (posting phantom auto-reject alerts). A real HITL checkpoint always carries
    an explicit approval_status, so its presence is the reliable discriminator.
    """
    return "approval_status" in payload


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


def _parse_pending_since(payload: dict[str, Any]) -> Optional[datetime]:
    """When this checkpoint began waiting — prefer an explicit timestamp field."""
    for timestamp_field in ("paused_at", "created_at", "checkpoint_created_at", "timestamp"):
        parsed = _parse_iso_timestamp(payload.get(timestamp_field))
        if parsed is not None:
            return parsed
    return None


def _write_checkpoint_atomically(checkpoint_file: Path, payload: dict[str, Any]) -> None:
    """Write a checkpoint payload atomically via a sibling .tmp file then rename."""
    temporary_path = checkpoint_file.with_suffix(".json.tmp")
    with open(temporary_path, "w", encoding="utf-8") as temporary_file:
        json.dump(payload, temporary_file, indent=2, sort_keys=True)
    os.replace(temporary_path, checkpoint_file)


def escalate_pending_checkpoints(
    checkpoint_directory: str,
    now: datetime,
    response_sla_minutes: int,
) -> list[str]:
    """Fire tier-1 escalation: checkpoints past response_sla_minutes but not yet escalated or rejected.

    Stamps escalation_state and escalation_notified_at on qualifying checkpoints and returns their
    ids. Idempotent — already-stamped checkpoints are skipped so repeated calls do not re-notify.
    """
    escalated_ids: list[str] = []
    if response_sla_minutes <= 0:
        return escalated_ids

    cutoff = now - timedelta(minutes=response_sla_minutes)

    try:
        checkpoint_files = [
            checkpoint_file
            for checkpoint_file in Path(checkpoint_directory).iterdir()
            if checkpoint_file.suffix == ".json" and not checkpoint_file.name.startswith("hitl_")
        ]
    except (FileNotFoundError, OSError):
        return escalated_ids

    for checkpoint_file in checkpoint_files:
        try:
            payload = json.loads(checkpoint_file.read_text(encoding="utf-8"))
            if not _is_hitl_checkpoint_payload(payload):
                continue  # workflow state-persistence file, not a HITL checkpoint
            approval_status = str(payload.get("approval_status", "pending")).lower()
            if approval_status not in _PENDING_APPROVAL_STATUSES:
                continue
            if payload.get("escalation_state") in ("escalated", "timed_out"):
                continue  # already escalated or rejected — skip
            if payload.get("escalation_notified_at"):
                continue  # already notified — idempotency guard
            pending_since = _parse_pending_since(payload)
            if pending_since is None or pending_since > cutoff:
                continue
            # Stamp the escalation state and write atomically.
            payload["escalation_state"] = "escalated"
            payload["escalation_notified_at"] = now.isoformat()
            _write_checkpoint_atomically(checkpoint_file, payload)
            escalated_ids.append(checkpoint_file.stem)
            logger.info(
                "Response SLA tier-1 elapsed (%d min) — escalating checkpoint %s.",
                response_sla_minutes,
                checkpoint_file.stem,
            )
        except Exception:
            continue

    return escalated_ids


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
    on_rejected: Optional[Callable[[str, dict[str, Any]], None]] = None,
    escalation_window_minutes: int = 0,
) -> list[str]:
    """Auto-reject pending checkpoints whose unanswered age exceeds the SLA window.

    Returns the checkpoint ids that were auto-rejected. Does nothing when auto-reject is
    disabled or the SLA is 0 (treated as "wait forever"). Already-resolved checkpoints are
    never touched; original fields (e.g. po_questions) are preserved and only the approval
    fields are set, so the runner finalizes the ticket as rejected on its next cycle.

    When ``on_rejected`` is provided it is called with (checkpoint_id, payload) after each
    successful write so callers can dispatch escalation notifications without this module
    needing to know about the notification layer.

    ``escalation_window_minutes`` grants a senior reviewer the full post-escalation window,
    measured from the moment they were actually alerted. Once a checkpoint has been escalated
    (``escalation_state == "escalated"`` with an ``escalation_notified_at`` stamp), its deadline
    is extended to at least ``escalation_notified_at + escalation_window_minutes`` so a reviewer who
    was just notified is never auto-rejected out from under their reply. The extension only ever
    pushes the deadline later (``max`` of the two), so it never rejects earlier than the base SLA.
    """
    if not is_auto_reject_enabled or total_sla_minutes <= 0:
        return []

    auto_rejected_checkpoint_ids: list[str] = []

    for checkpoint_path in glob.glob(os.path.join(checkpoint_directory, "*.json")):
        try:
            with open(checkpoint_path, "r", encoding="utf-8") as checkpoint_file:
                checkpoint_payload = json.load(checkpoint_file)
        except (OSError, json.JSONDecodeError):
            continue

        if not _is_hitl_checkpoint_payload(checkpoint_payload):
            continue  # workflow state-persistence file, not a HITL checkpoint
        approval_status = str(checkpoint_payload.get("approval_status", "pending")).lower()
        if approval_status not in _PENDING_APPROVAL_STATUSES:
            continue  # already resolved — leave it for the maintenance janitor

        deadline = _pending_since(checkpoint_path, checkpoint_payload) + timedelta(minutes=total_sla_minutes)
        if escalation_window_minutes > 0 and str(checkpoint_payload.get("escalation_state")) == "escalated":
            escalated_at = _parse_iso_timestamp(checkpoint_payload.get("escalation_notified_at"))
            if escalated_at is not None:
                deadline = max(deadline, escalated_at + timedelta(minutes=escalation_window_minutes))
        if now < deadline:
            continue  # still within the (possibly escalation-extended) SLA window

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
        if on_rejected is not None:
            try:
                on_rejected(checkpoint_id, checkpoint_payload)
            except Exception as callback_error:
                logger.warning(
                    "on_rejected callback failed for checkpoint %s: %s",
                    checkpoint_id,
                    callback_error,
                )

    return auto_rejected_checkpoint_ids
