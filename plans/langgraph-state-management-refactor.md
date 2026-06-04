# Plan — Adopt LangGraph-native state management (checkpointer + interrupt/resume)

> Status: **Proposed** (documented for implementation in a later session).
> Scope: replace the hand-rolled workflow-state persistence and HITL interrupt/resume
> with LangGraph's first-class primitives, **without changing any operator-facing behavior**
> or the data the product is required to persist.

---

## 1. Why

An architecture review found that the app uses LangGraph **only as a graph/router**
(`StateGraph` + nodes + conditional edges + `ainvoke`) and **re-implemented the parts the
framework is designed to own**: durable workflow-state persistence and the HITL
interrupt/resume mechanic.

Evidence (intake orchestrator — the same shape repeats in the build/production graphs):

| Concern | What the framework provides | What we built instead |
|---|---|---|
| Compile a durable graph | `graph.compile(checkpointer=…)` | `workflow_graph.compile()` with **no checkpointer** — `langgraph_orchestrator.py:534` |
| Persist run state | `SqliteSaver` / `PostgresSaver` / any `BaseCheckpointSaver`, keyed by `thread_id` | custom `SQLiteStateCheckpointer.save_state(run_id, …)` over a custom `workflow_state` table — `langgraph_orchestrator.py:122` |
| Scope a run | `config={"configurable": {"thread_id": run_id}}` | none — `ainvoke(initial_graph_state)` with no config — `:291`, `:404` |
| Pause for a human | `interrupt(payload)` | manual `is_interrupted` / `interruption_checkpoint_id` flags threaded through state — `:664` |
| Resume | `graph.invoke(Command(resume=value), config=…)` continues from the interrupt | `load_state(run_id)` → rebuild state → **re-invoke the whole graph from the top** with a `should_skip_intake` flag — `resume_workflow`, `:352` |

Consequence: no durable execution (a mid-run failure replays from the start), hand-maintained
state serialization, the brittle "skip" flags, and no path to LangGraph features (replay/
time-travel, streaming state, subgraphs, parallel branches, built-in HITL helpers).

**What is NOT duplication (legitimately ours, stays):** the admin-console config store, the
operator-facing **Review Queue** (queryable, SLA-timed, escalating, Discord-notified), the
pipeline/audit history, and the deterministic **Supervisor** (business routing logic). LangGraph
gives the *pause/resume primitive*; the human-facing queue and SLA policy are product concerns.

---

## 2. Goals / Non-goals

**Goals**
- LangGraph owns workflow state via a checkpointer; runs are `thread_id`-scoped.
- HITL uses native `interrupt()` + `Command(resume=…)`; delete the manual flags and the
  re-invoke-with-skip-flag resume.
- The **storage backend becomes a pluggable saver** (`SqliteSaver` now; `PostgresSaver` or a
  custom `BaseCheckpointSaver` later) — so the "which database" decision is deferred to a
  one-line swap, not baked in.
- Apply the same pattern to all three graphs (intake / build / production).

**Non-goals**
- No change to the operator experience or to the product's persistence requirements (§3).
- No rewrite of the nodes, the Supervisor, or the agent services — this is a refactor at the
  persistence/HITL seam only.
- Not switching databases in this effort (only making it swappable).

---

## 3. Invariants — requirements that MUST be preserved

The mechanism changes; **these do not.** Any in-scope architecture must keep the same usability
and functional behavior.

### 3a. User model (unchanged)
- Team members (Chuck, Daniel, John, Mike) with **per-user BYO LLM key**; the user selects
  themselves in the console/Flowbot, their key is stored (browser `localStorage` +
  `runtime.ai_runtime.credential_reference` as `RAW_KEY:`), and the **background runner uses the
  logged-in user's single key** (no shared key, no vault injection). This stays exactly as is.
- Per-user chat sessions (`chat_sessions` table) stay.

