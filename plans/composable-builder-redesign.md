# Plan: General AI + LangGraph Workflow Engine

> Supersedes earlier framings. North star agreed with the user: this is **not** an intake tool with a
> bolted-on build/production pipeline. It is a **general-purpose workflow engine** that uses LangGraph + AI
> to orchestrate *any* workflow, for *any* business, for *any* user. The original Intake → AI-Augmented
> Build → Production diagram is **Template #1** — one example workflow — **not the framework**. Nothing is
> hardcoded to it; it will be outgrown on day one, and that's expected.

## First principles

1. **No privileged stages.** There is no special "Intake", "Build", or "Production" baked into the engine.
   A workflow is **user-defined containers** filled with **connector + action records**. Build and
   Production are not stages — they are just more actions, backed by connectors (an "AI-coding" connector,
   a "monitoring" connector), exactly like "Create → Jira" is backed by the Jira connector.
2. **Connectors are the only extension point, and they are open-ended.** New capability = a new connector
   adapter, never an engine change. Jira / GitHub / ServiceNow today; an AI-coding connector, a monitoring
   connector, Slack, a database, etc. over months and years.
3. **Wrap, don't rewrite.** Today's build runner (AI coding) and production runner (monitoring) get a
   "plug" (a connector adapter) so the engine can call them as actions. Their messy specialized logic
   stays where it is; the engine stays general.
4. **The engine guarantees completability.** Because we're handing non-technical users a fully general
   engine, the builder must make it *impossible to build a workflow that can't finish* (the Validity
   Contract below). This is the central guardrail, not an afterthought.
5. **AI is a first-class orchestration tool**, not just content generation: gates (DoR/DoD) are AI
   evaluations; future actions can include AI routing/decisions. The LangGraph graph is **built
   dynamically** from whatever the user composed.

## The model

A workflow is **ordered, user-defined containers** (phases). Each container has a **main lane** and a
**needs-work lane**, each an ordered list of **actions** from one open-ended palette.

```
WORKFLOW (Template #1 — the SDLC example, assembled from cards, not hardcoded)
 ▾ CONTAINER "Intake"
    main:       Source → ServiceNow · DoR
    needs-work: Gap Analysis · HITL Pause   (loops back to DoR)
 ▾ CONTAINER "Delivery"
    main:       Create → Jira · Create → GitHub · DoD · Writeback → Origin
 ▾ CONTAINER "Build"           ← later: an action backed by the AI-coding connector
    main:       Generate code → AICoder
 ▾ CONTAINER "Production"      ← later: an action backed by the monitoring connector
    main:       Monitor → AppInsights · DoD · Close → Origin
```

### Action kinds (one palette, connector-backed where it touches the outside world)

| Kind | Connector? | Backed by | Status |
|---|---|---|---|
| **Source** | yes | inbound adapter (poll + normalize) | ServiceNow now; Jira next |
| **DoR / DoD** | no (internal AI) | evaluator | DoR now; DoD next |
| **Gap Analysis / HITL Pause** | no (internal) | existing gap/HITL logic | now |
| **Create / Writeback / Close** | yes (+ **Origin**) | `ConnectorActionAdapter` | Jira/GitHub/ServiceNow now |
| **Generate / Build** | yes | *AI-coding connector* (wraps build runner) | future increment |
| **Monitor / Detect** | yes | *monitoring connector* (wraps production runner) | future increment |
| *(anything else)* | maybe | *new connector adapter* | open-ended forever |

The palette is **data-driven**: each connector declares which action kinds it supports, and the builder
renders them. Adding the AI-coding or monitoring connector later adds cards to the palette with **zero
engine change**.

### Per-container rules

- ≤ 1 DoR and ≤ 1 DoD per container.
- A gate (DoR/DoD) routes: **pass → continue**; **fail → run this container's needs-work lane → loop back
  to re-check**, bounded by a max-rounds guard ending in a defined terminal (park/block).
- The palette only offers connector+action pairs a configured, registered connector can execute.

## Data model

```
WorkflowBlueprintConfig:
  containers: list[Container]                # ordered, user-named

Container:
  id, name
  main_lane: list[Action]
  needs_work_lane: list[Action]

Action:
  instance_id
  action_kind: str          # "source"|"dor"|"dod"|"gap"|"hitl"|"create"|"writeback"|"close"|<future>
  connector:  str | null    # connector id, "origin", or null for internal kinds
  config: dict              # incl. FieldSpec[] for source/create
```

- `action_kind` + `connector` are **strings validated against the live connector registry**, not a fixed
  enum — so new connectors/actions extend the system without a schema change.
- Generalizes v1's `action_steps` (→ the create/writeback actions of a container) and the legacy
  `pipeline_steps`/`ready_path`/`not_ready_path` (→ containers + lanes).
- **Back-compat `from_dict` migration** (same discipline as `action_steps`): a blueprint without
  `containers` is synthesized so **every saved workflow behaves identically** — an "Intake" container
  (`Source→ServiceNow`, `DoR`; needs-work `Gap`, `HITL`) + a "Delivery" container (migrated `action_steps`
  as `Create→Jira`, `Writeback→Origin`; legacy `servicenow_close` → `Close→Origin`).

## Execution (LangGraph, built dynamically)

- Build the graph from `containers[].{main,needs_work}` at run time. One node per action, dispatched by
  `action_kind` to a **handler registry** (internal handlers reuse today's intake/validation/gap/hitl
  logic; connector kinds call the `Source`/`Action` adapters).
