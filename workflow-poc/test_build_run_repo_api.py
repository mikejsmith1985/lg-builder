"""Contract tests for the point-to-any-repo trigger + result callback (no Azure, entitlement mocked)."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import admin_console_api
from admin_console_store import AdminConsoleStore
from repo_entitlement import EntitlementResult


@pytest.fixture
def client_and_store(monkeypatch):
    """Isolated TestClient + store, with the entitlement precheck stubbed to allow by default."""
    monkeypatch.setattr(
        admin_console_api, "check_entitlement", lambda owner, repo, token: EntitlementResult(True)
    )
    with tempfile.TemporaryDirectory() as temp_directory:
        database_path = os.path.join(temp_directory, "t.sqlite3")
        store = AdminConsoleStore(database_path=database_path)
        os.environ["ADMIN_CONSOLE_DB_PATH"] = database_path
        from admin_console_api import _get_console_store, app

        original = dict(app.dependency_overrides)
        app.dependency_overrides[_get_console_store] = lambda: store
        with TestClient(app) as api_client:
            yield api_client, store
        app.dependency_overrides.clear()
        app.dependency_overrides.update(original)
        del os.environ["ADMIN_CONSOLE_DB_PATH"]


def _trigger_repo_run(api_client, repository="octocat/hello-world", token="ghp_secret"):
    return api_client.post(
        "/api/build-runs",
        json={"repo_target": {"repository": repository, "access_token": token}},
    )


# ── T015: trigger with a repo_target ─────────────────────────────────────────────


def test_trigger_with_repo_target_returns_ref_and_owner_key_no_token(client_and_store):
    api_client, _ = client_and_store
    response = _trigger_repo_run(api_client)
    assert response.status_code == 201
    body = response.json()
    assert body["repo_ref"] == "octocat/hello-world"
    assert body["owner_key"] and len(body["owner_key"]) == 64
    # The token must never be echoed anywhere in the response.
    assert "ghp_secret" not in response.text


def test_trigger_malformed_repository_is_400_before_any_run(client_and_store):
    api_client, store = client_and_store
    response = api_client.post(
        "/api/build-runs", json={"repo_target": {"repository": "not a repo!!", "access_token": "ghp"}}
    )
    assert response.status_code == 400
    assert store.list_build_runs() == []  # no run created


def test_trigger_unauthorized_token_is_403_and_creates_no_run(client_and_store, monkeypatch):
    api_client, store = client_and_store
    monkeypatch.setattr(
        admin_console_api,
        "check_entitlement",
        lambda owner, repo, token: EntitlementResult(False, "Repository not found or the supplied token cannot access it."),
    )
    response = _trigger_repo_run(api_client)
    assert response.status_code == 403
    assert store.list_build_runs() == []  # refused before any run/fetch (SC-004)


def test_existing_sdlc_path_still_requires_ticket_ids(client_and_store):
    api_client, _ = client_and_store
    # No repo_target and no ticket ids → rejected (existing contract preserved, SC-007).
    response = api_client.post("/api/build-runs", json={})
    assert response.status_code == 422
    # With ticket ids it still works as before.
    ok = api_client.post("/api/build-runs", json={"intake_ticket_id": "INC1", "jira_issue_id": "PROJ-1"})
    assert ok.status_code == 201
    assert ok.json()["repo_ref"] is None  # no repo target on the SDLC path


# ── T016: result callback ────────────────────────────────────────────────────────


def _mint_known_grant(store, run_id, token="cbtok"):
    store.mint_callback_grant(
        run_id, token, (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()
    )


def test_callback_records_result_and_surfaces_on_get(client_and_store):
    api_client, store = client_and_store
    run_id = _trigger_repo_run(api_client).json()["build_run_id"]
    _mint_known_grant(store, run_id)
    response = api_client.post(
        f"/api/build-runs/{run_id}/test-results",
        headers={"X-Callback-Token": "cbtok"},
        json={"outcome": "passed", "summary": "3 passed"},
    )
    assert response.status_code == 200
    fetched = api_client.get(f"/api/build-runs/{run_id}").json()
    assert fetched["test_outcome"] == "passed"
    assert fetched["test_summary"] == "3 passed"


def test_callback_rejects_bad_token_then_double_post(client_and_store):
    api_client, store = client_and_store
    run_id = _trigger_repo_run(api_client).json()["build_run_id"]
    _mint_known_grant(store, run_id)
    bad = api_client.post(
        f"/api/build-runs/{run_id}/test-results",
        headers={"X-Callback-Token": "WRONG"},
        json={"outcome": "passed"},
    )
    assert bad.status_code == 401
    first = api_client.post(
        f"/api/build-runs/{run_id}/test-results",
        headers={"X-Callback-Token": "cbtok"},
        json={"outcome": "failed"},
    )
    assert first.status_code == 200
    second = api_client.post(
        f"/api/build-runs/{run_id}/test-results",
        headers={"X-Callback-Token": "cbtok"},
        json={"outcome": "passed"},
    )
    assert second.status_code == 409  # already reported


def test_test_status_is_queued_without_an_executor(client_and_store):
    api_client, _ = client_and_store  # base fixture has no executor → run is created but not started
    run_id = _trigger_repo_run(api_client).json()["build_run_id"]
    assert api_client.get(f"/api/build-runs/{run_id}").json()["test_status"] == "queued"


def test_test_status_progresses_running_then_outcome(client_and_store, _executor_env):
    api_client, _ = client_and_store
    fake = _FakeExecutor()
    admin_console_api.set_repo_test_executor(fake)
    run_id = _trigger_repo_run(api_client).json()["build_run_id"]
    # The inline drain started the job → running.
    assert api_client.get(f"/api/build-runs/{run_id}").json()["test_status"] == "running"
    token = fake.calls[0]["callback_token"]
    api_client.post(
        f"/api/build-runs/{run_id}/test-results",
        headers={"X-Callback-Token": token},
        json={"outcome": "passed"},
    )
    assert api_client.get(f"/api/build-runs/{run_id}").json()["test_status"] == "passed"


def test_list_filters_by_owner_key_for_my_runs(client_and_store):
    api_client, _ = client_and_store
    run_a = _trigger_repo_run(api_client, token="ghp_member_A").json()
    _trigger_repo_run(api_client, token="ghp_member_B")
    owner_a = run_a["owner_key"]
    mine = api_client.get(f"/api/build-runs?owner_key={owner_a}").json()
    assert [r["build_run_id"] for r in mine] == [run_a["build_run_id"]]
    assert all(r["owner_key"] == owner_a for r in mine)


def test_callback_unknown_run_is_404(client_and_store):
    api_client, _ = client_and_store
    response = api_client.post(
        "/api/build-runs/does_not_exist/test-results",
        headers={"X-Callback-Token": "x"},
        json={"outcome": "passed"},
    )
    assert response.status_code == 404


# ── T020: executor wiring at trigger time (token in memory → job started) ─────────


class _FakeExecutor:
    def __init__(self, raise_exc=None):
        self.calls = []
        self._raise = raise_exc

    def start(self, target, access_token, callback_url, callback_token, timeout_seconds):
        if self._raise is not None:
            raise self._raise
        self.calls.append(
            {
                "run_id": target.build_run_id,
                "repo_ref": target.repo_ref,
                "access_token": access_token,
                "callback_url": callback_url,
                "callback_token": callback_token,
            }
        )
        from repo_test_executor import StartedExecution

        return StartedExecution(target.build_run_id, "exec-1")

    def poll_outcome(self, execution):
        return None


@pytest.fixture
def _executor_env(monkeypatch):
    monkeypatch.setenv("APP_PUBLIC_URL", "https://app.example")
    admin_console_api._repo_run_queue._items.clear()  # isolate the module-level queue per test
    yield
    admin_console_api.set_repo_test_executor(None)
    admin_console_api._repo_run_queue._items.clear()


def test_trigger_starts_executor_with_token_and_grant(client_and_store, _executor_env):
    api_client, store = client_and_store
    fake = _FakeExecutor()
    admin_console_api.set_repo_test_executor(fake)
    run_id = _trigger_repo_run(api_client).json()["build_run_id"]
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["repo_ref"] == "octocat/hello-world"
    assert call["access_token"] == "ghp_secret"
    assert run_id in call["callback_url"] and call["callback_url"].startswith("https://app.example")
    # The grant minted for the run is exactly the token handed to the job.
    assert store.consume_callback_grant(run_id, call["callback_token"]) is True


def test_over_capacity_run_is_queued_not_rejected(client_and_store, _executor_env, monkeypatch):
    """FR-016: at capacity the next run is QUEUED (not rejected), and starts when a slot frees."""
    monkeypatch.setenv("REPO_TEST_MAX_CONCURRENCY", "1")
    api_client, store = client_and_store
    fake = _FakeExecutor()
    admin_console_api.set_repo_test_executor(fake)

    first = _trigger_repo_run(api_client).json()["build_run_id"]
    second = _trigger_repo_run(api_client).json()["build_run_id"]
    # Only the first started; the second is created but queued (no job started yet).
    assert [c["run_id"] for c in fake.calls] == [first]
    assert api_client.get(f"/api/build-runs/{second}").json()["test_outcome"] is None

    # Complete the first → a slot frees → the drainer (via the callback) starts the second.
    first_token = fake.calls[0]["callback_token"]
    done = api_client.post(
        f"/api/build-runs/{first}/test-results",
        headers={"X-Callback-Token": first_token},
        json={"outcome": "passed"},
    )
    assert done.status_code == 200
    assert [c["run_id"] for c in fake.calls] == [first, second]  # second now started


def test_queue_full_returns_503(client_and_store, _executor_env, monkeypatch):
    """Only a genuinely FULL queue (overload) is rejected — cap=1, depth=1 → 3rd run 503."""
    monkeypatch.setenv("REPO_TEST_MAX_CONCURRENCY", "1")
    monkeypatch.setenv("REPO_TEST_QUEUE_DEPTH", "1")
    admin_console_api._repo_run_queue._max_depth = 1  # the instance was built at import time
    api_client, _ = client_and_store
    admin_console_api.set_repo_test_executor(_FakeExecutor())

    _trigger_repo_run(api_client)  # run1 starts (in-flight=1)
    _trigger_repo_run(api_client)  # run2 queued (depth=1)
    third = _trigger_repo_run(api_client)  # queue full → 503
    assert third.status_code == 503
    admin_console_api._repo_run_queue._max_depth = 50  # restore default


def test_trigger_executor_start_failure_marks_run_aborted(client_and_store, _executor_env):
    api_client, _ = client_and_store
    admin_console_api.set_repo_test_executor(_FakeExecutor(raise_exc=RuntimeError("ImagePullFailure")))
    run_id = _trigger_repo_run(api_client).json()["build_run_id"]
    fetched = api_client.get(f"/api/build-runs/{run_id}").json()
    assert fetched["test_outcome"] == "aborted"
