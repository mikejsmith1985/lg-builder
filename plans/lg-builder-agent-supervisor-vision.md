# Execution Plan: LG-Builder — Agents, a Supervisor, and Playbooks

> **What this is.** The execution strategy for the next direction of LG-Builder, agreed in conversation.
> Start a fresh build session pointed at this file.
>
> **Snapshot preserved:** the current workflow-builder iteration is set aside on branch **`experiment-1`**
> (`2bd0163`). `main` is where we drive the new vision.

## The vision in one paragraph

We are **not** building a UI for LangGraph. LangGraph is the engine. **LG-Builder is the config +
monitoring + authoring surface.** The work is done by a workforce of **single-purpose agents** that a
**Supervisor agent (which we build and control)** routes between, using the **connectors** configured in
the console. Strict, gated flows (e.g. SDLC: DoR before Jira, HITL before merge) are expressed as
**playbooks** — deterministic LangGraph subgraphs that act as rails. **Flowbot is the entry point**:
you describe an agent or a playbook in plain English, Flowbot generates it, you **see it** (cards for
agents, the graph viewer for playbooks) and **approve** it into the library. Humans describe rules in
words; the LLM turns words into correct, reviewable code.

## North-star principles

1. **No graph-drawing UI.** You never wire nodes. You describe; Flowbot generates; you validate by
   *viewing*.
2. **The Supervisor is ours.** LangGraph gives primitives (state, routing, persistence); we build the
   supervisor agent — its prompt, routing logic, and rails are ours. *Because we own it, we own the rails.*
3. **Hybrid orchestration.** Dynamic supervisor routing for loose/ad-hoc work; deterministic **playbooks**
   for strict/compliance flows. The supervisor *follows* a playbook's rails, it doesn't improvise them.
4. **Two views, one truth.** Every agent renders as an **interactive card** (business view) with a **raw
   Python toggle** (developer view). Same agent, two relatable representations.
5. **Reuse, don't rebuild.** The connectors, agent services, HITL/checkpointing, Flowbot, the diagram
   viewer, and the deploy already exist — the new vision rides on them.

## The model (what we're building)

- **Agent record** — the unit. Fields: `id`, `name`, `kind` (`watcher` | `worker`), `description`
  ("use me when…", the text the supervisor routes on), `system_prompt`, `model` (from the live list —
  enforced), `connectors`/`tools` it may use, `io_contract` (inputs/outputs), `rails`/config. Persisted in
  a registry.
  - **Watchers** = long-running, always-on: SNow poller, GitHub-PR watcher, Discord listener. They
    *inject events*.
  - **Workers** = summoned on demand: DoR, Gap, Jira-create, build hand-off, etc.
- **Supervisor** — one agent we build. Each step: read state + the registry's descriptions → route to the
  next worker → loop until no agent applies (terminal). Loose work → LLM routing; gated work → follows a
  playbook's declared order.
- **Playbook** — a registered **deterministic LangGraph subgraph** (a generated `.py` graph file) plus
  metadata: `trigger` ("run me when X"), `description`. Unlimited playbooks; the supervisor routes incoming
  work to the matching one. The current SDLC flow becomes **Playbook #1**.
- **Flowbot** — entry point for authoring both agents and playbooks (English → generated record/code →
  view → approve → library).

## Agents ↔ Playbooks — no hard link; Flowbot cross-references at authoring time

**No physical linkage.** We do **not** store "Playbook X uses Agents A/B/C" as a relationship or
constraint — that just re-introduces the manual wiring we're removing. At **runtime the supervisor routes
to agents by their `description`**; LangGraph decides which agents apply to a given task. Let it.

**Cross-awareness lives in Flowbot, not the data model.** Flowbot reads the **whole registry** (every agent
+ every playbook) as context while authoring, which gives both directions for free:
- **Playbook generator → gap detection:** when a generated flow implies an agent that doesn't exist yet
  (e.g. a DoD gate), Flowbot surfaces it — *"this needs a DoD agent you don't have; create it?"* — and can
  author it inline. Authoring a playbook *discovers* the agents it needs.
- **Agent builder → playbook-as-context:** point Flowbot at a playbook and the agent it builds is shaped to
  fit that flow's expectations (its inputs/outputs and when it's invoked).

**Optional, non-enforced (skip unless wanted):** a playbook may *display* a soft, suggested "agents it
tends to use" hint for UX/observability — derived, never a constraint, never read at runtime.

Net: **runtime = LangGraph/supervisor decides which agent when; authoring = Flowbot cross-references agents
and playbooks for you.** No foreign key required.

## What to KEEP vs STRIP (read before deleting anything)

**STRIP (the workflow *builder*, not the wiring):**
- The builder UI: `WorkflowEditor` builder surface, `ActionStepBuilder`, `optionalStepCatalog`, the
  step-cards composition UI, the diagram *builder* affordances.
