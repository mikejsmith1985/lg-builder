"""Integration tests for per-run repo targets + callback grants on the real SQLite store."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone

import pytest

from admin_console_store import AdminConsoleStore
from repo_run import RepoRunTarget


@pytest.fixture
def store():
    with tempfile.TemporaryDirectory() as temp_directory:
        yield AdminConsoleStore(database_path=os.path.join(temp_directory, "t.sqlite3"))


def _target(build_run_id: str, owner_key: str = "ownerA") -> RepoRunTarget:
    return RepoRunTarget(
        build_run_id=build_run_id,
        host="github.com",
        owner="octocat",
        repo="hello-world",
        owner_key=owner_key,
        created_at=datetime.now(timezone.utc).isoformat(),
    )


def test_target_round_trips_and_stores_no_token(store):
    store.upsert_build_run_repo_target(_target("run1"))
    loaded = store.get_build_run_repo_target("run1")
    assert loaded is not None
    assert loaded.repo_ref == "octocat/hello-world"
    assert loaded.clone_url == "https://github.com/octocat/hello-world.git"
    # The persisted blob must never contain a token field.
    assert "token" not in loaded.to_dict()


def test_list_by_owner_key_isolates_members(store):
    store.upsert_build_run_repo_target(_target("run1", owner_key="A"))
    store.upsert_build_run_repo_target(_target("run2", owner_key="A"))
    store.upsert_build_run_repo_target(_target("run3", owner_key="B"))
    mine = store.list_build_run_targets_by_owner_key("A")
    assert {t.build_run_id for t in mine} == {"run1", "run2"}


def test_callback_grant_is_single_use(store):
    future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    store.mint_callback_grant("run1", "tok-123", future)
    assert store.consume_callback_grant("run1", "tok-123") is True
    # second use is refused (FR-012 — a hostile repo can't reuse the grant)
    assert store.consume_callback_grant("run1", "tok-123") is False


def test_sweep_aborts_only_expired_unfinished_runs(store):
    future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    # run1: expired grant, has target, no result → should be aborted
    store.upsert_build_run_repo_target(_target("run1"))
    store.mint_callback_grant("run1", "t1", past)
    # run2: not yet expired → left alone
    store.upsert_build_run_repo_target(_target("run2"))
    store.mint_callback_grant("run2", "t2", future)
    # run3: expired but already has a result → left alone
    from repo_run import TestRunResult

    store.upsert_build_run_repo_target(_target("run3"))
    store.mint_callback_grant("run3", "t3", past)
    store.upsert_build_run_test_result("run3", TestRunResult(outcome="passed"))

    swept = store.sweep_expired_repo_test_runs()
    assert swept == ["run1"]
    assert store.get_build_run_test_result("run1").outcome == "aborted"
    assert store.get_build_run_test_result("run2") is None
    assert store.get_build_run_test_result("run3").outcome == "passed"
    # idempotent: a second sweep finds nothing (run1's grant is now used)
    assert store.sweep_expired_repo_test_runs() == []


def test_callback_grant_rejects_wrong_token_unknown_run_and_expiry(store):
    future = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    store.mint_callback_grant("run1", "tok-123", future)
    assert store.consume_callback_grant("run1", "WRONG") is False
    assert store.consume_callback_grant("unknown_run", "tok-123") is False
    store.mint_callback_grant("run2", "tok-xyz", past)
    assert store.consume_callback_grant("run2", "tok-xyz") is False  # expired
