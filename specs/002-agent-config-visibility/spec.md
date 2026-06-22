# Feature Specification: Full Agent Configurability & Visibility

**Feature Branch**: `feature/point-to-any-repo` *(no dedicated branch created — see Completion notes)*
**Spec Directory**: `specs/002-agent-config-visibility`
**Created**: 2026-06-22
**Status**: Draft (clarifications resolved 2026-06-22)
**Input**: User description: "I need to ensure that every agent or node within the agents tab has full end to end configurability and visibility. For example the DoR validator agent shows me the prompt and the raw code but it references criteria that is not currently visible anywhere in the UI — make sure that all details are fully surfacable and modifiable from the UI."

## Summary

The Agents tab in the admin console is meant to be the single place an operator can understand and shape what each agent/node does. Today it falls short: for any given agent it shows the name, kind, description, a (read-only) system prompt, and lets the operator edit only the model and connectors. But the parameters that **actually determine an agent's behavior at run time** — the criteria it judges against, the keyword lists it scans for, the constraint rules that make it pass or fail a ticket, the thresholds it uses, the question templates it fills in, and in some cases a *second* prompt stored separately from the one shown — are either invisible or appear only as unlabeled raw JSON. The operator's worked example is the Definition-of-Ready (DoR) validator: the UI shows its prompt and its raw record, yet the validator "references criteria that is not currently visible anywhere in the UI."

This feature closes that gap for **every** agent in the tab. The goal is a simple, enforceable rule: **no behavior-driving setting of any agent may exist only in source code or as raw JSON — every such setting must be visible, clearly labeled, and modifiable from the UI, and a change made there must take effect on subsequent runs.** The DoR validator is the proof case, but the requirement is general and must hold for current agents and any agent added later.

## User Scenarios & Testing *(mandatory)*

### User Story 1 — An operator sees the *complete*, real configuration of an agent (Priority: P1)

An operator opens the DoR validator in the Agents tab and can see, in plain labeled controls, every criterion and setting the validator actually uses to make its decision — not just its prompt and a JSON blob.

**Why this priority**: This is the heart of the request. The operator currently cannot tell what the validator checks for, so they cannot trust, audit, or reason about its decisions. Visibility alone — even before editing — is independently valuable.

**Independent Test**: Open the DoR validator in the Agents tab and confirm that every parameter that influences its outcome (its decision criteria, keyword lists, constraint rules, thresholds, any prompt(s) it uses, and its guardrails) is shown as a labeled, human-readable field — with nothing that drives behavior left to raw JSON or hidden entirely. Cross-check against the running validator's actual inputs to confirm nothing is missing.

**Acceptance Scenarios**:

1. **Given** the DoR validator, **When** the operator views it in the Agents tab, **Then** the criteria it evaluates (e.g. the constraint rules and keyword lists that decide pass/fail) are displayed as labeled fields, not only inside raw JSON.
2. **Given** an agent whose behavior depends on configuration stored separately from its agent record, **When** the operator views that agent, **Then** that separately-stored configuration is presented together with the agent as one complete picture, so the operator does not have to know where in the system it physically lives.
3. **Given** any agent in the tab, **When** the operator views it, **Then** the UI presents the full set of behavior-driving parameters for that agent, and a reviewer comparing the screen to the running configuration finds no behavior-driving parameter that is missing from the screen.

### User Story 2 — An operator edits an agent's behavior and the change takes effect (Priority: P1)

An operator changes a DoR validator criterion (for example, adjusts a constraint rule, a keyword list, or a threshold) directly in the Agents tab, saves, and the next run honors the change.

**Why this priority**: "Configurability" is the second half of the request. Visibility without the ability to change anything would leave the operator able to read but not steer the system. This is what turns the tab from a viewer into a control surface.

**Independent Test**: Edit a DoR validator criterion in the UI, save, trigger a validation, and confirm the outcome reflects the edited criterion rather than the previous value — then revert and confirm the original behavior returns.

**Acceptance Scenarios**:

1. **Given** a behavior-driving parameter shown for an agent, **When** the operator edits it and saves, **Then** the change is persisted and applied to subsequent runs of that agent.
2. **Given** an edit that would make an agent's configuration invalid or unusable, **When** the operator attempts to save, **Then** the system refuses the save with a clear, specific message and leaves the prior working configuration intact.
3. **Given** a parameter the operator has changed from its default, **When** the operator views it later, **Then** the UI indicates it has been overridden and offers a way to restore the default.

### User Story 3 — Coverage holds for every agent, now and later (Priority: P2)

