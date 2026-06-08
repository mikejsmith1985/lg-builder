"""
First-class workflow triggers for the continuous runner.

Historically the runner had exactly one implicit trigger: a loop that polled
ServiceNow for new tickets and ran the intake workflow. This module promotes
"what starts a run" to a first-class concept so the runner can host more than one.

A trigger owns BOTH halves of a source of work:
  - what it polls (e.g. ServiceNow for new tickets; Jira for issues that reached Done)
  - what runs for each item it finds (the intake workflow; a close-the-loop action)

That trigger-owns-its-handler shape is what lets a second trigger run a *different*
workflow than the first — the runner just hosts the list and calls run_cycle() on
each enabled trigger every poll cycle, in isolation so one failing trigger never
stops the others.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional, Protocol, runtime_checkable

from pipeline_telemetry import EVT_TRIGGER_CYCLE_COMPLETED, EVT_TRIGGER_ERROR, telemetry

logger = logging.getLogger(__name__)


@runtime_checkable
class WorkflowTrigger(Protocol):
    """A source that, once per poll cycle, finds work and handles it.

    Implementations encapsulate their own polling, de-duplication, and per-item
    handling. The runner treats every trigger uniformly via run_cycle().
    """

    name: str

    def is_enabled(self) -> bool:
        """Return True when this trigger should run this cycle (e.g. it has poll targets)."""
        ...

    async def run_cycle(self) -> list[Any]:
        """Run one poll-and-handle cycle, returning any per-item outcomes (for logging/tests)."""
        ...


async def run_trigger_cycle(
    triggers: list[WorkflowTrigger],
    on_error: Optional[Callable[[str, Exception], None]] = None,
    on_cycle_complete: Optional[Callable[[str, bool, Optional[str], bool], None]] = None,
) -> list[Any]:
    """Run one poll cycle across all enabled triggers; return their combined outcomes.

    Triggers are isolated: one raising is reported and skipped so it can never prevent
    the others from running (a Jira-Done trigger failing must not stall ServiceNow
    intake, and vice versa). KeyboardInterrupt is *not* caught — it propagates so the
    runner can shut down gracefully.

    on_error lets the runner decide how a trigger failure surfaces (e.g. print the
    operator-facing runner error line); it defaults to a warning log.

    on_cycle_complete, when provided, is called after each trigger with:
        (trigger_name: str, ok: bool, error: str | None, is_enabled: bool)
    Use this to record heartbeats without coupling the trigger loop to any store.
    """
    combined_outcomes: list[Any] = []
    for trigger in triggers:
        trigger_name = getattr(trigger, "name", trigger.__class__.__name__)
        is_enabled = False
        try:
            is_enabled = trigger.is_enabled()
            if not is_enabled:
                if on_cycle_complete is not None:
                    on_cycle_complete(trigger_name, True, None, False)
                continue
            outcomes = await trigger.run_cycle()
            if outcomes:
                combined_outcomes.extend(outcomes)
            telemetry.emit(EVT_TRIGGER_CYCLE_COMPLETED, {"trigger": trigger_name})
            if on_cycle_complete is not None:
                on_cycle_complete(trigger_name, True, None, True)
        except Exception as trigger_error:  # noqa: BLE001 — isolation is the whole point
            error_str = str(trigger_error)
            telemetry.emit(EVT_TRIGGER_ERROR, {"trigger": trigger_name, "error": error_str})
            if on_error is not None:
                on_error(trigger_name, trigger_error)
            else:
                logger.warning("Trigger '%s' failed this cycle: %s", trigger_name, trigger_error)
            if on_cycle_complete is not None:
                on_cycle_complete(trigger_name, False, error_str, is_enabled)
    return combined_outcomes
