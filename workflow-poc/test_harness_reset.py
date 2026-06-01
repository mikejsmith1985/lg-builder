# Unit tests for the deterministic harness reset.

import tempfile
from pathlib import Path

import harness_reset
from admin_console_store import AdminConsoleStore
from schemas import BuildState, ProductionState, WorkflowStatus


# ── remove_checkpoint_files ─────────────────────────────────────────────────────


def test_remove_checkpoint_files_removes_json_and_leaves_others():
    with tempfile.TemporaryDirectory() as temporary_directory:
        directory = Path(temporary_directory)
        (directory / "waiting_po_input_1.json").write_text("{}", encoding="utf-8")
        (directory / "waiting_po_input_2.json").write_text("{}", encoding="utf-8")
        (directory / "notes.txt").write_text("keep me", encoding="utf-8")

        removed_count = harness_reset.remove_checkpoint_files(temporary_directory)

        assert removed_count == 2
        assert (directory / "notes.txt").exists()
        assert not list(directory.glob("*.json"))


def test_remove_checkpoint_files_handles_missing_directory():
    assert harness_reset.remove_checkpoint_files("C:/this/does/not/exist/xyz") == 0


# ── clear_local_run_state (real store round-trip — also covers the new delete methods) ──


def test_clear_local_run_state_removes_build_and_production_runs():
    with tempfile.TemporaryDirectory() as temporary_directory:
        store = AdminConsoleStore(database_path=str(Path(temporary_directory) / "reset.sqlite3"))
        store.upsert_build_run(
            BuildState(
                build_run_id="build_run_x1",
                intake_ticket_id="INC1",
                jira_issue_id="SBRO-1",
                jira_issue_url=None,
                workflow_status=WorkflowStatus.WAITING_DEV,
                assigned_developer=None,
                created_timestamp="2026-06-01T00:00:00+00:00",
                updated_timestamp="2026-06-01T00:00:00+00:00",
            )
        )
        store.upsert_production_run(
            ProductionState(
                production_run_id="production_run_x1",
                build_run_id="build_run_x1",
                jira_issue_id="SBRO-1",
                workflow_status=WorkflowStatus.VERIFYING_PRODUCTION,
                created_timestamp="2026-06-01T00:00:00+00:00",
                updated_timestamp="2026-06-01T00:00:00+00:00",
            )
        )
        assert len(store.list_build_runs()) == 1
        assert len(store.list_production_runs()) == 1

        summary = harness_reset.clear_local_run_state(store, str(Path(temporary_directory) / "ckpts"))

        assert summary["build_runs_deleted"] == 1
        assert summary["production_runs_deleted"] == 1
        assert store.list_build_runs() == []
        assert store.list_production_runs() == []


# ── resolve_servicenow_credentials (stored config preferred over env) ────────────


class _FakeServiceNowConfig:
    def __init__(self, instance_url="", username="", password=""):
        self.instance_url = instance_url
        self.username = username
        self.password = password


def test_resolve_servicenow_credentials_prefers_stored_config():
    config = _FakeServiceNowConfig("https://stored.snow", "stored-user", "stored-pass")
    environment = {"SERVICE_NOW_INSTANCE_URL": "https://env.snow", "SERVICE_NOW_USERNAME": "env-user", "SERVICE_NOW_PASSWORD": "env-pass"}
    assert harness_reset.resolve_servicenow_credentials(config, environment) == (
        "https://stored.snow",
        "stored-user",
        "stored-pass",
    )


def test_resolve_servicenow_credentials_falls_back_to_env_when_config_incomplete():
    # An incomplete stored config (missing password) must fall back to env entirely.
    config = _FakeServiceNowConfig("https://stored.snow", "stored-user", "")
    environment = {
        "SNOW_DEV_ADMIN_URL": "https://env.snow",
        "SNOW_DEV_ADMIN_USERNAME": "env-user",
        "SNOW_DEV_ADMIN_PASSWORD": "env-pass",
    }
    assert harness_reset.resolve_servicenow_credentials(config, environment) == (
        "https://env.snow",
        "env-user",
        "env-pass",
    )


def test_resolve_servicenow_credentials_handles_no_config_and_no_env():
    assert harness_reset.resolve_servicenow_credentials(None, {}) == ("", "", "")


# ── close_tagged_servicenow_incidents (injected HTTP — no network) ───────────────


def test_close_tagged_incidents_patches_each_matching_incident():
    queried_urls: list[str] = []
    patched: list[tuple[str, dict]] = []

    def fake_get(url, _headers):
        queried_urls.append(url)
        return [{"sys_id": "aaa", "number": "INC001"}, {"sys_id": "bbb", "number": "INC002"}]

    def fake_patch(url, _headers, body):
        patched.append((url, body))

    summary = harness_reset.close_tagged_servicenow_incidents(
        "https://example.service-now.com",
        "admin",
        "secret",
        http_get=fake_get,
        http_patch=fake_patch,
    )

    # The query must be scoped to active + the harness correlation tag (never foreign tickets).
    assert "correlation_idSTARTSWITH" in queried_urls[0]
    assert harness_reset.SIM_HITL_E2E_CORRELATION_ID in queried_urls[0]
    assert "active%3Dtrue" in queried_urls[0]  # url-encoded "active=true"
    # Both matching incidents are PATCHed to a non-active state.
    assert summary["closed"] == ["INC001", "INC002"]
    assert len(patched) == 2
    assert patched[0][1]["active"] == "false"
    assert patched[0][0].endswith("/aaa")


def test_close_tagged_incidents_records_failures_without_raising():
    def fake_get(_url, _headers):
        return [{"sys_id": "aaa", "number": "INC001"}]

    def failing_patch(_url, _headers, _body):
        raise ConnectionError("snow down")

    summary = harness_reset.close_tagged_servicenow_incidents(
        "https://example.service-now.com",
        "admin",
        "secret",
        http_get=fake_get,
        http_patch=failing_patch,
    )
    assert summary["closed"] == []
    assert summary["failed"] == ["INC001"]