An operator can open any agent in the tab — intake normalizer, DoR validator, gap-analysis questioner, Jira author, the watchers (ServiceNow poller, GitHub PR watcher, Discord listener), and any future or custom agent — and find the same completeness: all behavior-driving settings surfaced and editable, with nothing silently omitted.

**Why this priority**: The request is explicitly "every agent or node," not just the validator. A fix that only covers today's validator would re-create the same blind spot the next time an agent is added. The completeness guarantee is what makes the feature durable.

**Independent Test**: For each agent in the tab, confirm its full behavior-driving configuration is surfaced and editable; then add (or simulate) a new agent that declares a new kind of setting and confirm that setting is surfaced too, without a hidden gap.

**Acceptance Scenarios**:

1. **Given** the full list of agents in the tab, **When** the operator opens each, **Then** every one presents its complete behavior-driving configuration with no agent showing only partial controls.
2. **Given** a newly introduced agent with a configuration parameter not present on any existing agent, **When** the operator opens it, **Then** that parameter is surfaced as a labeled control rather than being absent or buried in raw JSON.
3. **Given** an agent whose identity is intentionally not operator-editable, **When** the operator views it, **Then** the read-only nature is clearly labeled (and the value is still fully visible), so "can't edit" is an explicit, understood state rather than a missing field.

### User Story 4 — The assistant changes configuration and the UI reflects it instantly (Priority: P2)

The operator asks the assistant to change any agent's configuration (a criterion, a prompt, a threshold). The assistant makes the change, and it appears in the Agents tab immediately and identically to a change the operator made by hand — and the UI makes clear that asking the assistant is an available, first-class way to configure any agent.

**Why this priority**: The console is AI-first: the assistant is a primary way work gets done. If operators can hand-edit but the assistant cannot — or if assistant changes do not show up the same way — the system has two divergent control paths and the operator loses trust in what the screen shows. Parity between operator-edits and assistant-edits is what keeps the UI a single, trustworthy source of truth.

**Independent Test**: Ask the assistant to change a specific agent setting; without reloading from a different source, confirm the Agents tab now shows the new value exactly as if the operator had typed it, and that the runtime honors it on the next run. Confirm the UI advertises the assistant as a way to make such changes.

**Acceptance Scenarios**:

1. **Given** any behavior-driving parameter of any agent, **When** the operator asks the assistant to change it, **Then** the change is applied to the same configuration an operator edit would target, and becomes visible in the UI immediately and identically to an operator-made change.
2. **Given** the assistant has changed a parameter, **When** the operator views it, **Then** it is indistinguishable in the UI from an operator-made change of the same value (same override indication, same effect on runs).
3. **Given** the Agents tab, **When** the operator looks for ways to change configuration, **Then** the UI clearly communicates that the assistant can update any configuration in the solution, not only the operator's hand-edits.

### Edge Cases

