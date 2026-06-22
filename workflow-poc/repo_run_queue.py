"""In-memory admission queue for member-targeted test runs (honors FR-016 without breaking FR-015).

When a run is triggered, its access token only exists in the request. Rather than reject at capacity
(which would drop the work), we hold the run — token included — in an in-process queue and start it
when a concurrency slot frees. The token lives ONLY in memory here, in the queued item, and is
dropped the instant the job starts; it is never written to the DB, a log, or anywhere durable. This
reconciles "queue, don't reject" (FR-016) with "never persist the token" (FR-015): the in-memory
window simply widens to include the wait.

The real concurrency cap is enforced against a DB count of in-flight runs (``count_in_flight_repo_runs``)
so it is correct across the separate API and runner processes; this queue only decides *admission*.

At larger scale this in-process queue becomes a durable/shared queue and the token is replaced by
just-in-time, short-lived per-job credentials — see specs/001-point-to-any-repo (A→B→B'+C path).
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass

from repo_run import RepoRunTarget, RunOutcome, TestRunResult

logger = logging.getLogger(__name__)


@dataclass
class QueuedRun:
    """One run waiting for a concurrency slot. Holds the token in memory only, until the job starts."""

    run_id: str
    target: RepoRunTarget
    access_token: str  # in-memory only; dropped when the job starts (never persisted)
    callback_token: str
    timeout_seconds: int


class RepoRunQueue:
    """A bounded in-process FIFO of pending runs, drained as capacity frees."""

    def __init__(self, max_depth: int = 50) -> None:
        self._items: deque[QueuedRun] = deque()
        self._max_depth = max_depth

    def depth(self) -> int:
        """Current number of waiting runs."""
        return len(self._items)

    def enqueue(self, item: QueuedRun) -> bool:
        """Add a run to the queue. Returns False only when the queue is full (true overload → 503)."""
        if len(self._items) >= self._max_depth:
            return False
        self._items.append(item)
        return True

    def process_pending(self, store, executor, cap: int, callback_base_url: str) -> int:
        """Start as many queued runs as free capacity allows; return how many were started.

        Capacity is the DB-backed in-flight count vs ``cap`` (cross-process correct). A no-op when no
        executor is configured. Single-threaded callers only (the FastAPI event loop), so no locking.
        """
        if executor is None:
            return 0
        started = 0
        while self._items and store.count_in_flight_repo_runs() < cap:
            item = self._items.popleft()
            if self._start_one(store, executor, item, callback_base_url):
                started += 1
        return started

    def _start_one(self, store, executor, item: QueuedRun, callback_base_url: str) -> bool:
        """Start one run's job. On failure, record an aborted result (never a silent success)."""
        callback_url = f"{callback_base_url.rstrip('/')}/api/build-runs/{item.run_id}/test-results"
        try:
            executor.start(
                item.target, item.access_token, callback_url, item.callback_token, item.timeout_seconds
            )
        except Exception as start_error:  # AtCapacity shouldn't fire (queue is the gate); be defensive
            logger.error("Failed to start queued run %s: %s", item.run_id, start_error)
            store.upsert_build_run_test_result(
                item.run_id,
                TestRunResult(
                    outcome=RunOutcome.ABORTED.value,
                    summary=f"Could not start test run: {start_error}",
                    repo_ref=item.target.repo_ref,
                ),
            )
            store.consume_callback_grant(item.run_id, item.callback_token)  # mark done → not in-flight
            return False
        store.mark_callback_started(item.run_id)
        # item (and its token) goes out of scope here → token dropped.
        return True
