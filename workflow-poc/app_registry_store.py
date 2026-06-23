"""Registry of reusable "apps": a repo built once, then run on demand with no 24x7 cost.

An app is registered with a repository + build command + run command. It is built **once** (clone +
build into ``/apps/<name>`` on a shared persistent volume) and can then be run repeatedly on demand
in an isolated, scale-to-zero container. Apps are updatable (rebuild) and removable (drop the folder
+ this row). This store owns only the registry metadata; the build/run execution lives in the
executor and the durable artifact lives on the mounted volume.
"""

from __future__ import annotations

import os
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from enum import Enum

from admin_console_store import resolve_default_database_path


class AppStatus(str, Enum):
    """Lifecycle of a registered app."""

    REGISTERED = "registered"  # row exists, not yet built
    BUILDING = "building"
    READY = "ready"  # built artifact present on the volume; runnable
    BUILD_FAILED = "build_failed"
    RUNNING = "running"


def _utc_now() -> str:
    """Current UTC timestamp as ISO-8601 (single source of truth for stamps)."""
    return datetime.now(timezone.utc).isoformat()


@dataclass
class RegisteredApp:
    """One reusable app in the registry. ``name`` is the unique folder key on the volume."""

    app_id: str
    name: str
    repo_url: str
    repo_ref: str  # owner/repo for display/attribution
    branch: str = ""  # empty → default branch
    build_command: str = ""  # empty → auto-detect (pip install / npm ci) in the runner
    run_command: str = ""
    status: str = AppStatus.REGISTERED.value
    last_built_at: str | None = None
    last_build_summary: str | None = None
    last_build_logs: str | None = None
    last_run_at: str | None = None
    last_run_outcome: str | None = None  # "succeeded" / "failed"
    last_run_summary: str | None = None
    last_run_logs: str | None = None
    created_at: str = ""
    updated_at: str = ""