- A parameter exists in the data but has no human-friendly label or description — it must still be surfaced with at least its identifier and current value, never silently dropped, and flagged as needing a label.
- The same logical setting is stored in two places (e.g. a global default and a per-workflow override) — the UI must make clear which one is in effect and which the operator is editing, so a change does not appear to "not take" because it was applied at the wrong layer.
- An operator saves an empty or whitespace-only value for a required parameter (e.g. clears all keywords or empties a prompt) — the system must either reject it or treat it as an explicit, confirmed choice, never silently fall back to a hidden default that contradicts the displayed value.
- A prompt or criteria field contains a stored sentinel/placeholder (rather than a real value) — the UI must not display the sentinel as if it were the real configured value, and must round-trip edits without corrupting the stored value (consistent with existing masked-secret/sentinel handling).
- A configuration change is made while a run is in progress — the in-progress run's behavior must be well-defined (either it uses the configuration captured at its start or it picks up the change), and which one must be predictable and stated.
- A field that is genuinely free-form/advanced (no safe structured editor exists yet) — it may be shown as raw/advanced, but must be explicitly marked as such, not left as the default presentation for parameters that deserve a real control.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: For every agent/node in the Agents tab, the UI MUST display all configuration that influences that agent's runtime behavior — including but not limited to: any prompt(s) it uses, its model, its connectors, its decision criteria, keyword/term lists, constraint rules, numeric thresholds and limits, question/output templates, and its operational guardrails/rails.
- **FR-002**: No behavior-driving setting of any agent MAY be reachable only by reading source code or only as unlabeled raw JSON. Every such setting MUST have a labeled, human-readable UI surface. (Raw JSON MAY remain available as a supplementary view, but MUST NOT be the *only* surface for a behavior-driving setting.)
- **FR-003**: Where an agent's behavior depends on configuration that is physically stored apart from its agent record (for example, validation keyword/criteria configuration or per-workflow rule sets), the UI MUST present that configuration together with the owning agent as one coherent picture, so the operator does not need to know where the setting lives to find it.
- **FR-004**: The DoR validator MUST surface, as labeled controls, the specific criteria it references today — the constraint rules that decide pass/fail, the keyword lists it scans, the thresholds it applies, and the prompt(s) it uses — such that the operator can see exactly what the validator judges a ticket against.
- **FR-005**: The operator MUST be able to edit the behavior-driving parameters surfaced in FR-001, and a saved edit MUST be persisted and take effect on subsequent runs of that agent.
- **FR-006**: The system MUST validate edits before saving and MUST refuse a save that would leave an agent's configuration invalid or unusable, returning a clear, specific message and preserving the prior working configuration.
- **FR-007**: For each editable parameter, the UI MUST indicate whether the current value is the default or has been overridden, and MUST provide a way to restore the default.
- **FR-008**: Prompts and behavior-driving criteria (keyword lists, constraint rules, thresholds, templates) MUST be operator-editable from the UI. Pure agent *identity* (name, kind) MAY remain read-only, but when it is, it MUST still be fully visible and clearly labeled as read-only, so the absence of an edit control is an explicit, understood state rather than a hidden or missing field. *(Resolves Clarification Q1.)*
- **FR-008a**: The assistant MUST be able to change any configuration that an operator can change, targeting the same underlying configuration as an operator edit. A change made by the assistant MUST become visible in the UI immediately and MUST be indistinguishable from the same change made by the operator (same value, same override indication, same effect on runs) — there is one source of truth, edited by two equally-first-class paths.
- **FR-008b**: The Agents tab MUST clearly communicate to the operator that the assistant is an available, first-class way to view and change any agent's configuration, not only direct hand-editing.
- **FR-009**: Coverage MUST be complete across all agents currently in the tab (intake normalizer, DoR validator, gap-analysis questioner, Jira author, ServiceNow poller, GitHub PR watcher, Discord HITL listener) and MUST extend to custom agents.
- **FR-010**: The surfacing mechanism MUST be generic and self-maintaining: each agent declares the configuration it exposes, and the UI renders that declaration automatically. When a new agent or a new kind of configuration parameter is introduced, it MUST be surfaced through the same mechanism with no per-agent hand-wiring that could silently omit a field. *(Resolves Clarification Q3 — schema-driven.)*
- **FR-011**: When the same logical setting exists at more than one layer (e.g. a global default and a per-workflow override), the UI MUST surface both, MUST make clear which layer is actually in effect for that agent, and MUST direct the operator's edit to the layer the runtime uses — so a saved change cannot appear to "not take" because it was applied to a layer that is not in effect. *(Resolves Clarification Q2 — edit whichever layer is in effect.)*
- **FR-012**: The behavior of an in-progress run with respect to a configuration change made mid-run MUST be well-defined and stated (either the run uses the configuration captured at its start, or it adopts the change), and MUST NOT be left ambiguous.
- **FR-013**: Editing must preserve secret/sentinel handling: any field that uses a stored placeholder/sentinel (e.g. for secrets or "value stored" markers) MUST round-trip without corrupting the stored value and MUST NOT display the sentinel as if it were a real configured value (consistent with the project's zero-knowledge secret handling).
- **FR-014**: A configuration change MUST be attributable and consistent with the existing configuration persistence model, so that what the operator sees in the UI is the same configuration the runtime actually uses (single source of truth — no drift between displayed and effective configuration).

### Key Entities

- **Agent / Node**: An item shown in the Agents tab (watcher or worker) with an identity (name, kind, description), the prompt(s) it uses, and a set of behavior-driving parameters. The unit the operator inspects and configures.
- **Behavior-Driving Parameter**: Any setting that changes what an agent does at run time — a criterion, keyword list, constraint rule, threshold, template, prompt, model, connector, or guardrail. The thing this feature guarantees is visible and (where allowed) editable.
- **Agent Configuration Surface**: The complete, consolidated view of an agent's parameters as presented in the UI — gathering settings that may be stored in multiple places into one coherent picture for that agent.
- **Default vs. Override**: For each parameter, the distinction between its shipped default and an operator-set value, plus the ability to restore the default.
- **Criteria / Rule Set** (validator-specific instance): The constraint rules, keyword lists, thresholds, and prompt(s) that the DoR validator (and similar judging agents) evaluate a ticket against — the concrete "criteria not currently visible" the request calls out.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An operator, without reading any source code, can correctly state every criterion the DoR validator uses to pass or fail a ticket, by reading the Agents tab alone.
- **SC-002**: For 100% of agents in the tab, an independent reviewer comparing the agent's UI surface against its actual effective runtime configuration finds zero behavior-driving parameters that are missing from the UI.
- **SC-003**: An operator can change a DoR validator criterion in the UI and observe the next validation run honor the change, end-to-end, in under 2 minutes and with no code change or redeploy.
- **SC-004**: 100% of behavior-driving parameters that are editable in the UI, when changed and saved, are reflected in the runtime's effective configuration with no divergence between what the UI shows and what the runtime uses.
- **SC-005**: 100% of attempts to save an invalid configuration are rejected with a specific message and leave the previously working configuration intact.
- **SC-006**: When a new agent or new configuration parameter is introduced, it appears in the UI surface with no additional per-agent UI work required to make it visible (verified by introducing a test agent/parameter).
- **SC-007**: Every parameter shown is unambiguously marked as editable or read-only and as default or overridden, with no parameter left in an unexplained state.
- **SC-008**: A configuration change made by the assistant is reflected in the Agents tab immediately and is indistinguishable from the same change made by the operator in 100% of cases (same displayed value, same override indication, same runtime effect).

## Assumptions

- **"Agents tab" = the Agent Builder page** (`/agents`) in the admin console, which today lists watcher and worker agents and lets the operator edit only model + connectors. This feature extends that page (or its per-agent detail) rather than introducing a separate tool.
- **The problem is general, the validator is the example** — the request's intent is a completeness guarantee across all agents, using the DoR validator's hidden criteria as the canonical failing case.
- **Behavior-driving config currently lives in several places** — in the agent record (prompt, model, connectors, guardrails), and *separately* in dedicated configuration (validation keyword/criteria config, per-workflow rule sets containing constraint rules and gap-question templates). The feature must reconcile these into one per-agent picture (FR-003).
- **Single source of truth is required** — the UI must edit the same configuration the runtime reads; the project has previously been bitten by split sources of truth (e.g. an env flag vs a console toggle), and this feature must not re-introduce that class of bug.
- **Sentinel/secret handling is reused** — existing placeholder/sentinel conventions for secrets and "value stored" markers are honored rather than reinvented (Constitution Article IX, zero-knowledge secrets).
- **Framework-first** — surfacing extends the existing agent/config model and admin API rather than building a parallel configuration system (Constitution Article VII).
- **Clarifications resolved (2026-06-22)** — (Q1) prompts and criteria are operator-editable while pure *identity* (name/kind) may stay read-only and labeled, AND the assistant is a co-equal editing path whose changes appear in the UI immediately and identically to operator edits (FR-008/008a/008b); (Q2) the UI edits the layer the runtime actually uses for a given agent, surfacing both the global default and the per-workflow override where both exist (FR-011); (Q3) a generic, schema-driven surfacing mechanism so coverage is self-maintaining (FR-010).

## Dependencies

- The existing agent registry/record model and its persistence (the source of name, kind, description, prompt, model, connectors, guardrails).
- The existing separately-stored configuration for validation criteria/keywords and per-workflow rule sets, including any API already exposing them.
- The existing admin API and configuration persistence layer that the UI reads from and writes to, including its column-per-section storage (so newly surfaced fields are actually persisted, not silently dropped).
- Existing secret/sentinel handling conventions used elsewhere in the console.

## Out of Scope

- Changing *what* any agent fundamentally does (its purpose or pipeline position); this feature surfaces and lets operators tune existing behavior, it does not add new agent capabilities.
- Introducing a new authentication/identity/role-permission model for who may edit configuration (existing access model is assumed; finer-grained edit permissions could layer on later).
- A full versioning/audit-history UI for every configuration change beyond the default-vs-override indication and restore-to-default (a richer change log could be a later enhancement).
- *Editing* per-workflow rule-set overrides from the Agents tab — for this feature, when a per-workflow rule set is in effect it is surfaced **read-only** with a pointer to the Workflow editor (FR-011); making it editable in-place is deferred. The editable layers are shipped default, global, and per-agent override.
- Authoring entirely new agents from scratch as a primary goal (custom-agent creation already exists and is gated); the focus here is full visibility + configurability of agents that exist.
- Replacing the assistant-authored ("AI-first") authoring model — this feature complements it: operators gain direct hand-editing of prompts/criteria AND the assistant remains a co-equal editing path (FR-008a). Neither path is removed.
