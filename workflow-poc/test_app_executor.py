"""Unit tests for the real apps executor (AcaAppExecutor) using a fake job-control client."""

import os

from app_executor import AcaAppExecutor
from app_registry_store import AppRegistryStore, AppStatus


class _FakeJobClient:
    def __init__(self):
        self.started_env = None

    def start_job_execution(self, env):
        self.started_env = env
        return "exec-1"

    def get_execution_status(self, name):
        return "Running"


def _store(tmp_path):
    return AppRegistryStore(database_path=os.path.join(tmp_path, "a.sqlite3"))


def test_build_starts_job_with_mode_and_token(tmp_path):
    store = _store(tmp_path)
    app = store.register(name="svc", repo_url="https://github.com/o/svc.git", repo_ref="o/svc",
                         build_command="pip install -r requirements.txt")
    client = _FakeJobClient()
    AcaAppExecutor(client, "https://app", database_path=store.database_path).build(app, "ghp_tok")

    env = client.started_env
    assert env["RUNNER_MODE"] == "build_app" and env["APP_NAME"] == "svc"
    assert env["ACCESS_TOKEN"] == "ghp_tok"
    assert env["CALLBACK_URL"] == "https://app/api/apps/%s/result" % app.app_id
    assert env["CALLBACK_TOKEN"]  # a grant was armed
    assert store.get(app.app_id).status == AppStatus.BUILDING.value


def test_run_starts_run_mode(tmp_path):
    store = _store(tmp_path)
    app = store.register(name="svc2", repo_url="u", repo_ref="o/svc2", run_command="python app.py")
    client = _FakeJobClient()
    AcaAppExecutor(client, "https://app/", database_path=store.database_path).run(app)

    assert client.started_env["RUNNER_MODE"] == "run_app"
    assert client.started_env["RUN_COMMAND"] == "python app.py"
    assert store.get(app.app_id).status == AppStatus.RUNNING.value


def test_build_start_failure_marks_build_failed(tmp_path):
    store = _store(tmp_path)
    app = store.register(name="svc3", repo_url="u", repo_ref="o/svc3")

    class _Boom:
        def start_job_execution(self, env):
            raise RuntimeError("no capacity")
        def get_execution_status(self, name):
            return "Failed"

    AcaAppExecutor(_Boom(), "https://app", database_path=store.database_path).build(app, None)
    assert store.get(app.app_id).status == AppStatus.BUILD_FAILED.value
