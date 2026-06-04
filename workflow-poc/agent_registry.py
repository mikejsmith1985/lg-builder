"""
The agent registry — the data model for LG-Builder's single-purpose agents, plus the built-in
catalog that seeds the existing code agents as records.

An *agent record* is the unit the Supervisor (a later phase) routes between. There are two kinds:

- **watchers** — long-running, always-on event sources (the ServiceNow poller, the GitHub-PR
  watcher, the Discord listener). They *inject* work.
- **workers** — summoned on demand to do one job (intake normalize, DoR validate, gap questions,
  Jira create).

The ``description`` field is the plain-English "use me when…" text the Supervisor reads to decide
routing — it is the most important field for that decision, so it is required. Records persist in
the store's ``agent_records`` table and round-trip through ``to_dict`` / ``from_dict``.

This phase only *describes* the existing agents as data; the Supervisor that consumes the registry
and the UI that edits it arrive in later phases.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

# The default DoR and gap-question prompts live in admin_console_models and are what the runtime
# actually uses. Anchoring the seeded records to the same constants keeps the registry's view of an
# agent from drifting away from how the agent behaves.
from admin_console_models import _DEFAULT_DOR_LLM_PROMPT, _DEFAULT_GAP_QUESTION_PROMPT

# ── Agent kinds ────────────────────────────────────────────────────────────────

AGENT_KIND_WATCHER = "watcher"
AGENT_KIND_WORKER = "worker"
SUPPORTED_AGENT_KINDS = frozenset({AGENT_KIND_WATCHER, AGENT_KIND_WORKER})

# An empty model string means "inherit the operator's configured runtime model" (the live
# MODEL_NAME). Deterministic agents that never call an LLM also leave this empty. When a specific
# model IS named, it must be a real model from the provider's live list — enforced on the edit path
# in a later phase, the same way the runtime config already rejects made-up models.
MODEL_INHERIT_RUNTIME = ""


# ── Records ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class AgentIoContract:
    """What an agent consumes (``inputs``) and produces (``outputs``), as field-name lists.

    Kept deliberately lightweight (names, not full schemas) — enough for a human to see an agent's
    shape on a card and for the Supervisor to reason about wiring, without pinning a rigid schema
    this early.
    """

    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a plain dict for JSON persistence."""
        return {"inputs": list(self.inputs), "outputs": list(self.outputs)}

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "AgentIoContract":
        """Rehydrate from a persisted dict, tolerating missing keys."""
        return cls(
            inputs=[str(value) for value in (payload.get("inputs") or [])],
            outputs=[str(value) for value in (payload.get("outputs") or [])],
        )