class AppRegistryStore:
    """Persist the app registry in SQLite (shares the admin-console database file)."""

    def __init__(self, database_path: str | None = None) -> None:
        self.database_path = database_path or resolve_default_database_path()
        database_directory = os.path.dirname(self.database_path)
        if database_directory:
            os.makedirs(database_directory, exist_ok=True)
        self._initialize_database()

    def _initialize_database(self) -> None:
        """Create the registry table if it does not already exist."""
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS registered_apps (
                    app_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    repo_url TEXT NOT NULL,
                    repo_ref TEXT NOT NULL,
                    branch TEXT NOT NULL DEFAULT '',
                    build_command TEXT NOT NULL DEFAULT '',
                    run_command TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    last_built_at TEXT,
                    last_run_at TEXT,
                    last_run_outcome TEXT,
                    last_run_summary TEXT,
                    last_run_logs TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            # Migration: a transient grant for the build/run result callback (kept off the dataclass
            # so it never leaves the API in a response).
            for column in (
                "callback_token TEXT",
                "last_build_summary TEXT",  # human summary of the last build (esp. failures)
                "last_build_logs TEXT",  # captured build output for debugging a build_failed
            ):
                try:
                    connection.execute(f"ALTER TABLE registered_apps ADD COLUMN {column}")
                except sqlite3.OperationalError:
                    pass  # column already exists
            connection.commit()

    @staticmethod
    def _row_to_app(row: sqlite3.Row) -> RegisteredApp:
        """Map a database row to a RegisteredApp (ignoring non-dataclass columns like callback_token)."""
        app_field_names = {field.name for field in fields(RegisteredApp)}
        return RegisteredApp(**{key: row[key] for key in row.keys() if key in app_field_names})

    def register(
        self,
        name: str,
        repo_url: str,
        repo_ref: str,
        branch: str = "",
        build_command: str = "",
        run_command: str = "",
    ) -> RegisteredApp:
        """Create a new app row (status=registered). Raises ValueError if the name is taken."""
        if self.get_by_name(name) is not None:
            raise ValueError(f"An app named '{name}' already exists.")
        now = _utc_now()
        app = RegisteredApp(
            app_id=str(uuid.uuid4()),
            name=name,
            repo_url=repo_url,
            repo_ref=repo_ref,
            branch=branch,
            build_command=build_command,
            run_command=run_command,
            status=AppStatus.REGISTERED.value,
            created_at=now,
            updated_at=now,
        )
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.execute(
                """
                INSERT INTO registered_apps (
                    app_id, name, repo_url, repo_ref, branch, build_command, run_command,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    app.app_id, app.name, app.repo_url, app.repo_ref, app.branch,
                    app.build_command, app.run_command, app.status, app.created_at, app.updated_at,
                ),
            )
            connection.commit()
        return app

    def _get_where(self, column: str, value: str) -> RegisteredApp | None:
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                f"SELECT * FROM registered_apps WHERE {column} = ?", (value,)
            ).fetchone()
        return self._row_to_app(row) if row else None

    def get(self, app_id: str) -> RegisteredApp | None:
        """Fetch one app by id."""
        return self._get_where("app_id", app_id)

    def get_by_name(self, name: str) -> RegisteredApp | None:
        """Fetch one app by its unique name."""
        return self._get_where("name", name)

    def list_apps(self) -> list[RegisteredApp]:
        """All registered apps, newest first."""
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                "SELECT * FROM registered_apps ORDER BY created_at DESC"
            ).fetchall()
        return [self._row_to_app(row) for row in rows]

    def _update(self, app_id: str, assignments: dict[str, object]) -> None:
        """Apply a partial update (always stamps updated_at)."""
        assignments = {**assignments, "updated_at": _utc_now()}
        columns = ", ".join(f"{key} = ?" for key in assignments)
        with closing(sqlite3.connect(self.database_path)) as connection:
            connection.execute(
                f"UPDATE registered_apps SET {columns} WHERE app_id = ?",
                (*assignments.values(), app_id),
            )
            connection.commit()

    def set_status(self, app_id: str, status: str) -> None:
        """Set just the lifecycle status (e.g. building / running)."""
        self._update(app_id, {"status": status})

    def set_build_result(self, app_id: str, succeeded: bool, summary: str = "", logs: str = "") -> None:
        """Record a build outcome: ready or build_failed, plus the build summary + logs (debugging)."""
        self._update(
            app_id,
            {
                "status": (AppStatus.READY.value if succeeded else AppStatus.BUILD_FAILED.value),
                "last_built_at": _utc_now(),
                "last_build_summary": summary,
                "last_build_logs": logs,
            },
        )

    def set_run_result(self, app_id: str, outcome: str, summary: str, logs: str) -> None:
        """Record a run outcome and return the app to READY (runnable again)."""
        self._update(
            app_id,
            {
                "status": AppStatus.READY.value,
                "last_run_at": _utc_now(),
                "last_run_outcome": outcome,
                "last_run_summary": summary,
                "last_run_logs": logs,
            },
        )

    def arm_callback(self, app_id: str) -> str:
        """Mint + store a fresh callback grant for a build/run, returning the token to hand the job."""
        token = uuid.uuid4().hex
        self._update(app_id, {"callback_token": token})
        return token

    def consume_callback(self, app_id: str, token: str) -> bool:
        """Validate the callback token and clear it (single use). Returns True if it matched."""
        with closing(sqlite3.connect(self.database_path)) as connection:
            row = connection.execute(
                "SELECT callback_token FROM registered_apps WHERE app_id = ?", (app_id,)
            ).fetchone()
            if row is None or not row[0] or row[0] != token:
                return False
            connection.execute(
                "UPDATE registered_apps SET callback_token = NULL WHERE app_id = ?", (app_id,)
            )
            connection.commit()
            return True

    def delete(self, app_id: str) -> bool:
        """Remove the registry row. Returns True if a row was deleted."""
        with closing(sqlite3.connect(self.database_path)) as connection:
            cursor = connection.execute("DELETE FROM registered_apps WHERE app_id = ?", (app_id,))
            connection.commit()
            return cursor.rowcount > 0