### 3b. IDs that must persist and stay correlated
The product correlates a ticket across phases by these IDs — all must remain, with the same
meaning:

| ID | Meaning | After refactor |
|---|---|---|
| `ticket_identifier` | ServiceNow incident (e.g. `INC0010088`) — the natural correlation key (`active_workflow_runs` PK) | unchanged |
| `run_id` | one workflow run | **becomes the LangGraph `thread_id`** (1 run = 1 thread) |
| `checkpoint_id` | a HITL pause / review-queue item | unchanged (links the interrupt to the Review Queue row) |
| `jira_issue_id` | issue created by intake; drives build | unchanged |
| `build_run_id` / `production_run_id` | phase run handles | unchanged (each may be its own thread) |

The `active_workflow_runs(ticket_identifier → run_id, checkpoint_id, route_name)` registry stays
as the app-level correlation map; `run_id` simply doubles as the checkpointer `thread_id`.

### 3c. Configs that must persist (unchanged ownership — the admin store)
All of `full_config` (servicenow / jira / github / runner / validation / runtime /
workflow_blueprint / channels / custom_templates / servicenow_close / **langfuse**),
`notification_routes`, `agent_records`, `playbooks`, `workflow_templates`,
`build_workflow_config`, `production_workflow_config`, `watchers`, `workflow_definitions`.
These are product config/registry — **not** workflow state — and stay in the admin SQLite store.

### 3d. Feature / usability parity (must behave identically)
Dashboard, Pipeline timeline, **Review Queue** (approve / modify / reject, PR-review decisions),
SimHITL toggle authority, SLA timers + escalation + auto-reject, Run-offline / Run-live,
Observability (Langfuse/App-Insights), Flowbot authoring, notifications — all unchanged from the
operator's point of view. The refactor is invisible above the persistence seam.

---

## 4. Target architecture

```
ServiceNow incident ──► intake graph (thread_id = run_id)
                          │  compiled WITH checkpointer=SqliteSaver(...)
                          │  state persisted automatically per super-step
                          ▼
                     DoR gate ──not ready──► interrupt({questions, checkpoint_id})
                          │ ready                         │  (graph suspends; state is in the checkpointer)
                          ▼                               ▼
                     Jira issue                    Review Queue row (admin store) references thread_id + checkpoint_id
                                                          │  human answers (console / Discord)
                                                          ▼
                                          graph.invoke(Command(resume=answer),
                                                       config={configurable:{thread_id}})  ──► continues from the interrupt
```

**Persistence split (the heart of the change):**
- **LangGraph checkpointer** owns the *durable workflow state* (the `TicketState`/graph state),
  keyed by `thread_id`. Backend = a `BaseCheckpointSaver` (start with `SqliteSaver`).
- **Admin SQLite store** owns *config + the operator surfaces*: the Review Queue
  (`workflow_stop_events` / `workflow_stop_responses`), audit (`workflow_execution_log`), the
  phase run tables, and the `active_workflow_runs` correlation map — each **referencing**
  `thread_id`/`checkpoint_id` rather than storing the workflow state itself.

---

## 5. Table-by-table disposition

| Table / store | Today | After |
|---|---|---|
| `workflow_state` (custom, `langgraph_orchestrator.py`) | hand-rolled run-state save/load | **REPLACED** by the LangGraph checkpointer (its own saver DB/table) |
| `.hitl_checkpoints/*.json` (disk, `hitl_coordinator`) | disk copy of paused state for recovery | **DROP** (the checkpointer is the source of truth for paused state); keep only what the Review Queue needs |
| `is_interrupted` / `interruption_checkpoint_id` state flags | manual pause signaling | **DELETE** — replaced by `interrupt()` |
| `active_workflow_runs` | ticket→run/checkpoint registry | **KEEP** (`run_id` == `thread_id`) |
| `workflow_stop_events` / `workflow_stop_responses` | Review Queue + decisions | **KEEP** (operator surface; reference `thread_id`) |
| `workflow_execution_log` | audit/pipeline timeline | **KEEP** |
| `build_workflow_runs` / `production_workflow_runs` | phase run snapshots | **KEEP** (consider each as its own thread later) |
| `full_config` + all config/registry tables | product config | **KEEP** unchanged |
| SimHITL bot creds / persistence | Discord bot tokens, channel ids | **OPTIONAL DROP** — if the sim bots are retired, drop their config/persistence; the human Review Queue path is unaffected |

