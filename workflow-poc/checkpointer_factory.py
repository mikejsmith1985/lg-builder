"""Swappable LangGraph checkpointer factory — the durable workflow-state seam.

This module owns the single decision of *which* durable store backs LangGraph's
workflow-state persistence, behind one factory so the "which database" choice is a
configuration switch rather than a code change. SQLite is the default for
development and single-instance deployments; PostgreSQL is the production backend
for concurrency and durability at scale. Both are MIT-licensed, self-hosted, and
free — no LangGraph Platform or LangSmith dependency.

It also pins the *serialization* contract: every saver is wired with a serializer
that explicitly allow-lists the product's Pydantic workflow-state models, so the
checkpointer can rehydrate them as real models. Without this, langgraph-checkpoint
4.x warns on (and a future version will outright block) deserializing unregistered
types — which would silently break resume.

Phase 1 scope: the factory exists and is proven in isolation. Wiring it into the
intake/build/production graphs (compile(checkpointer=...) + thread_id) is Phase 2.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator, Optional

import aiosqlite
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

# ── Backend selectors ─────────────────────────────────────────────────────────

# Identifiers for the supported persistence backends. The active backend is chosen
# by the LANGGRAPH_CHECKPOINTER_BACKEND environment variable so production can swap
# SQLite for PostgreSQL without a code change (the deferred "which database" decision).
CHECKPOINTER_BACKEND_SQLITE = "sqlite"
CHECKPOINTER_BACKEND_POSTGRES = "postgres"

# Environment variables that select and locate the backend at runtime.
ENV_CHECKPOINTER_BACKEND = "LANGGRAPH_CHECKPOINTER_BACKEND"
ENV_SQLITE_DATABASE_PATH = "LANGGRAPH_CHECKPOINT_DB_PATH"
ENV_POSTGRES_CONNECTION_STRING = "LANGGRAPH_CHECKPOINT_POSTGRES_URL"

# Default on-disk location for the SQLite checkpoint store. Kept alongside the other
# workflow-state artifacts; the directory is created on demand by the factory.
DEFAULT_SQLITE_DATABASE_PATH = os.path.join(
    ".workflow_state", "langgraph_checkpoints.sqlite3"
)

# ── Serialization allowlist ───────────────────────────────────────────────────

# Single source of truth: every Pydantic model and enum that can ride inside
# persisted workflow graph state across the intake, build, and production graphs.
# These are registered with the serializer's allowlist so checkpoint 4.x rehydrates
# them as real models (unregistered types warn today and will be BLOCKED in a future
# version). The list is deliberately exact — it is a security boundary, not a
# convenience, so it admits only types we knowingly persist as workflow state.
WORKFLOW_STATE_PYDANTIC_TYPES: tuple[tuple[str, str], ...] = (
    # Shared status enum (all three graphs).
    ("schemas", "WorkflowStatus"),
    # Intake graph: TicketState and everything nested within it.
    ("schemas", "TicketState"),
    ("schemas", "NormalizedTicketData"),
    ("schemas", "ValidationResult"),
    ("schemas", "DefinitionOfReadyCriteria"),
    ("schemas", "GapAnalysisResult"),
    ("schemas", "GapQuestion"),
    ("schemas", "JiraContent"),
    # Build graph: BuildState and its nested implementation plan.
    ("schemas", "BuildState"),
    ("schemas", "ImplementationPlan"),
    # Production graph: ProductionState (its collections hold plain dicts).
    ("schemas", "ProductionState"),
)


def build_workflow_serde() -> JsonPlusSerializer:
    """Build the serializer every checkpointer uses to persist workflow state.

    Returns LangGraph's ``JsonPlusSerializer`` configured to allow-list the
    product's workflow-state models, so they round-trip as real Pydantic models
    and no unregistered-type warning is emitted. Shared across all backends so the
    persistence contract is identical whether we run on SQLite or PostgreSQL.
    """
    return JsonPlusSerializer(allowed_msgpack_modules=list(WORKFLOW_STATE_PYDANTIC_TYPES))


@asynccontextmanager
async def build_checkpointer(
    backend: Optional[str] = None,
    database_path: Optional[str] = None,
    postgres_connection_string: Optional[str] = None,
) -> AsyncIterator[BaseCheckpointSaver]:
    """Yield a durable, async LangGraph checkpointer for the configured backend.

    This is an async context manager because the underlying savers own a live
    database connection and create their tables on entry: a long-lived runner
    enters it once at startup (e.g. via ``AsyncExitStack``) and holds the saver for
    the whole process lifetime, and exit guarantees the connection is closed.

    Args:
        backend: ``"sqlite"`` or ``"postgres"``. Defaults to the
            ``LANGGRAPH_CHECKPOINTER_BACKEND`` environment variable, then SQLite.
        database_path: SQLite file path. Defaults to the
            ``LANGGRAPH_CHECKPOINT_DB_PATH`` environment variable, then
            ``DEFAULT_SQLITE_DATABASE_PATH``.
        postgres_connection_string: PostgreSQL DSN. Defaults to the
            ``LANGGRAPH_CHECKPOINT_POSTGRES_URL`` environment variable.

    Yields:
        A ``BaseCheckpointSaver`` wired with the workflow-state serde.

    Raises:
        ValueError: the backend selector is not recognised.
        RuntimeError: PostgreSQL is selected but its optional driver is not
            installed, or no connection string was provided.
    """
    resolved_backend = backend or os.getenv(
        ENV_CHECKPOINTER_BACKEND, CHECKPOINTER_BACKEND_SQLITE
    )

    if resolved_backend == CHECKPOINTER_BACKEND_SQLITE:
        async with _build_sqlite_checkpointer(database_path) as saver:
            yield saver
    elif resolved_backend == CHECKPOINTER_BACKEND_POSTGRES:
        async with _build_postgres_checkpointer(postgres_connection_string) as saver:
            yield saver
    else:
        raise ValueError(
            f"Unknown checkpointer backend '{resolved_backend}'. "
            f"Expected '{CHECKPOINTER_BACKEND_SQLITE}' or "
            f"'{CHECKPOINTER_BACKEND_POSTGRES}'."
        )


@asynccontextmanager
async def _build_sqlite_checkpointer(
    database_path: Optional[str],
) -> AsyncIterator[BaseCheckpointSaver]:
    """Open an async SQLite-backed checkpointer over a persistent connection.

    Built from a raw ``aiosqlite`` connection (not ``from_conn_string``) so the
    workflow-state serde can be injected — the library's connection-string helper
    constructs a saver with the default serializer, which would drop our allowlist.
    """
    resolved_path = (
        database_path
        or os.getenv(ENV_SQLITE_DATABASE_PATH)
        or DEFAULT_SQLITE_DATABASE_PATH
    )
    parent_directory = os.path.dirname(resolved_path)
    if parent_directory:
        os.makedirs(parent_directory, exist_ok=True)

    connection = await aiosqlite.connect(resolved_path)
    try:
        saver = AsyncSqliteSaver(connection, serde=build_workflow_serde())
        # Create the checkpoint tables if this is a fresh database.
        await saver.setup()
        yield saver
    finally:
        await connection.close()


@asynccontextmanager
async def _build_postgres_checkpointer(
    postgres_connection_string: Optional[str],
) -> AsyncIterator[BaseCheckpointSaver]:
    """Open an async PostgreSQL-backed checkpointer for production scale/durability.

    The PostgreSQL driver is an optional dependency so Phase 1 does not pull it in;
    selecting this backend is the deliberate one-line production swap (install
    ``langgraph-checkpoint-postgres`` and set the connection string).
    """
    resolved_connection_string = postgres_connection_string or os.getenv(
        ENV_POSTGRES_CONNECTION_STRING
    )
    if not resolved_connection_string:
        raise RuntimeError(
            "PostgreSQL checkpointer selected but no connection string was provided. "
            f"Set {ENV_POSTGRES_CONNECTION_STRING} or pass postgres_connection_string."
        )

    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    except ImportError as import_error:
        raise RuntimeError(
            "PostgreSQL checkpointer selected but its driver is not installed. "
            "Install 'langgraph-checkpoint-postgres' to enable the postgres backend."
        ) from import_error

    async with AsyncPostgresSaver.from_conn_string(
        resolved_connection_string
    ) as saver:
        saver.serde = build_workflow_serde()
        await saver.setup()
        yield saver
