"""Unit tests for the in-process admission queue (capacity gating + start/abort). No network/async."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone

import pytest

from admin_console_store import AdminConsoleStore
from repo_run import RepoRunTarget
from repo_run_queue import QueuedRun, RepoRunQueue


class _FakeExecutor:
    def __init__(self, raise_exc=None):
        self.started = []
        self._raise = raise_exc

    def start(self, target, access_token, callback_url, callback_token, timeout_seconds):
        if self._raise is not None:
            raise self._raise
        self.started.append(target.build_run_id)


@pytest.fixture
def store():
    with tempfile.TemporaryDirectory() as temp_directory:
        yield AdminConsoleStore(database_path=os.path.join(temp_directory, "t.sqlite3"))


def _enqueue_run(store, queue, run_id):
    target = RepoRunTarget(run_id, "github.com", "octocat", "hello-world", owner_key="A")
    store.upsert_build_run_repo_target(target)
    token = f"tok-{run_id}"
    store.mint_callback_grant(run_id, token, (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat())
    queue.enqueue(QueuedRun(run_id, target, access_token="ghp", callback_token=token, timeout_seconds=600))
    return token


def test_process_pending_starts_only_up_to_cap(store):
    queue = RepoRunQueue()
    fake = _FakeExecutor()
    for run_id in ("r1", "r2", "r3"):
        _enqueue_run(store, queue, run_id)

    started = queue.process_pending(store, fake, cap=2, callback_base_url="https://app")
    assert started == 2
    assert fake.started == ["r1", "r2"]
    assert queue.depth() == 1  # r3 still waiting
    assert store.count_in_flight_repo_runs() == 2


def test_freed_slot_lets_the_next_queued_run_start(store):
    queue = RepoRunQueue()
    fake = _FakeExecutor()
    tokens = {rid: _enqueue_run(store, queue, rid) for rid in ("r1", "r2", "r3")}

    queue.process_pending(store, fake, cap=2, callback_base_url="https://app")
    assert fake.started == ["r1", "r2"]

    # r1 finishes (grant consumed) → a slot frees.
    store.consume_callback_grant("r1", tokens["r1"])
    queue.process_pending(store, fake, cap=2, callback_base_url="https://app")
    assert fake.started == ["r1", "r2", "r3"]
    assert queue.depth() == 0


def test_start_failure_records_aborted_and_frees_the_slot(store):
    queue = RepoRunQueue()
    fake = _FakeExecutor(raise_exc=RuntimeError("ImagePullFailure"))
    _enqueue_run(store, queue, "r1")

    queue.process_pending(store, fake, cap=5, callback_base_url="https://app")
    assert store.get_build_run_test_result("r1").outcome == "aborted"
    assert store.count_in_flight_repo_runs() == 0  # grant consumed → not counted against the cap


def test_enqueue_respects_max_depth(store):
    queue = RepoRunQueue(max_depth=1)
    t = RepoRunTarget("r1", "github.com", "o", "r", owner_key="A")
    assert queue.enqueue(QueuedRun("r1", t, "ghp", "tok1", 600)) is True
    assert queue.enqueue(QueuedRun("r2", t, "ghp", "tok2", 600)) is False  # full


def test_process_pending_is_noop_without_executor(store):
    queue = RepoRunQueue()
    _enqueue_run(store, queue, "r1")
    assert queue.process_pending(store, None, cap=5, callback_base_url="https://app") == 0
    assert queue.depth() == 1