@dataclass(frozen=True)
class AgentRecord:
    """One agent in the registry — the unit the Supervisor routes between.

    Fields mirror the agreed model: identity (``agent_id`` / ``name``), the ``kind`` that decides
    watcher-vs-worker behavior, the ``description`` the Supervisor routes on, the ``system_prompt``
    and ``model`` for LLM-backed agents, the ``connectors`` it may touch, the ``io_contract``, and a
    free-form ``rails`` map for per-agent configuration and guardrails.
    """

    agent_id: str
    name: str
    kind: str
    description: str
    system_prompt: str = ""
    model: str = MODEL_INHERIT_RUNTIME
    connectors: list[str] = field(default_factory=list)
    io_contract: AgentIoContract = field(default_factory=AgentIoContract)
    rails: dict[str, Any] = field(default_factory=dict)
    is_builtin: bool = True
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def __post_init__(self) -> None:
        # Fail loudly on construction rather than letting a malformed record reach the Supervisor,
        # where a bad kind or a missing routing description would silently break routing.
        if self.kind not in SUPPORTED_AGENT_KINDS:
            raise ValueError(
                f"AgentRecord.kind must be one of {sorted(SUPPORTED_AGENT_KINDS)}, got {self.kind!r}."
            )
        if not self.agent_id.strip():
            raise ValueError("AgentRecord.agent_id must be a non-empty identifier.")
        if not self.description.strip():
            raise ValueError(
                "AgentRecord.description (the 'use me when…' text the supervisor routes on) is required."
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the whole record (including the nested io_contract) to a JSON-ready dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "AgentRecord":
        """Rehydrate an AgentRecord from its persisted dict form."""
        return cls(
            agent_id=str(payload["agent_id"]),
            name=str(payload.get("name", "")),
            kind=str(payload["kind"]),
            description=str(payload.get("description", "")),
            system_prompt=str(payload.get("system_prompt", "")),
            model=str(payload.get("model", MODEL_INHERIT_RUNTIME)),
            connectors=[str(connector) for connector in (payload.get("connectors") or [])],
            io_contract=AgentIoContract.from_dict(payload.get("io_contract") or {}),
            rails=dict(payload.get("rails") or {}),
            is_builtin=bool(payload.get("is_builtin", True)),
            created_at=str(payload.get("created_at") or datetime.now(timezone.utc).isoformat()),
        )


# ── Built-in catalog ──────────────────────────────────────────────────────────
#
# These records describe the agents that already exist in code today (see agent_services.py for the
# workers and continuous_live_runner / github_integration / discord_reply_bridge for the watchers).
# Seeding them gives the Supervisor a registry to route over without changing any behavior.

# Stable registry keys.
AGENT_ID_INTAKE = "worker_intake"
AGENT_ID_VALIDATOR = "worker_validator"
AGENT_ID_GAP = "worker_gap"
AGENT_ID_JIRA = "worker_jira"
AGENT_ID_SERVICENOW_POLLER = "watcher_servicenow_poller"
AGENT_ID_GITHUB_PR = "watcher_github_pr"
AGENT_ID_DISCORD_LISTENER = "watcher_discord_listener"


def _build_intake_worker() -> AgentRecord:
    """The intake normalizer — deterministic, no LLM."""
    return AgentRecord(
        agent_id=AGENT_ID_INTAKE,
        name="Intake Normalizer",
        kind=AGENT_KIND_WORKER,
        description=(
            "Use me when a new ServiceNow ticket arrives and its raw payload must be normalized "
            "into the standard internal schema (title, description, requester, category)."
        ),
        connectors=["servicenow"],
        io_contract=AgentIoContract(
            inputs=["ticket_id", "raw_ticket_payload", "selected_fields"],
            outputs=["normalized_data"],
        ),
        rails={"uses_llm": False},
    )


def _build_validator_worker() -> AgentRecord:
    """The Definition-of-Ready validator — LLM-backed with a rule-based fallback."""
    return AgentRecord(
        agent_id=AGENT_ID_VALIDATOR,
        name="Definition-of-Ready Validator",
        kind=AGENT_KIND_WORKER,
        description=(
            "Use me after intake to judge a ticket against the Definition of Ready (business value, "
            "user persona, acceptance criteria, system constraints) and decide if it is ready."
        ),
        system_prompt=_DEFAULT_DOR_LLM_PROMPT,
        io_contract=AgentIoContract(
            inputs=["raw_title", "raw_description", "normalized_data"],
            outputs=["validation_result"],
        ),
        rails={"uses_llm": True, "fallback": "rule_based"},
    )


def _build_gap_worker() -> AgentRecord:
    """The gap-analysis question generator — LLM-backed with a rule-based fallback."""
    return AgentRecord(
        agent_id=AGENT_ID_GAP,
        name="Gap-Analysis Questioner",
        kind=AGENT_KIND_WORKER,
        description=(
            "Use me when validation fails (Definition of Ready not met) to generate one to four "
            "ticket-specific clarification questions for the Product Owner; refine them on follow-up "
            "rounds instead of repeating."
        ),
        system_prompt=_DEFAULT_GAP_QUESTION_PROMPT,
        io_contract=AgentIoContract(
            inputs=["ticket_title", "ticket_description", "missing_criteria", "prior_questions", "prior_answers"],
            outputs=["gap_analysis"],
        ),
        rails={"uses_llm": True, "fallback": "rule_based", "max_questions": 4},
    )


def _build_jira_worker() -> AgentRecord:
    """The Jira story author — deterministic composition, then a real Jira create."""
    return AgentRecord(
        agent_id=AGENT_ID_JIRA,
        name="Jira Story Author",
        kind=AGENT_KIND_WORKER,
        description=(
            "Use me after validation passes (and any Product Owner clarification) to compose a "
            "developer-ready Jira story and create the issue in Jira."
        ),
        connectors=["jira"],
        io_contract=AgentIoContract(
            inputs=["normalized_data", "validation_result", "po_responses"],
            outputs=["jira_content", "jira_issue_id", "jira_issue_url"],
        ),
        rails={"uses_llm": False},
    )


def _build_servicenow_poller_watcher() -> AgentRecord:
    """The always-on ServiceNow poller — injects new tickets as work items."""
    return AgentRecord(
        agent_id=AGENT_ID_SERVICENOW_POLLER,
        name="ServiceNow Poller",
        kind=AGENT_KIND_WATCHER,
        description=(
            "Always-on: poll ServiceNow for recently active tickets and inject each one as a new "
            "work item, so no inbound webhook is required."
        ),
        connectors=["servicenow"],
        io_contract=AgentIoContract(
            inputs=["poll_query", "limit"],
            outputs=["ticket_state"],
        ),
        rails={"uses_llm": False, "poll_interval_seconds": 15},
    )


def _build_github_pr_watcher() -> AgentRecord:
    """The always-on GitHub PR watcher — injects a PR url to advance a build."""
    return AgentRecord(
        agent_id=AGENT_ID_GITHUB_PR,
        name="GitHub PR Watcher",
        kind=AGENT_KIND_WATCHER,
        description=(
            "Always-on during a build: watch GitHub for an open pull request whose branch name "
            "contains the Jira id, and inject its url so the build advances without a manual reply."
        ),
        connectors=["github"],
        io_contract=AgentIoContract(
            inputs=["jira_id"],
            outputs=["pr_url"],
        ),
        rails={"uses_llm": False},
    )


def _build_discord_listener_watcher() -> AgentRecord:
    """The always-on Discord listener — feeds human HITL replies back into the workflow."""
    return AgentRecord(
        agent_id=AGENT_ID_DISCORD_LISTENER,
        name="Discord HITL Listener",
        kind=AGENT_KIND_WATCHER,
        description=(
            "Always-on: poll the human-in-the-loop channel for replies to checkpoint questions, "
            "classify the intent (approve / reject / clarify), and feed the decision back into the "
            "paused workflow."
        ),
        connectors=["discord"],
        io_contract=AgentIoContract(
            inputs=["checkpoint_id"],
            outputs=["human_reply_match"],
        ),
        rails={"uses_llm": True, "llm_use": "intent_classification"},
    )


def build_builtin_agents() -> list[AgentRecord]:
    """Return the full set of built-in agent records — the four workers and three watchers that
    already exist in code. Order is stable (workers first, then watchers) for predictable seeding."""
    return [
        _build_intake_worker(),
        _build_validator_worker(),
        _build_gap_worker(),
        _build_jira_worker(),
        _build_servicenow_poller_watcher(),
        _build_github_pr_watcher(),
        _build_discord_listener_watcher(),
    ]
