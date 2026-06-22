# Plan: Composable Action ↔ Connector Workflow Builder

## Context

The Workflow Builder today is a **fixed, single-instance pipeline**: each step is a connector-baked type (`jira_create`, `servicenow_writeback`), every type appears at most once, and the order is constrained. The earlier "connector + trigger + registry" work (PRs #57–#59) made the architecture *internally* connector/action-shaped but did **not** change what an operator can compose — so the builder still can't express "Create → Jira" *and* "Create → GitHub" in one flow, or two Writebacks.

**Target (agreed with the user):** an **opinionated palette, freely composed**. We provide a fixed set of step types — not the wild west — but within them you compose freely:

- **Spine (fixed, single-instance):** Intake → Validation → optional Gap Analysis / HITL Pause. *Validation stays single — no multi-validation / mid-flow branching in this scope.*
- **Action steps (generic, repeatable, reorderable):** `Create` / `Writeback` / `Close`, each **bound to a connector** (Jira / GitHub / ServiceNow), added as many times as you want, in any order.
- **GitHub becomes writable** (today it's read-only PR polling). Scope is a concrete set: **create issue, comment, add labels, close issue.** PR/branch creation is explicitly OUT (that's the coding agent's job, not intake orchestration).

Authors are **non-technical**, so the builder stays guided (pick action → pick connector → configure); no data-mapping/expression language. Actions operate on the **shared `TicketState`**, which is what keeps this composable-but-bounded rather than a generic node graph.

## What exists today (reuse, don't rebuild)

- **Step catalog** `workflow-poc/workflow_step_catalog.py` — `WorkflowStepDescriptor` + `STEP_CATALOG`. Steps are connector-baked + single-instance. This is the thing we generalize.
- **Orchestrator** `workflow-poc/langgraph_orchestrator.py` — `_create_compiled_workflow_graph` builds a LangGraph from the blueprint; conditional routing after validation (ready → completion steps; not-ready → gap/HITL). `_run_*_phase` methods are the executors.
- **Blueprint** `WorkflowBlueprintConfig` (admin_console_models.py) — `pipeline_steps` + `ready_path_steps` + `not_ready_path_steps`; strict validation in `admin_console_api._validate_workflow_blueprint_payload`.
- **Connectors** (`integration_adapters.py`): `JiraIntegrationAdapter` (create/get/transition), `ServiceNowRecordClientProtocol` (fetch/patch/comment), REST/MCP factory. **GitHub** = `github_integration.GithubPrPoller` (read-only).
- **Persistence** `admin_console_store.py` — column-per-section. ⚠️ **GOTCHA:** new config fields are silently dropped unless a column is added (bit `custom_templates` + `servicenow_close`; see reference memory). Action instances live in the blueprint → they ride `workflow_blueprint_json` (already persisted), so no new column *if* we keep them inside `WorkflowBlueprintConfig`.
- **Frontend** `admin-console-ui/src/config/optionalStepCatalog.tsx` + `pages/WorkflowEditor.tsx` — single-instance add/remove/reorder, connector-grouped "Add optional steps".
- **GitHub App creds** already in the Forge vault: App ID, private key, installation id → can mint installation tokens for write.
- **Existing close logic** (`close_loop_trigger.py`, `ServiceNowCloseConfig`) — the SNow close action already exists and sets state+close_code+close_notes; fold it into the generic `Close` action.

## Core design

### 1. Action instances, not step types (the central change)

A pipeline entry becomes either a **spine step** (fixed id: `intake`/`validation`/`gap_analysis`/`hitl_pause`) or an **action instance**:

```
ActionStep { instance_id, action_kind: "create"|"writeback"|"close",
             connector: "jira"|"github"|"servicenow", config: {...} }
```

`WorkflowBlueprintConfig` gains an ordered `action_steps: list[ActionStep]` that runs after a passing Validation (the "ready" path becomes this ordered list). Spine steps stay typed. Keep `from_dict` **back-compat migration**: existing `jira_create` → `ActionStep(create, jira)`, `servicenow_writeback` → `ActionStep(writeback, servicenow)`, `servicenow_close` → `ActionStep(close, servicenow)`.

### 2. Connector × Action adapter protocol

```
class ConnectorActionAdapter(Protocol):
    def create(self, ticket_state, config) -> ActionResult: ...
    def writeback(self, ticket_state, config) -> ActionResult: ...
    def close(self, ticket_state, config) -> ActionResult: ...
```

| Connector | create | writeback | close |
|---|---|---|---|
| **Jira** | create issue (reuse JiraIssueCreator) | comment / field update | transition to Done/Closed |
| **ServiceNow** | (skip initially — tickets originate here) | patch + comment (reuse) | state+close_code+close_notes (reuse close_loop) |
| **GitHub** | create issue (NEW) | comment / add labels (NEW) | close issue (NEW) |

Each `(connector, action)` resolves to one adapter method. Unsupported pairs (e.g. SNow create) are simply not offered in the palette.

### 3. Execution semantics (the careful part — keep it simple)

- Spine unchanged: intake → validation → **branch** (ready/not-ready). Not-ready → gap → HITL (unchanged).
- Ready path = run `action_steps` **sequentially in order** on the shared `TicketState`.
- **Cross-action data flow via shared state, no expression language:** `TicketState` gains a small `created_refs: dict[connector → key/url]`. A `Create` writes its result there; a `Writeback`/`Close` reads the ref for its connector. This is how "Writeback → Jira" finds the issue the earlier "Create → Jira" made — without arbitrary node wiring.
- Orchestrator: replace the fixed ready-path nodes with one generic "run action steps" node (or a small dynamically-built linear sub-graph) that iterates `action_steps`, resolving each via the adapter protocol. Reuses the registry idea.

### 4. GitHub write connector (net-new)

New `github_write_client.py`: GitHub App auth (App ID + private key + installation id → short-lived installation token), methods `create_issue`, `comment_issue`, `add_labels`, `close_issue`. Wire a `GitHubActionAdapter` into the adapter layer. Config model `GitHubConnectionConfig` (repo, app creds reference) + UI connection fields.

### 5. Validation rules (relax + keep)

- **Relax:** action steps may repeat and reorder freely.
- **Keep:** intake@0, single validation@1, gap-before-hitl when not-ready enabled.
- **Add (soft):** warn if a `writeback`/`close` for a connector has no preceding `create` for that connector (dependency hint, not a hard block — the operator may writeback to the originating SNow ticket).

### 6. UI (guided, non-technical)

- Spine cards (Intake, Validation, optional Gap/HITL) stay.
- New **"Add action"** flow: pick **Action** (Create/Writeback/Close) → pick **Connector** (Jira/GitHub/ServiceNow, filtered to supported pairs) → the card renders that action's config (reuse existing Jira field-config / SNow close-config patterns; add a GitHub config card).
- Action cards are **repeatable + reorderable** (existing up/down/remove); card title reads e.g. "Create → Jira", "Writeback → ServiceNow".
- `WorkflowDiagramPreview` updated to render the action list in order.

## Phasing (for the new session)

1. **Backend model + execution (Opus):** ActionStep model + blueprint change + back-compat migration; `ConnectorActionAdapter` protocol; orchestrator runs ordered action steps on shared `TicketState` (+ `created_refs`); relax/keep validation; persistence (stays in `workflow_blueprint_json` — verify round-trip per the store gotcha). Wire **Jira + ServiceNow** adapters from existing code. Unit + in-process e2e green; **zero behavior change** for migrated default workflow.
2. **GitHub write connector:** App-auth client + create/comment/label/close; `GitHubActionAdapter`; `GitHubConnectionConfig` + persistence column (per gotcha) + connection test. Live-verify against a real repo (create issue → comment → close).
3. **Frontend builder:** action↔connector "Add action" flow, repeatable/reorder cards, per-action config (incl. GitHub), diagram preview. tsc + vitest green.
4. **Live E2E:** build a flow with **two Creates (Jira + GitHub) + a Writeback**, run a real ServiceNow ticket through, confirm both systems get written. Playwright drives the builder UI; vault-injected creds for the live run. (Honor verify-before-claiming: real run, not just tests.)

Each phase = its own feature branch + PR (squash to main), deploy local + ACA, verify before the next.

## Open decisions to confirm at build time

- `created_refs` shape: last-write-wins per connector vs. keep a list (start: last-write-wins per connector — simplest that satisfies the common case).
- Include ServiceNow `create`? Default: **skip** (tickets originate in SNow); easy to add later.
- GitHub "Create" target = **issue** only (not PR). Confirmed in scope discussion.
- Migration: one-time `from_dict` translation of existing saved workflows + custom templates whose snapshots contain `jira_create`/`servicenow_writeback`/`servicenow_close`.

## Verification standard

Real, end-to-end, live — passing unit tests are necessary but not sufficient (see the store-gotcha lesson where unit tests bypassed persistence). Every phase ends with a live run and (where UI) a Playwright drive.
