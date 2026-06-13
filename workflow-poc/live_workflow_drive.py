"""
Drive a registered workflow against the REAL connectors through the new model (Phase 7 live-verify).

This is the credentialed end-to-end check the plan's verification standard calls for: the same
``playbook_runner`` that produces the offline trace runs a workflow over the live ServiceNow / Jira /
LLM services here, via the executors in ``live_playbook_executors``.

**Read-only by default.** Without ``--write`` it runs only the non-mutating steps (intake reads and
normalizes a real ServiceNow ticket, then validation and gap questions run) — no Jira issue is created
and nothing is written back. Pass ``--write`` to run a workflow that includes the Jira-create step,
which DOES create a real Jira issue. Run this inside the Forge Terminal session with the connector
credentials injected (vault: ServiceNow/Jira URLs + auth, an LLM key, JIRA_PROJECT_KEY).

Usage:
    python live_playbook_drive.py --ticket INC0012345            # read-only: intake -> validate -> gap
    python live_playbook_drive.py --ticket INC0012345 --write    # also creates a real Jira issue
"""

from __future__ import annotations

import argparse
import os

from admin_console_store import AdminConsoleStore
from agent_registry import (
    AGENT_ID_GAP,
    AGENT_ID_INTAKE,
    AGENT_ID_JIRA,
    AGENT_ID_VALIDATOR,
)
from live_workflow_executors import build_live_executors_from_environment
from workflow_builder import build_linear_workflow
from workflow_runner import run_workflow

_READ_ONLY_STEPS = [AGENT_ID_INTAKE, AGENT_ID_VALIDATOR, AGENT_ID_GAP]
_FULL_STEPS = [AGENT_ID_INTAKE, AGENT_ID_VALIDATOR, AGENT_ID_JIRA]


def main() -> int:
    parser = argparse.ArgumentParser(description="Drive a workflow against live connectors.")
    parser.add_argument("--ticket", required=True, help="A real ServiceNow ticket id to drive, e.g. INC0012345.")
    parser.add_argument(
        "--write",
        action="store_true",
        help="Run the Jira-create step too — THIS CREATES A REAL JIRA ISSUE. Default is read-only.",
    )
    args = parser.parse_args()

    store = AdminConsoleStore()
    agents = store.list_agent_records()
    steps = _FULL_STEPS if args.write else _READ_ONLY_STEPS
    workflow = build_linear_workflow(
        name="Live drive",
        trigger="Live verification of the new model against real connectors.",
        description="",
        worker_agent_ids=steps,
        agents=agents,
    )

    mode = "WRITE (creates a real Jira issue)" if args.write else "READ-ONLY (no Jira create, no writeback)"
    print(f"Driving workflow over LIVE connectors — mode: {mode}")
    print(f"  ticket: {args.ticket}")
    print(f"  steps : {steps}")
    print(f"  JIRA_PROJECT_KEY={os.getenv('JIRA_PROJECT_KEY') or '(unset)'}\n")

    executors = build_live_executors_from_environment()
    run = run_workflow(workflow, {"ticket_id": args.ticket}, agents, executors=executors)

    print(f"completed={run.completed}")
    for step in run.steps:
        print(f"  [{step.status:7}] {step.name}: {step.summary}")
        if step.output:
            print(f"            -> {step.output}")
    return 0 if run.completed else 1


if __name__ == "__main__":
    raise SystemExit(main())
