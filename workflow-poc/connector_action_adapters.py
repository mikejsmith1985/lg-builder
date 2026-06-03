"""
The connector-action seam: one uniform contract for "do an action against a connector".

The Workflow Builder used to offer a fixed set of connector-baked step types (jira_create,
servicenow_writeback) that each appeared at most once. This module is the boundary that lets an
author instead compose a *generic* action — Create / Writeback / Close — bound to a connector
(Jira / GitHub / ServiceNow), as many times as they like, in any order.

Every (connector, action) pair resolves to one adapter method that takes the shared ticket state
plus that step's configuration and returns an :class:`ActionResult`. Cross-action data flow happens
through the shared state's ``created_refs`` map (a Create records the thing it made; a later
Writeback / Close for the same connector reads it) — no expression language, no node wiring.

Phase 1 wires the Jira + ServiceNow pairs the default workflow already exercises. New connectors
(GitHub in Phase 2) implement :class:`ConnectorActionAdapter` and are registered alongside the
existing ones; nothing else in the execution layer changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


# ── Action kinds — the opinionated palette of things a step can do ─────────────
# These are intentionally few and generic: the builder stays guided (pick action, pick
# connector, configure) rather than becoming a free-form node graph.
ACTION_KIND_CREATE = "create"
ACTION_KIND_WRITEBACK = "writeback"
ACTION_KIND_CLOSE = "close"

SUPPORTED_ACTION_KINDS: frozenset[str] = frozenset(
    {ACTION_KIND_CREATE, ACTION_KIND_WRITEBACK, ACTION_KIND_CLOSE}
)

# ── Connector kinds — which external system an action binds to ─────────────────
ACTION_CONNECTOR_JIRA = "jira"
ACTION_CONNECTOR_GITHUB = "github"
ACTION_CONNECTOR_SERVICENOW = "servicenow"

SUPPORTED_ACTION_CONNECTORS: frozenset[str] = frozenset(
    {ACTION_CONNECTOR_JIRA, ACTION_CONNECTOR_GITHUB, ACTION_CONNECTOR_SERVICENOW}
)


class ActionExecutionError(RuntimeError):
    """Raised when a connector action runs but the external system rejects or fails it."""


class UnsupportedConnectorActionError(ActionExecutionError):
    """Raised when a (connector, action) pair has no adapter wired for it yet.

    This is a configuration/seam error, not an external failure: it means a blueprint asked for a
    pair the running build does not implement (e.g. a GitHub action before the GitHub connector
    ships). The palette only offers supported pairs, so a well-formed UI cannot produce this.
    """


@dataclass(frozen=True)
class ActionResult:
    """The outcome of one connector action, in a connector-agnostic shape.

    ``ref_key`` / ``ref_url`` identify the artifact a Create produced (e.g. a Jira issue key and
    its URL) so a later Writeback / Close for the same connector can find it via the shared
    ``created_refs`` map. Writeback / Close steps typically leave them ``None``.
    """

    is_success: bool
    # Human-readable summary recorded on the ticket audit trail.
    summary: str = ""
    # Identity of the artifact created/acted on (e.g. "PROJ-1234" or GitHub issue number).
    ref_key: str | None = None
    ref_url: str | None = None
    # Non-fatal error text captured without rolling back earlier successful actions.
    error_message: str | None = None
    # Connector-specific extras (raw response, mapped fields) for observability.
    detail: dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class ConnectorActionAdapter(Protocol):
    """One external connector's implementation of the generic Create / Writeback / Close actions.

    An adapter binds to exactly one connector (Jira, GitHub, ServiceNow). Each method receives the
    shared ticket state (read-only inputs such as the normalized ticket and any earlier
    ``created_refs``) and the step's configuration, performs the external call, and returns an
    :class:`ActionResult`. An adapter that does not offer a given action raises
    :class:`UnsupportedConnectorActionError` — and the palette simply will not present it.
    """

    connector: str

    async def create(self, ticket_state: Any, config: dict[str, Any]) -> ActionResult:
        """Create a new artifact in the connector (Jira/GitHub issue) from the ticket state."""
        ...

    async def writeback(self, ticket_state: Any, config: dict[str, Any]) -> ActionResult:
        """Update an existing artifact (comment / fields / labels) in the connector."""
        ...

    async def close(self, ticket_state: Any, config: dict[str, Any]) -> ActionResult:
        """Move an existing artifact to a closed/done state in the connector."""
        ...
