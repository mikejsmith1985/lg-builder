"""
Tests for the agent registry (Phase 2 of the agents -> supervisor -> playbooks direction).

The registry is the catalog of single-purpose agents the Supervisor will route between. These
tests pin the AgentRecord model (round-trip + validation), the built-in catalog that seeds the
existing code agents (intake/validator/gap/jira workers + the ServiceNow/GitHub/Discord watchers),
and the store's persisted agent_records table.
"""

from __future__ import annotations

import tempfile

import pytest

from admin_console_models import _DEFAULT_DOR_LLM_PROMPT, _DEFAULT_GAP_QUESTION_PROMPT
from admin_console_store import AdminConsoleStore
from agent_registry import (
    AGENT_KIND_WATCHER,
    AGENT_KIND_WORKER,
    SUPPORTED_AGENT_KINDS,
    AgentIoContract,
    AgentRecord,
    build_builtin_agents,
)


def _temp_store() -> AdminConsoleStore:
    """A store on a throwaway database; built-in agents are seeded on init."""
    temporary_directory = tempfile.mkdtemp()
    return AdminConsoleStore(database_path=f"{temporary_directory}/agents.sqlite3")


# ── AgentRecord model ──────────────────────────────────────────────────────────


def test_agent_record_round_trips_through_to_dict_and_from_dict():
    """GIVEN a fully-populated record WHEN serialized and rehydrated THEN it is unchanged."""
    record = AgentRecord(
        agent_id="worker_jira",
        name="Jira Story Author",
        kind=AGENT_KIND_WORKER,
        description="Use me after validation passes to compose and create a Jira story.",
        system_prompt="Compose a developer-ready story.",
        model="claude-sonnet-4-6",
        connectors=["jira"],
        io_contract=AgentIoContract(
            inputs=["normalized_data", "validation_result"],
            outputs=["jira_issue_id", "jira_issue_url"],
        ),
        rails={"uses_llm": False},
        is_builtin=True,
        created_at="2026-06-04T00:00:00+00:00",
    )

    rehydrated = AgentRecord.from_dict(record.to_dict())

    assert rehydrated == record
    # The nested io_contract survives as structured data, not a bare dict.
    assert isinstance(rehydrated.io_contract, AgentIoContract)
    assert rehydrated.io_contract.inputs == ["normalized_data", "validation_result"]


def test_agent_record_rejects_unknown_kind():
    """GIVEN a kind that is neither watcher nor worker THEN construction raises ValueError."""
    with pytest.raises(ValueError):
        AgentRecord(agent_id="x", name="X", kind="supervisor", description="use me when…")


def test_agent_record_requires_routing_description():
    """GIVEN a blank description (the text the supervisor routes on) THEN construction raises."""
    with pytest.raises(ValueError):
        AgentRecord(agent_id="x", name="X", kind=AGENT_KIND_WORKER, description="   ")


def test_agent_record_requires_non_empty_id():
    """GIVEN a blank agent_id THEN construction raises."""
    with pytest.raises(ValueError):
        AgentRecord(agent_id="  ", name="X", kind=AGENT_KIND_WORKER, description="use me when…")


def test_io_contract_round_trips():
    """GIVEN an io contract WHEN round-tripped through dict form THEN inputs/outputs survive."""
    contract = AgentIoContract(inputs=["a", "b"], outputs=["c"])
    assert AgentIoContract.from_dict(contract.to_dict()) == contract


# ── Built-in catalog ─────────────────────────────────────────────────────────


def test_catalog_seeds_the_four_workers_and_three_watchers():
    """GIVEN the built-in catalog THEN exactly the seven existing code agents are present."""
    agents = build_builtin_agents()
    by_id = {agent.agent_id: agent for agent in agents}

    workers = {a.agent_id for a in agents if a.kind == AGENT_KIND_WORKER}
    watchers = {a.agent_id for a in agents if a.kind == AGENT_KIND_WATCHER}

    assert len(agents) == 7
    assert workers == {"worker_intake", "worker_validator", "worker_gap", "worker_jira"}
    assert watchers == {"watcher_servicenow_poller", "watcher_github_pr", "watcher_discord_listener"}
    # Every built-in agent is flagged built-in and carries the routing description.
    for agent in agents:
        assert agent.is_builtin is True
        assert agent.kind in SUPPORTED_AGENT_KINDS
        assert agent.description.strip()
        assert agent.name.strip()
    # Spot-check a connector binding.
    assert by_id["worker_jira"].connectors == ["jira"]
    assert by_id["watcher_servicenow_poller"].connectors == ["servicenow"]