- **Gate routing**: a gate node gets conditional edges — pass → next main action / next container; fail →
  first needs-work action; the needs-work lane loops back to the gate (HITL interrupts, resumes,
  re-checks), bounded by the max-rounds guard.
- **Origin**: `Writeback/Close → Origin` resolves to the run's source connector via the source descriptor
  + `created_refs`.
- **Connector registry**: `Source` and `Action` adapters register by connector id; the engine never names
  a connector directly. This is how build/production (and everything future) plug in.

## Workflow Validity Contract (enforced at save — block + clear messaging)

A workflow is saveable only if it is **provably completable**:

1. **Reaches a terminal** — from Source, following pass-edges and bounded loop-backs, the flow reaches a
   defined end. No orphan/dead-end actions; no unreachable actions.
2. **Every gate's fail path resolves** — a DoR/DoD needs-work lane must loop back and be bounded
   (max rounds → park/block terminal). No infinite loops.
3. **Origin exists** — a `Writeback/Close → Origin` requires a `Source` earlier in the flow.
4. **Connector configured** — every connector-bound action's connector is registered + has credentials,
   or it is flagged not-runnable (and blocks save).
5. **Required fields satisfiable** — a `Create` with required fields has each one's value source set.
6. **Cardinality** — ≤ 1 DoR / ≤ 1 DoD per container.
7. **HITL has a resume path** — never a terminal with no continuation.

The builder runs this continuously and shows exactly what's missing; save is blocked until green. This is
what lets us safely give non-technical users a fully general engine.

## Unified field configuration (one experience, every connector)

```
FieldSpec { field_key, field_label, is_displayed, value_source, fixed_value, source_field, is_required }
value_source ∈ { from_source_field | fixed | ai_generated | not_set }
```
Card pattern everywhere: "Load fields from <connector>" (live discovery) → **check the fields you want** →
configure each as a card. Same component for **Source** (read/display) and **Create** (write). Replaces the
divergent Jira (cards) and ServiceNow (checkboxes) UIs; both migrate to `FieldSpec`.

## Builder UI (containers first, then fill)

1. **Lay out containers** — create / name / reorder (optionally start from a template such as the SDLC
   Template #1). This is the "framework" step that keeps the UI clean and the flow predictable.
2. **Fill each container** — drop connector+action cards into its main / needs-work lanes from the one
   palette (pick kind → if connector-bound, pick connector). Repeatable / reorderable; per-container rules
   + the Validity Contract enforced live, with the diagram showing the flow and flagging gaps.
3. Removes the redundant legacy cards and the `locked` concept entirely.

## Phasing (each = own branch + PR, squash to main, deploy local + ACA, verify before next)

**Build the general engine first; the SDLC flow rides on it as a template; specialized runners get wrapped
as connectors incrementally.**

1. **Engine model + migration (backend, no UI).** `containers`/lanes/`Action` on the blueprint; registry-
   validated `action_kind`/`connector`; `from_dict` migration synthesizing Intake + Delivery containers.
   Translation shim so the *current* graph still runs. Gate: full suite green, default workflow identical.
2. **Engine execution.** Build the LangGraph from containers/lanes via the handler+connector registry;
   per-gate pass/fail routing into the needs-work lane (loop-back + max-rounds). Migrate validation → one
   DoR gate. **Zero behavior change** for the migrated default.
3. **Validity Contract.** Implement the static completability checks (backend + live builder feedback).
4. **Builder UI: containers + unified palette.** Container-first layout, one palette, per-container rules,
   remove legacy cards/`locked`. tsc + vitest green.
5. **Unified field config** (shared `FieldSpec` + one component; per-connector discovery; migration).
6. **DoD action** (evaluator + in-pipeline DoD gate).
7. **Connector-agnostic Source + Writeback/Close → Origin**, then a **Jira source connector** — live-verify
   "intake from Jira, Create → GitHub for dev tracking, writeback to origin".
8. **First "non-CRUD" connector to prove generality** — wrap one specialized capability (candidate: the
   AI-coding connector around the build runner, or the monitoring connector around the production runner)
   as a registered connector exposing an action, with **no engine change**. This is the proof that
   Build/Production are just connectors, not stages.

(Further connectors — full build/production composition, Slack, DB, etc. — are ongoing increments on the
same engine, forever.)

## Risks

- **Engine rebuild is the riskiest change** — contained by phase 1's translation shim + phase 2's zero-
  behavior-change gate (the 860-test suite + e2e, default workflow byte-for-byte identical).
- **Runner ecosystem ripple** (build/production/close-loop/Discord/harness assume a ServiceNow origin) —
  inventoried and routed through the source abstraction in phase 7; deeper runner composition deferred to
  the connector-wrapping increments (phase 8+).
- **Field-config migration** — two models collapse into `FieldSpec`; round-trip every saved config.
- **Routing correctness** — per-gate branching + needs-work loop-back + HITL interrupt/resume must
  preserve the bounded-clarification behavior; cover with the generalized not-ready/resume tests.

## Open items (non-blocking)

- **DoD scope** — in-pipeline DoD now; end-of-lifecycle DoD (post-deploy) arrives naturally once the
  monitoring connector exists (phase 8+), not as a special case.
- **Which specialized connector to wrap first** in phase 8 (AI-coding vs monitoring) — pick at that point.

## Verification standard

Unit + tsc + vitest green and the default workflow proven identical after each backend phase; deploy local
+ ACA and a live drive after UI/connector phases — culminating in (a) an **intake-from-Jira → Create-GitHub
→ writeback-to-origin** run and (b) one specialized capability proven to plug in as a connector with no
engine change. Real runs, not just passing tests.
