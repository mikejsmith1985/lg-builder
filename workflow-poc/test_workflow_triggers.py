"""Tests for the first-class trigger abstraction.

Guards the Phase 2 contract: the runner hosts more than one trigger and runs each
enabled one per cycle, in isolation (one failing never stops the others), and a
single-trigger setup behaves exactly as before.
"""

import asyncio

import pytest

from workflow_triggers import WorkflowTrigger, run_trigger_cycle


class RecordingTrigger:
    """Minimal WorkflowTrigger that records when it ran and yields fixed outcomes."""

    def __init__(self, name, outcomes=None, enabled=True, raises=False):
        self.name = name
        self._outcomes = outcomes or []
        self._enabled = enabled
        self._raises = raises
        self.cycles_run = 0

    def is_enabled(self) -> bool:
        return self._enabled

    async def run_cycle(self):
        self.cycles_run += 1
        if self._raises:
            raise RuntimeError(f"{self.name} boom")
        return list(self._outcomes)


def test_runtime_protocol_membership():
    assert isinstance(RecordingTrigger("a"), WorkflowTrigger)


def test_single_trigger_runs_and_returns_its_outcomes():
    trigger = RecordingTrigger("intake", outcomes=["t1", "t2"])
    outcomes = asyncio.run(run_trigger_cycle([trigger]))
    assert trigger.cycles_run == 1
    assert outcomes == ["t1", "t2"]


def test_two_triggers_both_run_in_one_cycle():
    first = RecordingTrigger("servicenow_intake", outcomes=["a"])
    second = RecordingTrigger("jira_done_close", outcomes=["b", "c"])
    outcomes = asyncio.run(run_trigger_cycle([first, second]))
    assert first.cycles_run == 1
    assert second.cycles_run == 1
    assert outcomes == ["a", "b", "c"]


def test_disabled_trigger_is_skipped():
    enabled = RecordingTrigger("enabled", outcomes=["x"])
    disabled = RecordingTrigger("disabled", outcomes=["y"], enabled=False)
    outcomes = asyncio.run(run_trigger_cycle([enabled, disabled]))
    assert enabled.cycles_run == 1
    assert disabled.cycles_run == 0
    assert outcomes == ["x"]


def test_one_failing_trigger_does_not_stop_the_others():
    failing = RecordingTrigger("flaky", raises=True)
    healthy = RecordingTrigger("healthy", outcomes=["ok"])
    # The failing trigger is logged and skipped — the healthy one still runs.
    outcomes = asyncio.run(run_trigger_cycle([failing, healthy]))
    assert failing.cycles_run == 1
    assert healthy.cycles_run == 1
    assert outcomes == ["ok"]


def test_empty_trigger_list_is_a_noop():
    assert asyncio.run(run_trigger_cycle([])) == []