def test_builtin_ids_are_unique():
    """GIVEN the catalog THEN no two built-in agents share an id (the registry key)."""
    agent_ids = [agent.agent_id for agent in build_builtin_agents()]
    assert len(agent_ids) == len(set(agent_ids))


def test_validator_and_gap_workers_carry_the_default_prompts():
    """GIVEN the LLM workers THEN their system prompts mirror the app's default DoR/gap prompts.

    Keeping the seeds anchored to the same constants the runtime uses prevents the registry's
    view of an agent from drifting away from how the agent actually behaves.
    """
    by_id = {agent.agent_id: agent for agent in build_builtin_agents()}
    assert by_id["worker_validator"].system_prompt == _DEFAULT_DOR_LLM_PROMPT
    assert by_id["worker_gap"].system_prompt == _DEFAULT_GAP_QUESTION_PROMPT


def test_every_builtin_record_round_trips():
    """GIVEN each built-in agent THEN it survives a full to_dict/from_dict round-trip."""
    for agent in build_builtin_agents():
        assert AgentRecord.from_dict(agent.to_dict()) == agent


# ── Persisted registry (store) ───────────────────────────────────────────────


def test_store_seeds_builtin_agents_on_init():
    """GIVEN a fresh store THEN the seven built-in agents are seeded and listable."""
    store = _temp_store()
    seeded = store.list_agent_records()
    assert {a.agent_id for a in seeded} == {a.agent_id for a in build_builtin_agents()}


def test_store_get_agent_record_by_id():
    """GIVEN a seeded store WHEN getting an agent by id THEN the record is returned (or None)."""
    store = _temp_store()
    intake = store.get_agent_record("worker_intake")
    assert intake is not None and intake.kind == AGENT_KIND_WORKER
    assert store.get_agent_record("does_not_exist") is None


def test_store_upsert_custom_agent_round_trips():
    """GIVEN a custom agent WHEN upserted THEN it persists and round-trips exactly."""
    store = _temp_store()
    custom = AgentRecord(
        agent_id="worker_custom_triage",
        name="Triage Worker",
        kind=AGENT_KIND_WORKER,
        description="Use me to triage and tag low-priority requests.",
        is_builtin=False,
    )
    store.upsert_agent_record(custom)

    fetched = store.get_agent_record("worker_custom_triage")
    assert fetched == custom


def test_store_list_by_kind_filters():
    """GIVEN seeded agents WHEN listing by kind THEN only that kind is returned."""
    store = _temp_store()
    watchers = store.list_agent_records_by_kind(AGENT_KIND_WATCHER)
    workers = store.list_agent_records_by_kind(AGENT_KIND_WORKER)
    assert {a.agent_id for a in watchers} == {
        "watcher_servicenow_poller",
        "watcher_github_pr",
        "watcher_discord_listener",
    }
    assert all(a.kind == AGENT_KIND_WORKER for a in workers)
    assert len(workers) >= 4


def test_store_delete_agent_record():
    """GIVEN a stored agent WHEN deleted THEN it is gone and the call reports the deletion."""
    store = _temp_store()
    assert store.delete_agent_record("worker_intake") is True
    assert store.get_agent_record("worker_intake") is None
    assert store.delete_agent_record("worker_intake") is False


def test_store_seeding_is_idempotent_across_restarts():
    """GIVEN the same database opened twice THEN re-seeding does not duplicate built-ins."""
    temporary_directory = tempfile.mkdtemp()
    database_path = f"{temporary_directory}/agents.sqlite3"

    first = AdminConsoleStore(database_path=database_path)
    count_after_first = len(first.list_agent_records())

    second = AdminConsoleStore(database_path=database_path)
    count_after_second = len(second.list_agent_records())

    assert count_after_first == count_after_second == 7
