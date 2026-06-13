"""
The workflow runner — executes a registered workflow over the agent registry (Phase 7: wire).

This is the wire that brings the pieces together: a workflow (built-in or generated) is run by
walking its graph's agent steps in order and dispatching each one to its implementation. Two paths:

- **Offline** (no credentials): the analytical workers with a deterministic rule-based path (the
  Definition-of-Ready validator and the gap-question generator) actually run, and state threads
  between them (the validator's missing criteria feed the gap step). This is what makes the flow
  demonstrable and CI-testable end to end.
- **Live**: connector-backed workers (intake, jira) are dispatched to injected ``executors`` when
  provided; without one, the step is honestly recorded as skipped ("needs a live connector") rather
  than faked. A credentialed session wires the real services in and the same runner drives them.

The run returns a **trace** — which steps ran, were skipped, or errored, with each one's summary and
output — which the console renders as the monitoring view.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Sequence

from agent_registry import AgentRecord
from agent_test_runner import run_agent_offline
from workflow_registry import NODE_KIND_AGENT, Workflow

# A live executor runs one connector-backed step: it receives the accumulated run context and returns
# a ``{"summary": str, "output": dict}`` result. Injected by a credentialed caller; absent in CI.
StepExecutor = Callable[[dict[str, Any]], dict[str, Any]]

STEP_STATUS_RAN = "ran"
STEP_STATUS_SKIPPED = "skipped"
STEP_STATUS_ERROR = "error"


@dataclass(frozen=True)
class PlaybookStepRun:
    """The outcome of running one workflow step."""

    agent_id: str
    name: str
    status: str  # ran | skipped | error
    summary: str = ""
    output: dict[str, Any] | None = None


@dataclass(frozen=True)
class PlaybookRun:
    """The trace of running a whole workflow: its ordered steps plus whether every step ran."""

    playbook_id: str
    completed: bool
    steps: list[PlaybookStepRun] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _thread_output_into_context(context: dict[str, Any], output: dict[str, Any]) -> None:
    """Carry useful outputs forward so a later step sees an earlier one's result.

    Kept intentionally narrow: the validator's missing criteria become the gap step's
    ``missing_criteria`` so the two analytical workers chain just like they do in Workflow #1.
    """
    if "missing_criteria" in output:
        context["missing_criteria"] = list(output["missing_criteria"])


def run_workflow(
    workflow: Workflow,
    sample_input: dict[str, Any],
    agents: Sequence[AgentRecord],
    *,
    executors: dict[str, StepExecutor] | None = None,
) -> PlaybookRun:
    """Run a workflow's agent steps in order and return the trace.

    ``executors`` maps an agent id to a live implementation (for connector-backed steps). Steps with
    no executor fall back to the offline runner; if that has no path for the agent, the step is
    recorded as skipped — the run continues so the trace shows the whole flow.
    """
    executors = executors or {}
    agents_by_id = {record.agent_id: record for record in agents}
    context: dict[str, Any] = dict(sample_input)
    step_runs: list[PlaybookStepRun] = []
    completed = True

    for node in workflow.graph_spec.nodes:
        if node.kind != NODE_KIND_AGENT or not node.agent_id:
            continue
        agent_id = node.agent_id
        name = agents_by_id[agent_id].name if agent_id in agents_by_id else agent_id

        if agent_id in executors:
            try:
                result = executors[agent_id](context)
                output = result.get("output") or {}
                step_runs.append(PlaybookStepRun(agent_id, name, STEP_STATUS_RAN, result.get("summary", ""), output))
                context.update(output)
                _thread_output_into_context(context, output)
            except Exception as execution_error:  # noqa: BLE001 - record, don't abort the whole trace
                step_runs.append(PlaybookStepRun(agent_id, name, STEP_STATUS_ERROR, str(execution_error), None))
                completed = False
            continue

        offline_result = run_agent_offline(agent_id, context)
        if offline_result["ran"]:
            output = offline_result["output"] or {}
            step_runs.append(PlaybookStepRun(agent_id, name, STEP_STATUS_RAN, offline_result["summary"], output))
            _thread_output_into_context(context, output)
        else:
            step_runs.append(PlaybookStepRun(agent_id, name, STEP_STATUS_SKIPPED, offline_result["reason"] or "", None))
            completed = False

    return PlaybookRun(playbook_id=workflow.playbook_id, completed=completed, steps=step_runs)
