"""
The playbook builder — turns a plain-English flow (as a constrained spec) into a *validated* draft
playbook, composed only from agents that already exist in the registry.

Phase 6 of the agents -> supervisor -> playbooks direction. The plan's biggest risk is "English ->
runnable artifact", so generation here is deliberately **tightly templated, not free-form code**:

- Flowbot (or the viewer composer) chooses a *name*, a *trigger*, a *description*, and an ordered list
  of **worker agent ids** — that is the entire generated surface. No code, no arbitrary graphs.
- This module validates that every chosen step is a real, registered *worker* and assembles a
  well-formed linear graph (step -> step -> … -> Complete). An unknown or non-worker step is
  rejected before anything can be previewed, let alone saved.
- The result is a draft ``Playbook`` (``source = generated``) that is **not persisted** — it is
  rendered in the viewer and only written to the library after a human approves (the HITL gate).

Generated playbooks are linear for now (a straight sequence of workers); richer branching (like
Playbook #1's Definition-of-Ready gate) stays a built-in until generation is widened carefully.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Optional, Sequence

from agent_registry import AGENT_KIND_WORKER, AgentRecord
from playbook_registry import (
    LANE_SPINE,
    NODE_KIND_AGENT,
    NODE_KIND_CONNECTOR,
    NODE_KIND_HITL_GATE,
    NODE_KIND_TERMINAL,
    PLAYBOOK_SOURCE_GENERATED,
    Playbook,
    PlaybookEdge,
    PlaybookGraphSpec,
    PlaybookNode,
)


@dataclass
class WorkflowStep:
    """One step in a workflow draft — agent worker, external-system connector, or HITL gate."""

    kind: str  # NODE_KIND_AGENT | NODE_KIND_CONNECTOR | NODE_KIND_HITL_GATE
    label: str  # display label; resolved from agent registry when empty + kind == agent
    agent_id: Optional[str] = None  # required for agent steps
    lane: str = field(default=LANE_SPINE)


def build_workflow_from_steps(
    *,
    name: str,
    trigger: str,
    description: str,
    steps: Sequence[WorkflowStep],
    agents: Sequence[AgentRecord],
    playbook_id: str | None = None,
) -> Playbook:
    """Assemble a validated playbook from an ordered list of mixed-kind steps.

    Agent steps are validated against the registry (must exist and be workers). Connector and
    HITL-gate steps pass through with their given label — they are layout-only nodes until Phase 7
    wires them to live connectors.

    Raises ``ValueError`` when an agent step references an unknown or non-worker agent, or the step
    list is empty.
    """
    if not steps:
        raise ValueError("A workflow needs at least one step.")

    agents_by_id = {record.agent_id: record for record in agents}

    agent_steps = [s for s in steps if s.kind == NODE_KIND_AGENT]
    unknown = [s.agent_id for s in agent_steps if s.agent_id and s.agent_id not in agents_by_id]
    if unknown:
        raise ValueError(f"Unknown agents (not in the registry): {', '.join(str(a) for a in unknown)}.")
    non_workers = [
        s.agent_id for s in agent_steps
        if s.agent_id and agents_by_id.get(s.agent_id) is not None
        and agents_by_id[s.agent_id].kind != AGENT_KIND_WORKER
    ]
    if non_workers:
        raise ValueError(
            f"Playbook steps must be workers (watchers inject events, they aren't steps): "
            f"{', '.join(str(a) for a in non_workers)}."
        )

    nodes: list[PlaybookNode] = []
    edges: list[PlaybookEdge] = []
    previous_node_id: str | None = None

    for step_index, step in enumerate(steps):
        node_id = f"step_{step_index}"
        label = step.label
        if step.kind == NODE_KIND_AGENT and step.agent_id and not label:
            label = agents_by_id[step.agent_id].name

        nodes.append(PlaybookNode(
            node_id=node_id,
            label=label,
            kind=step.kind,
            lane=step.lane,
            agent_id=step.agent_id,
        ))
        if previous_node_id is not None:
            edges.append(PlaybookEdge(previous_node_id, node_id))
        previous_node_id = node_id

    nodes.append(PlaybookNode("done", "Complete", NODE_KIND_TERMINAL, LANE_SPINE))
    if previous_node_id is not None:
        edges.append(PlaybookEdge(previous_node_id, "done"))

    agent_ids = [s.agent_id for s in steps if s.kind == NODE_KIND_AGENT and s.agent_id]
    graph_ref = f"generated:workflow:{','.join(agent_ids)}" if agent_ids else "generated:workflow"

    return Playbook(
        playbook_id=playbook_id or f"playbook_{uuid.uuid4().hex[:12]}",
        name=name,
        description=description,
        trigger=trigger,
        source=PLAYBOOK_SOURCE_GENERATED,
        graph_ref=graph_ref,
        graph_spec=PlaybookGraphSpec(nodes=nodes, edges=edges),
        is_builtin=False,
    )


def build_linear_playbook(
    *,
    name: str,
    trigger: str,
    description: str,
    worker_agent_ids: Sequence[str],
    agents: Sequence[AgentRecord],
    playbook_id: str | None = None,
) -> Playbook:
    """Assemble a validated, linear draft playbook from an ordered list of registered worker agents.

    Raises ``ValueError`` (caught by the API as a 422 and by Flowbot as a recoverable message) when a
    step is unknown, is not a worker, or the list is empty. Delegates to ``build_workflow_from_steps``
    — kept for backward compatibility.
    """
    step_ids = [str(agent_id) for agent_id in worker_agent_ids]
    if not step_ids:
        raise ValueError("A playbook needs at least one worker step.")
    steps = [WorkflowStep(kind=NODE_KIND_AGENT, label="", agent_id=agent_id) for agent_id in step_ids]
    return build_workflow_from_steps(
        name=name,
        trigger=trigger,
        description=description,
        steps=steps,
        agents=agents,
        playbook_id=playbook_id,
    )