---

## 6. Migration phases (incremental, parity-preserving, merge-each-phase)

Each phase is independently shippable, keeps all tests green, and preserves §3 parity. Follows
the project's one-PR-per-phase, merge-to-main model.

1. **Dependencies & seam.** Pin a LangGraph version that includes the dynamic `interrupt()`
   primitive; add `langgraph-checkpoint-sqlite`. Introduce a `build_checkpointer()` factory
   (returns `SqliteSaver`) so the backend is swappable from day one. No behavior change yet.
2. **Compile with a checkpointer + thread_id (intake graph).** `compile(checkpointer=…)`; pass
   `config={"configurable":{"thread_id": run_id}}` to `ainvoke`. State now persists natively in
   parallel with the existing custom path (belt-and-suspenders). Verify state round-trips.
3. **Native interrupt for HITL (intake).** Replace the not-ready pause with `interrupt(payload)`;
   create/keep the Review Queue row referencing `thread_id` + `checkpoint_id`. Keep the manual
   flags only until phase 4 proves resume.
4. **Native resume (intake).** Replace `resume_workflow`'s load-rebuild-reinvoke-with-skip with
   `graph.invoke(Command(resume=answer), config={thread_id})`. Delete `should_skip_intake` and
   the `is_interrupted`/`interruption_checkpoint_id` flags. Pin parity with an end-to-end test
   (pause → answer → resume from the interrupt, not from the top).
5. **Retire the custom checkpointer.** Remove `SQLiteStateCheckpointer` / `FileStateCheckpointer`
   and the `workflow_state` table + the disk `.hitl_checkpoints` JSON. The checkpointer is now
   the single source of truth for workflow state.
6. **Apply to build + production graphs.** Same pattern (checkpointer + `interrupt()` + resume)
   for `build_workflow_runner` and `production_workflow_runner`.
7. **(Optional) Retire SimHITL bots.** If dropped, remove their creds/persistence and the
   startup wiring; confirm the human Review Queue path is unchanged.

---

## 7. Decisions & open questions (for the implementing session)

- **DB choice is deferred, by design.** Start with `SqliteSaver`. The "which database" decision
  becomes a one-line saver swap (`PostgresSaver` for multi-replica/durable prod, or a custom
  `BaseCheckpointSaver`). Decide the prod backend separately from this refactor.
- **State serialization.** Today `TicketState` is `model_dump()`'d by hand. Confirm the graph
  state (Pydantic `TicketState`) serializes cleanly through the checkpointer; adopt LangGraph's
  serde and drop the manual dump.
- **`thread_id` lifecycle.** One thread per run (`run_id`). Confirm re-runs / bug-fix-intake
  spawned loops get fresh thread_ids and that `active_workflow_runs` still correlates them.
- **Scale-to-zero.** The ACA container is scale-to-zero with ephemeral SQLite; confirm the
  checkpointer DB lives where it must survive (and whether prod wants Postgres for durability) —
  this is the same trade-off that already applies to the admin store.
- **LangGraph version floor.** `requirements.txt` currently pins `langgraph>=0.2.0`; the dynamic
  `interrupt()` primitive needs a later 0.2.x — set an explicit floor.
- **Bots in/out of scope.** Confirm whether SimHITL bots are retained; if not, phase 7 drops
  their persistence (allowed per the requirements).

---

## 8. Acceptance criteria (functional parity checklist)

