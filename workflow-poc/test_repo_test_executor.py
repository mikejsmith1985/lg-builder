"""Unit tests for the ACA Jobs test executor — `az` calls mocked, no Azure, no network."""

from __future__ import annotations

import json

import pytest

from repo_run import RepoRunTarget, RunOutcome
from repo_test_executor import (
    AcaJobRepoTestExecutor,
    AtCapacityError,
    CommandResult,
    StartedExecution,
)


def _target(build_run_id: str = "run1") -> RepoRunTarget:
    return RepoRunTarget(
        build_run_id=build_run_id,
        host="github.com",
        owner="octocat",
        repo="hello-world",
        owner_key="ownerA",
        branch="main",
        test_command="pytest -q",
    )


def _start(executor, target=None):
    return executor.start(
        target or _target(),
        access_token="ghp_secret",
        callback_url="https://app/api/build-runs/run1/test-results",
        callback_token="cbtok",
        timeout_seconds=600,
    )


def test_start_builds_az_command_with_inputs_and_secrets():
    captured = {}

    def runner(args):
        captured["args"] = args
        return CommandResult(0, json.dumps({"name": "job-exec-001"}))

    executor = AcaJobRepoTestExecutor("dbai-test-runner", "dbai-poc-rg", command_runner=runner)
    started = _start(executor)
    args = captured["args"]
    assert args[:4] == ["az", "containerapp", "job", "start"]
    assert "--name" in args and "dbai-test-runner" in args
    flat = " ".join(args)
    assert "REPO_URL=https://github.com/octocat/hello-world.git" in flat
    assert "REPO_BRANCH=main" in flat
    assert "CALLBACK_URL=https://app/api/build-runs/run1/test-results" in flat
    assert "ACCESS_TOKEN=ghp_secret" in flat  # secret passed to the ephemeral container only
    assert "CALLBACK_TOKEN=cbtok" in flat
    assert started.execution_name == "job-exec-001"
    assert executor.active_count == 1


def test_start_failure_raises_rather_than_silently_succeeding():
    executor = AcaJobRepoTestExecutor(
        "j", "rg", command_runner=lambda args: CommandResult(1, "", "ImagePullFailure")
    )
    with pytest.raises(RuntimeError, match="Failed to start"):
        _start(executor)
    assert executor.active_count == 0


def test_concurrency_cap_raises_at_capacity():
    counter = {"n": 0}

    def runner(args):
        counter["n"] += 1
        return CommandResult(0, json.dumps({"name": f"exec-{counter['n']}"}))

    executor = AcaJobRepoTestExecutor("j", "rg", command_runner=runner, max_concurrency=2)
    _start(executor, _target("r1"))
    _start(executor, _target("r2"))
    with pytest.raises(AtCapacityError):
        _start(executor, _target("r3"))


def test_poll_running_returns_none():
    executor = AcaJobRepoTestExecutor(
        "j", "rg", command_runner=lambda args: CommandResult(0, json.dumps({"properties": {"status": "Running"}}))
    )
    assert executor.poll_outcome(StartedExecution("run1", "exec1")) is None


def test_poll_failed_returns_aborted_and_frees_capacity():
    executor = AcaJobRepoTestExecutor(
        "j", "rg", command_runner=lambda args: CommandResult(0, json.dumps({"properties": {"status": "Failed"}}))
    )
    executor._active.add("exec1")  # simulate it was started
    assert executor.poll_outcome(StartedExecution("run1", "exec1")) == RunOutcome.ABORTED.value
    assert executor.active_count == 0


def test_poll_succeeded_defers_to_callback():
    # A succeeded job's real outcome comes from the callback, so poll returns None (not 'passed').
    executor = AcaJobRepoTestExecutor(
        "j", "rg", command_runner=lambda args: CommandResult(0, json.dumps({"properties": {"status": "Succeeded"}}))
    )
    assert executor.poll_outcome(StartedExecution("run1", "exec1")) is None


def test_poll_cli_error_treated_as_aborted():
    executor = AcaJobRepoTestExecutor("j", "rg", command_runner=lambda args: CommandResult(1, "", "boom"))
    executor._active.add("exec1")
    assert executor.poll_outcome(StartedExecution("run1", "exec1")) == RunOutcome.ABORTED.value


