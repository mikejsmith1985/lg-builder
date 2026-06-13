"""
Tests for the workflow runner (Phase 7: wire).

These prove a registered workflow actually *runs* over the registry: a generated flow of the two
offline analytical workers runs end to end (with state threading validator -> gap), the built-in
Workflow #1 runs its analytical steps offline while honestly skipping the connector steps, and an
injected live executor takes over a connector step.
"""

from __future__ import annotations

from agent_registry import AGENT_ID_GAP, AGENT_ID_INTAKE, AGENT_ID_VALIDATOR, build_builtin_agents
from workflow_builder import build_linear_workflow
from workflow_registry import build_builtin_workflows
from workflow_runner import STEP_STATUS_RAN, STEP_STATUS_SKIPPED, run_workflow

_SAMPLE = {
    "title": "Add CSV export to the reports page",
    "description": "As an analyst I want CSV export so I can share reports.",
}


def test_generated_validator_then_gap_playbook_runs_end_to_end():
    """GIVEN a generated [validator, gap] workflow THEN both steps run offline and it completes."""
    agents = build_builtin_agents()
    workflow = build_linear_workflow(
        name="DoR check + clarify",
        trigger="Run me to check readiness and ask questions.",
        description="",
        worker_agent_ids=[AGENT_ID_VALIDATOR, AGENT_ID_GAP],
        agents=agents,
    )

    run = run_workflow(workflow, _SAMPLE, agents)

    assert run.completed is True
    statuses = [(s.agent_id, s.status) for s in run.steps]
    assert statuses == [(AGENT_ID_VALIDATOR, STEP_STATUS_RAN), (AGENT_ID_GAP, STEP_STATUS_RAN)]
    # The validator produced a verdict and the gap step produced questions (state threaded through).
    validator_step = run.steps[0]
    assert "is_ready" in (validator_step.output or {})
    gap_step = run.steps[1]
    assert "questions" in (gap_step.output or {})


def test_builtin_playbook_one_runs_analytical_steps_and_skips_connectors_offline():
    """GIVEN Workflow #1 run offline THEN validator/gap run and intake/jira are honestly skipped."""
    agents = build_builtin_agents()
    workflow = build_builtin_workflows()[0]

    run = run_workflow(workflow, _SAMPLE, agents)

    by_agent = {s.agent_id: s.status for s in run.steps}
    assert by_agent[AGENT_ID_VALIDATOR] == STEP_STATUS_RAN
    assert by_agent[AGENT_ID_GAP] == STEP_STATUS_RAN
    assert by_agent[AGENT_ID_INTAKE] == STEP_STATUS_SKIPPED  # needs a live ServiceNow connector
    # Not every step ran offline, so the run is not marked complete (honest, not faked).
    assert run.completed is False


def test_injected_executor_runs_a_connector_step_live():
    """GIVEN a live executor for intake THEN that step runs via the executor, not skipped."""
    agents = build_builtin_agents()
    workflow = build_linear_workflow(
        name="Intake only",
        trigger="Run me to normalize a ticket.",
        description="",
        worker_agent_ids=[AGENT_ID_INTAKE],
        agents=agents,
    )

    def fake_intake(context):
        return {"summary": "Normalized.", "output": {"normalized_title": context.get("title", "")}}

    run = run_workflow(workflow, _SAMPLE, agents, executors={AGENT_ID_INTAKE: fake_intake})

    assert run.completed is True
    assert run.steps[0].status == STEP_STATUS_RAN
    assert run.steps[0].output == {"normalized_title": _SAMPLE["title"]}
