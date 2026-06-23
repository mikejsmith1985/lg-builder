"""Contract tests for the reusable-apps registry API (executor faked — synchronous, no Azure)."""

from __future__ import annotations

import os
import tempfile

import pytest
from fastapi.testclient import TestClient

from app_registry_store import AppRegistryStore, AppStatus


class _FakeAppExecutor:
    """Synchronous executor: build/run complete immediately so the API contract is deterministic."""

    def __init__(self, database_path: str) -> None:
        self._database_path = database_path

    def build(self, app, access_token):  # noqa: ANN001 - test double
        AppRegistryStore(database_path=self._database_path).set_build_result(app.app_id, succeeded=True)

    def run(self, app):  # noqa: ANN001 - test double
        AppRegistryStore(database_path=self._database_path).set_run_result(
            app.app_id, outcome="succeeded", summary="exit 0", logs="ok\n"
        )


@pytest.fixture
def client():
    with tempfile.TemporaryDirectory() as temp_directory:
        database_path = os.path.join(temp_directory, "t.sqlite3")
        os.environ["ADMIN_CONSOLE_DB_PATH"] = database_path
        from admin_console_api import app, set_app_executor

        set_app_executor(_FakeAppExecutor(database_path))
        with TestClient(app) as api_client:
            yield api_client
        set_app_executor(None)
        del os.environ["ADMIN_CONSOLE_DB_PATH"]


def _register(client, name="hello", repository="octocat/hello-world", run_command="python app.py"):
    return client.post(
        "/api/apps",
        json={"name": name, "repository": repository, "run_command": run_command},
    )


def test_register_builds_and_returns_ready(client):
    response = _register(client)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["repo_ref"] == "octocat/hello-world"
    assert body["run_command"] == "python app.py"
    assert body["status"] == AppStatus.READY.value  # fake build completed synchronously


def test_duplicate_name_conflicts(client):
    _register(client, name="dup")
    assert _register(client, name="dup").status_code == 409


def test_invalid_repository_rejected(client):
    response = _register(client, name="bad", repository="https://gitlab.com/a/b")
    assert response.status_code == 400


def test_list_and_run_and_delete(client):
    app_id = _register(client, name="svc").json()["app_id"]
    assert any(a["app_id"] == app_id for a in client.get("/api/apps").json())

    run = client.post(f"/api/apps/{app_id}/run")
    assert run.status_code == 200 and run.json()["last_run_outcome"] == "succeeded"

    assert client.delete(f"/api/apps/{app_id}").status_code == 204
    assert client.get(f"/api/apps/{app_id}").status_code == 404


def test_run_unknown_app_404(client):
    assert client.post("/api/apps/nope/run").status_code == 404


def test_result_callback_records_outcome_with_valid_token(client):
    app_id = _register(client, name="cb").json()["app_id"]
    store = AppRegistryStore(database_path=os.environ["ADMIN_CONSOLE_DB_PATH"])
    token = store.arm_callback(app_id)
    resp = client.post(
        f"/api/apps/{app_id}/result",
        json={"phase": "run", "outcome": "succeeded", "summary": "exit 0", "detail": "hi\n"},
        headers={"X-Callback-Token": token},
    )
    assert resp.status_code == 204
    app = store.get(app_id)
    assert app.last_run_outcome == "succeeded" and app.last_run_logs == "hi\n"
    # token is single-use → a replay is rejected
    replay = client.post(
        f"/api/apps/{app_id}/result",
        json={"phase": "run", "outcome": "failed", "summary": "x", "detail": ""},
        headers={"X-Callback-Token": token},
    )
    assert replay.status_code == 401


def test_build_failure_callback_stores_logs(client):
    app_id = _register(client, name="bf").json()["app_id"]
    store = AppRegistryStore(database_path=os.environ["ADMIN_CONSOLE_DB_PATH"])
    token = store.arm_callback(app_id)
    resp = client.post(
        f"/api/apps/{app_id}/result",
        json={"phase": "build", "outcome": "failed", "summary": "Build failed (exit 1).",
              "detail": "ERROR: missing dependency foo\n"},
        headers={"X-Callback-Token": token},
    )
    assert resp.status_code == 204
    app = store.get(app_id)
    assert app.status == AppStatus.BUILD_FAILED.value
    assert app.last_build_summary == "Build failed (exit 1)."
    assert app.last_build_logs == "ERROR: missing dependency foo\n"
    # the API surfaces the build logs too
    api_app = client.get(f"/api/apps/{app_id}").json()
    assert api_app["last_build_logs"] == "ERROR: missing dependency foo\n"


def test_result_callback_bad_token_rejected(client):
    app_id = _register(client, name="cb2").json()["app_id"]
    resp = client.post(
        f"/api/apps/{app_id}/result",
        json={"phase": "build", "outcome": "succeeded"},
        headers={"X-Callback-Token": "wrong"},
    )
    assert resp.status_code == 401