# ── Sim executor (local/demo, no Azure) ──────────────────────────────────────────


def test_simulated_outcome_is_deterministic_by_repo_name():
    from repo_test_executor import simulated_outcome

    assert simulated_outcome("hello-world")[0] == "passed"
    assert simulated_outcome("my-failing-service")[0] == "failed"
    assert simulated_outcome("notest-repo")[0] == "no_tests"


# ── Managed-identity executor (real path, SDK behind an injectable seam) ──────────


class _FakeJobControlClient:
    def __init__(self, status="Running", raise_on_status=False):
        self.started_env = None
        self._status = status
        self._raise_on_status = raise_on_status

    def start_job_execution(self, env):
        self.started_env = env
        return "exec-abc"

    def get_execution_status(self, execution_name):
        if self._raise_on_status:
            raise RuntimeError("transport blip")
        return self._status


def test_mi_executor_starts_with_per_run_env_including_token():
    from repo_test_executor import ManagedIdentityJobExecutor, StartedExecution

    client = _FakeJobControlClient()
    executor = ManagedIdentityJobExecutor(client)
    started = executor.start(
        _target(), access_token="ghp_secret", callback_url="https://app/cb", callback_token="cb1", timeout_seconds=600
    )
    assert isinstance(started, StartedExecution) and started.execution_name == "exec-abc"
    env = client.started_env
    assert env["REPO_URL"] == "https://github.com/octocat/hello-world.git"
    assert env["ACCESS_TOKEN"] == "ghp_secret"  # token reaches the job, only via this call
    assert env["CALLBACK_URL"] == "https://app/cb" and env["CALLBACK_TOKEN"] == "cb1"


def test_build_execution_template_includes_image_and_env():
    from repo_test_executor import build_execution_template

    tmpl = build_execution_template("dbai-test-runner", "acr.io/runner:latest", {"REPO_URL": "x", "ACCESS_TOKEN": "t"})
    container = tmpl["containers"][0]
    assert container["name"] == "dbai-test-runner"
    assert container["image"] == "acr.io/runner:latest"  # Azure requires image on the override container
    assert {"name": "ACCESS_TOKEN", "value": "t"} in container["env"]


def test_build_execution_template_omits_image_when_unknown():
    from repo_test_executor import build_execution_template

    container = build_execution_template("c", None, {"A": "1"})["containers"][0]
    assert "image" not in container and container["env"] == [{"name": "A", "value": "1"}]


def test_mi_executor_poll_maps_status():
    from repo_test_executor import ManagedIdentityJobExecutor, StartedExecution

    ex = StartedExecution("run1", "exec-abc")
    assert ManagedIdentityJobExecutor(_FakeJobControlClient("Running")).poll_outcome(ex) is None
    assert ManagedIdentityJobExecutor(_FakeJobControlClient("Succeeded")).poll_outcome(ex) is None  # callback owns success
    assert ManagedIdentityJobExecutor(_FakeJobControlClient("Failed")).poll_outcome(ex) == RunOutcome.ABORTED.value
    # A transport error doesn't resolve the run (retry next poll), so it never falsely aborts.
    assert ManagedIdentityJobExecutor(_FakeJobControlClient(raise_on_status=True)).poll_outcome(ex) is None


def test_sim_record_result_writes_outcome_and_frees_slot(tmp_path):
    import os
    from datetime import datetime, timedelta, timezone

    from admin_console_store import AdminConsoleStore
    from repo_test_executor import SimRepoTestExecutor

    database_path = os.path.join(tmp_path, "t.sqlite3")
    store = AdminConsoleStore(database_path=database_path)
    target = _target("run-sim")
    store.upsert_build_run_repo_target(target)
    store.mint_callback_grant("run-sim", "tok", (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat())
    store.mark_callback_started("run-sim")
    assert store.count_in_flight_repo_runs() == 1

    SimRepoTestExecutor(database_path, delay_seconds=0).record_result("run-sim", target.repo_ref, target.repo, "tok")
    assert store.get_build_run_test_result("run-sim").outcome == "passed"
    assert store.count_in_flight_repo_runs() == 0  # grant consumed → slot freed
