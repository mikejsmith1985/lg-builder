"""
Per-trigger heartbeat store: records the last cycle outcome for each named trigger.

Written by run_trigger_cycle() after every cycle; read by GET /api/pipeline/trigger-status
so the TriggerHealthBar can show green / amber (stale) / red (error) / grey (disabled).
Lives in the same workflow_state SQLite database as the link registry.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from typing import Optional

TRIGGER_HEARTBEATS_TABLE = "trigger_heartbeats"

# Human-friendly display names keyed by trigger.name.
_DISPLAY_NAMES: dict[str, str] = {
    "jira_done_close": "Close-loop",
    "production_monitor": "Production monitor",
    "jira_snow_sync": "Jira↔SNow sync",
}

_DEFAULT_EXPECTED_INTERVAL_SECONDS = 30


@dataclass
class TriggerHeartbeat:
    """Snapshot of a single trigger's last cycle state, suitable for the health bar."""

    trigger_name: str
    display_name: str
    last_cycle_at: Optional[str]   # ISO-8601 UTC timestamp, or None if never run
    last_cycle_ok: bool
    last_error: Optional[str]
    is_enabled: bool
    cycle_count: int
    expected_interval_seconds: int


class TriggerHeartbeatStore:
    """SQLite-backed store that records one row per trigger, updated each cycle.

    A cycle that raises an exception records last_cycle_ok=False and populates last_error.
    A cycle where the trigger reported is_enabled=False records that state but does not
    clear an existing error (the trigger is simply not running, not recovering).
    """

    def __init__(self, database_path: str) -> None:
        self._database_path = database_path
        self._ensure_schema()

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._database_path)

    def _ensure_schema(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                f"""
                CREATE TABLE IF NOT EXISTS {TRIGGER_HEARTBEATS_TABLE} (
                    trigger_name TEXT PRIMARY KEY,
                    last_cycle_at TEXT,
                    last_cycle_ok INTEGER NOT NULL DEFAULT 1,
                    last_error TEXT,
                    is_enabled INTEGER NOT NULL DEFAULT 1,
                    cycle_count INTEGER NOT NULL DEFAULT 0,
                    expected_interval_seconds INTEGER NOT NULL DEFAULT {_DEFAULT_EXPECTED_INTERVAL_SECONDS}
                )
                """
            )
            conn.commit()

    def record_cycle(
        self,
        trigger_name: str,
        ok: bool,
        error: Optional[str] = None,
        is_enabled: bool = True,
        expected_interval_seconds: int = _DEFAULT_EXPECTED_INTERVAL_SECONDS,
    ) -> bool:
        """Record the outcome of one trigger cycle. Returns True when a new error transition occurs.

        A new error transition means: the previous record was ok=True and this call has ok=False.
        Callers use this to decide whether to fire an ops alert (only on the first failure in a run).
        """
        with closing(self._connect()) as conn:
            existing = conn.execute(
                f"SELECT last_cycle_ok, cycle_count FROM {TRIGGER_HEARTBEATS_TABLE} WHERE trigger_name = ?",
                (trigger_name,),
            ).fetchone()
            was_ok = bool(existing[0]) if existing else True
            cycle_count = (existing[1] if existing else 0) + 1
            conn.execute(
                f"""
                INSERT INTO {TRIGGER_HEARTBEATS_TABLE}
                    (trigger_name, last_cycle_at, last_cycle_ok, last_error, is_enabled, cycle_count, expected_interval_seconds)
                VALUES (?, datetime('now'), ?, ?, ?, ?, ?)
                ON CONFLICT(trigger_name) DO UPDATE SET
                    last_cycle_at = datetime('now'),
                    last_cycle_ok = excluded.last_cycle_ok,
                    last_error = excluded.last_error,
                    is_enabled = excluded.is_enabled,
                    cycle_count = excluded.cycle_count,
                    expected_interval_seconds = excluded.expected_interval_seconds
                """,
                (trigger_name, int(ok), error if not ok else None, int(is_enabled), cycle_count, expected_interval_seconds),
            )
            conn.commit()
        return was_ok and not ok  # True only on the first transition from ok → error

    def all_heartbeats(self) -> list[TriggerHeartbeat]:
        """Return one snapshot per known trigger, ordered by trigger_name."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"""
                SELECT trigger_name, last_cycle_at, last_cycle_ok, last_error,
                       is_enabled, cycle_count, expected_interval_seconds
                FROM {TRIGGER_HEARTBEATS_TABLE}
                ORDER BY trigger_name
                """
            ).fetchall()
        return [
            TriggerHeartbeat(
                trigger_name=row[0],
                display_name=_DISPLAY_NAMES.get(row[0], row[0]),
                last_cycle_at=row[1],
                last_cycle_ok=bool(row[2]),
                last_error=row[3],
                is_enabled=bool(row[4]),
                cycle_count=row[5],
                expected_interval_seconds=row[6],
            )
            for row in rows
        ]
