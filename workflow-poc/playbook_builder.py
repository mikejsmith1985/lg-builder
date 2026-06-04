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
from typing import Sequence

from agent_registry import AGENT_KIND_WORKER, AgentRecord
from playbook_registry import (
    LANE_SPINE,
    NODE_KIND_AGENT,
    NODE_KIND_TERMINAL,
    PLAYBOOK_SOURCE_GENERATED,
    Playbook,
    PlaybookEdge,
    PlaybookGraphSpec,
    PlaybookNode,
)

# A generated linear playbook records its step order in graph_ref so its executable intent is legible
# even before execution lands (Phase 7) — "run these workers in this order".
_GRAPH_REF_PREFIX = "generated:linear"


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
    step is unknown, is not a worker, or the list is empty — so an invalid flow can never reach the
    viewer or the library. Does **not** persist anything; the caller decides when (after approval).
    """
    step_ids = [str(agent_id) for agent_id in worker_agent_ids]
    if not step_ids:
        raise ValueError("A playbook needs at least one worker step.")

    agents_by_id = {record.agent_id: record for record in agents}
    unknown = [agent_id for agent_id in step_ids if agent_id not in agents_by_id]
    if unknown:
        raise ValueError(f"Unknown agents (not in the registry): {', '.join(unknown)}.")
    non_workers = [agent_id for agent_id in step_ids if agents_by_id[agent_id].kind != AGENT_KIND_WORKER]
    if non_workers:
        raise ValueError(
            f"Playbook steps must be workers (watchers inject events, they aren't steps): "
            f"{', '.join(non_workers)}."
        )

    nodes: list[PlaybookNode] = []
    edges: list[PlaybookEdge] = []
    previous_node_id: str | None = None
    for step_index, agent_id in enumerate(step_ids):
        node_id = f"step_{step_index}"
        nodes.append(
            PlaybookNode(
                node_id=node_id,
                label=agents_by_id[agent_id].name,
                kind=NODE_KIND_AGENT,
                lane=LANE_SPINE,
                agent_id=agent_id,
            )
        )
        if previous_node_id is not None:
            edges.append(PlaybookEdge(previous_node_id, node_id))
        previous_node_id = node_id

    nodes.append(PlaybookNode("done", "Complete", NODE_KIND_TERMINAL, LANE_SPINE))
    edges.append(PlaybookEdge(previous_node_id, "done"))

    # Playbook.__post_init__ enforces a non-empty id, a non-empty trigger, and a known source.
    return Playbook(
        playbook_id=playbook_id or f"playbook_{uuid.uuid4().hex[:12]}",
        name=name,
        description=description,
        trigger=trigger,
        source=PLAYBOOK_SOURCE_GENERATED,
        graph_ref=f"{_GRAPH_REF_PREFIX}:{','.join(step_ids)}",
        graph_spec=PlaybookGraphSpec(nodes=nodes, edges=edges),
        is_builtin=False,
    )