- A ticket drives intake → DoR → (ready→Jira) / (not-ready→pause) → resume → completion, with
  the **same** operator-visible behavior as today.
- Resume continues **from the interrupt node**, not from the top (no skip flags).
- A mid-run process restart resumes the run from its last checkpoint (new capability, must not
  regress anything).
- Review Queue, Pipeline, Dashboard, Observability, SimHITL toggle, SLA/escalation/auto-reject,
  Run-live all behave identically; the same IDs (§3b) persist and correlate.
- All config (§3c) persists unchanged.
- The custom `workflow_state` table and the manual interrupt flags are gone; the storage backend
  is swappable via the saver factory.

---

## 9. Licensing & cost — staying free and self-hostable

**Requirement: build, test, AND run in production for $0 in LangChain/LangGraph licensing, at a
scale that supports a Fortune-50 workload.** This is achievable because the part of the stack the
plan depends on is MIT-licensed and unmetered — scale comes from *our* infrastructure choices, not
from a license tier.

### What's free vs. what costs

| Component | What it is | License / cost |
|---|---|---|
| **`langgraph` library** | StateGraph, `interrupt()`/`Command`, checkpointers, reducers, subgraphs, retry policies, `astream`, `Store` | **MIT — free, self-hosted, no usage caps, no key required.** Covers 100% of this plan (state, HITL, streaming, retries, queue-as-interrupted-threads). |
| **Checkpointers** (`langgraph-checkpoint-sqlite` / `-postgres`) | Durable state persistence | **OSS — free.** We host the SQLite/Postgres. |
| **LangGraph Server / Platform** | Managed run server (Runs/Threads/Cron/webhooks APIs), Studio | **Has cost.** A free "self-hosted lite" tier exists but is usage-capped and needs a LangSmith key; production self-host / cloud is paid/enterprise. **Not used** — we keep our own runner. |
| **LangSmith** | Hosted tracing / evals / dashboards | **Freemium.** Free dev tier (capped); paid beyond; self-hosted is enterprise. Not required. |
| **Langfuse** (our current observability) | Tracing / dashboards | **OSS, self-hostable — free.** Already in use; keep it. |

### The "free at Fortune-50 scale" stack

```
OSS langgraph (MIT)
  + Postgres checkpointer (we host the Postgres)           ← durability + concurrency at scale
  + our own runner / API workers (scaled horizontally)     ← already built; no license
  + Langfuse, self-hosted (OSS)                            ← observability, already chosen
```

LangGraph the library imposes **no node limit, no throughput tier, no license check** — scale is an
infra decision (Postgres checkpointer + more workers + optionally our own queue). The paid tiers buy
*convenience* (a managed run server, the Studio UI, hosted tracing), never capability or scale.

### Rules to stay free and unlocked
- **Do not adopt LangGraph Server/Platform for the runner** — it's the only piece with caps/licensing
  and we already self-host an equivalent. Treat it as an optional future convenience with its own cost
  decision (separate ADR).
- **Code against the library APIs** (`interrupt`, `Command`, checkpointer interfaces), never
  Platform-only endpoints, so anything can be self-hosted and there's no lock-in.
- **Keep Langfuse self-hosted** rather than LangSmith, to avoid the one recurring SaaS cost.

### Costs that are real (and unrelated to LangGraph licensing)
- **LLM API tokens** (Anthropic/OpenAI) — the actual ongoing spend; already handled by per-user BYO keys.
- **Infra** — Postgres + container compute; the cloud bill, scales with load, no licensing.

> Caveat: commercial-tier terms (Server self-host caps, LangSmith free limits) change over time and are
> past the author's knowledge cutoff — verify the current LangChain pricing page before relying on any
> specific number. The load-bearing fact this plan depends on — the **library is MIT and unmetered** — is
> stable.

### Where paid services *could* enhance the experience (optional, not required)
For completeness, the upgrade path if the team ever wants managed convenience over self-hosting:
- **Managed run server (LangGraph Platform/Server)** → hosted HITL run-queue, Runs/Threads APIs,
  webhooks, replay/time-travel, HA durability — could replace the custom runner + queue index.