- The blueprint *composition* model used purely for visual building: `WorkflowBlueprintConfig.action_steps`
  / `pipeline_steps` / `ready_path` / `not_ready_path` *as an author-facing builder concept*.
- The "Workflow Builder" nav item.

**KEEP (load-bearing — the new vision runs on these):**
- **Connectors**: `ConnectorActionAdapter`, `github_write_client`, `jira_integration`, `intake_logic`/
  ServiceNow, Discord bridges, the connector config screens (these stay — the console still configures
  connectors).
- **Agent services**: intake / validator (DoR) / gap / jira — they become the first **agent records**.
- **Orchestration plumbing**: the LangGraph runtime, HITL pause/resume, checkpointing, the run-state
  registries, observability/Langfuse.
- **The running SDLC graph** — do not delete it; **reframe it as Playbook #1** so the live flow keeps
  working through the transition (zero downtime).
- **Flowbot** (`configurator_agent`, streaming clients, tools) — extended, not replaced.
- **The diagram viewer** (`diagrams-viewer`) — repurposed into the Playbook viewer.
- **Deploy** (docker-compose local + ACA), and the test suites.

## Phased execution (each phase = own branch + PR, squash to main, deploy local + ACA, verify)

**Phase 0 — Preserve (DONE).** `experiment-1` branch holds the current iteration.

**Phase 1 — Strip the builder, keep the wiring.** Remove the builder UI + the author-facing blueprint
composition; reframe the existing SDLC graph as "Playbook #1" so it keeps running. Connectors, agent
services, HITL, deploy all stay green. Gate: SDLC flow still runs end-to-end; suites pass.

**Phase 2 — Agent registry (backend).** The `Agent record` model + a persisted registry + migration
that seeds the existing code agents (intake/validator/gap/jira) as built-in records. Round-trip + tests.

**Phase 3 — Supervisor agent (backend).** Build the supervisor we control: read state + registry → route
to the next worker; watchers inject events; terminal when nothing applies. Use LangGraph's supervisor
pattern; keep rails declarative. Prove the SDLC flow runs via supervisor + registry (not the old graph
wiring) with **zero behavior change**.

**Phase 4 — Playbook model + library + viewer.** `Playbook` model (graph file + trigger + description) +
a library; repurpose the diagram viewer into a **read-only Playbook viewer**; render Playbook #1.

**Phase 5 — Agent Builder UI.** Flowbot tool(s) to create/edit agents from plain English. The Agent
Builder page: **cards** (business view) + **raw Python toggle** (dev view); list / create / edit / **test**
(run an agent on a sample input). Both audiences served by one screen.

**Phase 6 — Playbook Builder (Flowbot → viewer → library).** Flowbot turns a plain-English flow into a
generated playbook graph → renders it in the viewer → you approve → it's added to the library with its
trigger. This is the HITL gate on playbook creation.

**Phase 7 — Wire + monitor + live-verify.** Supervisor + registry + playbooks + watchers running together;
the console monitors routing/runs. Deploy; live-verify the SDLC playbook end-to-end through the new model.

## Honest risks (call these out, don't bury them)

1. **Flowbot generating *executable* code is the biggest risk.** Agents/playbooks that run as real Python
   must be: (a) generated against a constrained template/SDK (not free-form code), (b) **validated before
   it can run** (schema/lint/tests + the human approval gate in the viewer), and (c) sandboxed. Treat
   "English → running code" as the central hard problem, not a footnote. Start with tightly-templated
   generation, widen carefully.
2. **Determinism rails.** The supervisor must *follow* a playbook's order on gated flows and be unable to
   skip a gate. Encode rails as graph structure (deterministic edges), not as a prompt the LLM may ignore.
3. **Don't break the live SDLC flow during the transition.** Phase 1 reframes (doesn't delete) the SDLC
   graph; Phase 3 must prove the supervisor path is behavior-identical before the old wiring is removed.
4. **Dual representation (card ↔ Python).** Keep one source of truth (the agent record / generated file)
   and *derive* both the card and the raw view from it, so they can't drift.
5. **Secret/config hygiene** (we hit this hard this iteration): preserve keys/passwords on partial saves;
   only-real-models; fail loudly, never silent fallbacks. Carry those lessons forward.

## Start here (for the new session)

1. Read this file. Confirm KEEP-vs-STRIP above.
2. Phase 1: branch `feature/strip-workflow-builder`, remove the builder UI + author-facing blueprint
   composition, reframe SDLC as Playbook #1, keep everything else green, deploy + verify.
3. Proceed phase by phase. Each phase ships, deploys (local + ACA), and is verified live — same cadence
   as the connector work, honoring verify-before-claiming.

## Verification standard

Unit + tsc + vitest green; the live SDLC flow proven working after each backend phase; deploy local + ACA
and a real drive after UI/connector phases — culminating in: **describe a new agent and a new playbook to
Flowbot in plain English, watch it generate + render them, approve them, and see the supervisor route a
real ServiceNow ticket through the result.** Real runs, not just passing tests.
