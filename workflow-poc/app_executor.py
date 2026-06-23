"""Build + run execution for registered apps.

The executor is the seam between the apps registry and *where the work happens*. Two operations:
``build`` (clone the repo + run the build command into ``/apps/<name>`` on the shared volume) and
``run`` (execute the run command against that built artifact). Both are asynchronous: they start the
work and report the outcome back into the registry store when it finishes.

Two implementations:
  * ``SimAppExecutor`` — synthesizes outcomes (no real execution); lets the full UI flow work on a
    developer machine, mirroring ``SimRepoTestExecutor``. NOT for production.
  * the real ACA-Job executor (clone/build/run in an isolated, scale-to-zero container with the
    ``/apps`` volume mounted) is wired separately and shells nothing into this process.
"""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod

from app_registry_store import AppRegistryStore, AppStatus, RegisteredApp
from repo_test_executor import JobControlClient

logger = logging.getLogger(__name__)


class AppExecutor(ABC):
    """Starts build/run work for an app; the outcome lands in the store asynchronously."""

    @abstractmethod
    def build(self, app: RegisteredApp, access_token: str | None) -> None:
        """Begin building the app into its volume folder. Token is used only to clone (never stored)."""

    @abstractmethod
    def run(self, app: RegisteredApp) -> None:
        """Begin running the app's run command against its built artifact."""


class SimAppExecutor(AppExecutor):
    """Developer/demo executor: synthesizes build + run outcomes after a short delay (no real code
    runs). Keeps the registry → build → run → result flow demonstrable without Azure."""

    def __init__(self, database_path: str | None = None, delay_seconds: float = 1.5) -> None:
        self._database_path = database_path
        self._delay_seconds = delay_seconds

    def _store(self) -> AppRegistryStore:
        return AppRegistryStore(database_path=self._database_path)

    def build(self, app: RegisteredApp, access_token: str | None) -> None:
        """Mark building, then (after a delay) mark ready — a successful synthesized build."""
        store = self._store()
        store.set_status(app.app_id, AppStatus.BUILDING.value)
        threading.Timer(self._delay_seconds, self._finish_build, args=(app.app_id,)).start()

    def _finish_build(self, app_id: str) -> None:
        self._store().set_build_result(
            app_id, succeeded=True, summary="Build complete (simulated).", logs="[sim] build ok\n"
        )

    def run(self, app: RegisteredApp) -> None:
        """Mark running, then (after a delay) record a synthesized successful run."""
        store = self._store()
        store.set_status(app.app_id, AppStatus.RUNNING.value)
        threading.Timer(self._delay_seconds, self._finish_run, args=(app.app_id, app.name)).start()

    def _finish_run(self, app_id: str, name: str) -> None:
        self._store().set_run_result(
            app_id,
            outcome="succeeded",
            summary="exit 0 (simulated)",
            logs=f"[sim] ran app '{name}' — simulated success. Real execution runs in an isolated container.\n",
        )


class AcaAppExecutor(AppExecutor):
    """Real executor: builds/runs apps as ACA Job executions (RUNNER_MODE=build_app / run_app) with
    the persistent /apps volume mounted, via an injected JobControlClient (the managed-identity SDK
    client in prod). Outcomes arrive asynchronously at the app result callback; a failure to even
    start the job is recorded immediately so an app never hangs in building/running."""

    def __init__(
        self,
        client: JobControlClient,
        callback_base_url: str,
        database_path: str | None = None,
        run_timeout_seconds: int = 900,
    ) -> None:
        self._client = client
        self._callback_base_url = callback_base_url.rstrip("/")
        self._database_path = database_path
        self._run_timeout_seconds = run_timeout_seconds

    def _store(self) -> AppRegistryStore:
        return AppRegistryStore(database_path=self._database_path)

    def _callback_url(self, app_id: str) -> str:
        return f"{self._callback_base_url}/api/apps/{app_id}/result"

    def build(self, app: RegisteredApp, access_token: str | None) -> None:
        """Start a build_app job: clone + build into /apps/<name>. Token is passed only to the job."""
        store = self._store()
        store.set_status(app.app_id, AppStatus.BUILDING.value)
        env = {
            "RUNNER_MODE": "build_app",
            "APP_NAME": app.name,
            "REPO_URL": app.repo_url,
            "REPO_BRANCH": app.branch or "",
            "BUILD_COMMAND": app.build_command or "",
            "ACCESS_TOKEN": access_token or "",
            "CALLBACK_URL": self._callback_url(app.app_id),
            "CALLBACK_TOKEN": store.arm_callback(app.app_id),
            "RUN_TIMEOUT_SECONDS": str(self._run_timeout_seconds),
        }
        try:
            self._client.start_job_execution(env)
        except Exception as start_error:  # never leave it stuck "building"
            logger.warning("Failed to start build for app %s: %s", app.name, start_error)
            store.set_build_result(
                app.app_id, succeeded=False, summary="Could not start the build job.", logs=str(start_error)
            )

    def run(self, app: RegisteredApp) -> None:
        """Start a run_app job: execute the run command against the built /apps/<name> artifact."""
        store = self._store()
        store.set_status(app.app_id, AppStatus.RUNNING.value)
        env = {
            "RUNNER_MODE": "run_app",
            "APP_NAME": app.name,
            "RUN_COMMAND": app.run_command or "",
            "CALLBACK_URL": self._callback_url(app.app_id),
            "CALLBACK_TOKEN": store.arm_callback(app.app_id),
            "RUN_TIMEOUT_SECONDS": str(self._run_timeout_seconds),
        }
        try:
            self._client.start_job_execution(env)
        except Exception as start_error:  # never leave it stuck "running"
            logger.warning("Failed to start run for app %s: %s", app.name, start_error)
            store.set_run_result(
                app.app_id, outcome="failed", summary="Could not start the run.", logs=str(start_error)
            )