- **LangSmith** → hosted trace timelines, eval/regression suites for agent quality, prompt management.
- **Langfuse Cloud / LLM-gateway / enterprise model plans** → managed hosting, higher rate limits, SLAs,
  zero-retention guarantees.

These are surfaced per-page in the in-app **Architecture** overview (a "Paid upgrades (optional)" line),
so an operator can see the enhancement path without it implying anything is required.

---

## 10. Deliberately out of scope — and why (doesn't simplify)

"Full leverage of the framework" means **let LangGraph own the code we shouldn't be writing**
(workflow state, HITL pause/resume, retries) — **not** "use every LangGraph feature." The pivot's
value is concentrated in one seam; several framework features would *add* complexity, cost, or
coupling at our scale and under the free/self-hosted constraint (§9). They are listed here so a
future session (or reviewer) does not pull them in "because they're native" and quietly
re-complicate the system.

### In scope (genuinely removes code)
- **Checkpointer + `interrupt()`/`Command(resume)`** — deletes the custom `SQLiteStateCheckpointer`,
  the manual `is_interrupted` flags, the disk JSON, and the skip-flag resume. (§4–§6)
- **Per-node `RetryPolicy` + durable resume** — replaces hand-rolled retry loops; a crash resumes
  from the last step. (Phase 1/4)

### Partial — only where it actually pays
- **Queue → interrupted threads.** The paused *state* leaves the queue table (the checkpointer owns
  it), but the DB does **not** disappear on the library-only/free path: there is no first-class
  "list interrupted threads by status" without LangGraph Server. We keep a **thin overlay/index**
  (SLA, escalation, audit, keyed by `thread_id`). It shrinks; it does not vanish. Do not try to
  delete it. ("No DB for the queue" only fully holds if you adopt and operate LangGraph Server.)
- **State reducers** — only where there is real accumulation (e.g. `po_responses`, gap questions
  across rounds). Adding reducers to state we replace wholesale is ceremony. Surgical, or skip.

### Out of scope — does NOT simplify under our constraints
| Item | Why it adds complexity / cost / coupling instead of removing it |
|---|---|
| **LangGraph Server/Platform to replace the runner** | *Looks* like the biggest win (delete `continuous_live_runner`) but **moves complexity to infra** (managed server + Postgres + a deployment-topology change) **and adds licensing/caps**. We already self-host a working, free runner. Revisit only via a separate ADR, never as part of this refactor. |
| **Streaming (`astream`) instead of polling** | A *feature*, not a simplification. Polling is `setInterval + GET`; streaming adds SSE/websocket plumbing, reconnects, backpressure. For an operator watching a few runs, polling is simpler and sufficient. Add only if the UX genuinely demands live updates. |
| **Subgraphs to merge intake / build / production** | Three independent graphs + explicit hand-off are easy to reason about and deploy separately. Composing them couples the phases and adds state-mapping complexity. Only if atomic shared state across phases is ever required (it is not today). |
| **Rewriting the Supervisor to `Command(goto)`** | Lateral move. The deterministic Supervisor + conditional edges is clear and **test-pinned to parity**; rewriting risks that parity for no code reduction. The routing *logic* is legitimately ours — keep it. |
| **LangSmith instead of Langfuse** | A SaaS swap *with cost*; we deliberately run self-hosted Langfuse (free). Not a simplification. |
| **LangGraph `Store` for config / user data** | The admin store is a deliberate relational store with migrations + an API. Moving config into the framework's KV Store loses that structure — lateral at best. |

### The rule of thumb
Adopt a LangGraph capability only when it **deletes code we shouldn't own** (state, HITL, retries).
If it instead trades our-code-complexity for **infra-complexity, cost, or coupling**, it is out of
scope — more LangGraph is not automatically simpler.
