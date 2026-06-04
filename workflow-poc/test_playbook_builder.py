"""
Tests for the constrained playbook builder (Phase 6).

Generation is deliberately templated: a playbook is an ordered list of *registered worker* agents,
assembled into a validated linear graph. These tests pin that the builder composes only from real
workers, rejects anything else before it can be previewed or saved, and produces a well-formed,
round-trippable draft.
"""

from __future__ import annotations

import pytest

from agent_registry import AGENT_ID_GAP, AGENT_ID_INTAKE, AGENT_ID_VALIDATOR, build_builtin_agents
from playbook_builder import build_linear_playbook
from playbook_registry import NODE_KIND_AGENT, NODE_KIND_TERMINAL, PLAYBOOK_SOURCE_GENERATED, Playbook


def _agents():
    return build_builtin_agents()


def test_builds_a_validated_linear_draft_from_workers():
    """GIVEN an ordered list of workers THEN a generated, linear, round-trippable playbook is built."""
    playbook = build_linear_playbook(
        name="Quick Triage",
        trigger="Run me when a low-priority request arrives.",
        description="Intake then validate.",
        worker_agent_ids=[AGENT_ID_INTAKE, AGENT_ID_VALIDATOR],
        agents=_agents(),
    )
    assert playbook.source == PLAYBOOK_SOURCE_GENERATED and playbook.is_builtin is False
    assert playbook.trigger and playbook.playbook_id

    agent_node_ids = [n.agent_id for n in playbook.graph_spec.nodes if n.kind == NODE_KIND_AGENT]
    assert agent_node_ids == [AGENT_ID_INTAKE, AGENT_ID_VALIDATOR]  # order preserved
    # Linear: one terminal at the end, edges chain step_0 -> step_1 -> done.
    terminals = [n for n in playbook.graph_spec.nodes if n.kind == NODE_KIND_TERMINAL]
    assert len(terminals) == 1
    assert ("step_1", "done") in {(e.source, e.target) for e in playbook.graph_spec.edges}
    assert Playbook.from_dict(playbook.to_dict()) == playbook


def test_rejects_empty_step_list():
    with pytest.raises(ValueError):
        build_linear_playbook(name="x", trigger="run me when", description="", worker_agent_ids=[], agents=_agents())


def test_rejects_unknown_agent():
    with pytest.raises(ValueError):
        build_linear_playbook(
            name="x", trigger="run me when", description="",
            worker_agent_ids=["worker_does_not_exist"], agents=_agents(),
        )


def test_rejects_a_watcher_as_a_step():
    """GIVEN a watcher in the step list THEN it is rejected — watchers inject events, they aren't steps."""
    with pytest.raises(ValueError):
        build_linear_playbook(
            name="x", trigger="run me when", description="",
            worker_agent_ids=[AGENT_ID_INTAKE, "watcher_servicenow_poller"], agents=_agents(),
        )
