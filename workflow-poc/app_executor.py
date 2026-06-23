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
        self._store().set_build_result(app_id, succeeded=True)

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
