---
description: "Task list for Full Agent Configurability & Visibility"
---

# Tasks: Full Agent Configurability & Visibility

**Input**: Design documents from `specs/002-agent-config-visibility/`

**Prerequisites**: plan.md ✅, spec.md ✅, research.md ✅, data-model.md ✅, contracts/agent-config-api.md ✅

**Tests**: INCLUDED. Constitution Article V mandates Red→Green→Refactor with three-layer separation (unit mocked <10ms; integration on the real SQLite store). Test tasks precede their implementation and must fail first.

**Organization**: Grouped by the four user stories in spec.md — US1 (visibility, P1), US2 (editing, P1), US3 (coverage/self-maintaining, P2), US4 (assistant parity, P2).

## Format: `[ID] [P?] [Story] Description`

- **[P]**: parallelizable (different files, no dependency on an incomplete task)
- **[Story]**: US1 / US2 / US3 / US4 (Setup, Foundational, Polish carry no story label)

## Path Conventions

Web app: backend `workflow-poc/`, frontend `admin-console-ui/src/`.

---

## Phase 1: Setup

**Purpose**: Branch and test scaffolding.

- [X] T001 Create branch `feature/agent-config-visibility` from `main` (Article III; current branch carries unrelated feature 001).
- [X] T002 [P] Add empty pytest module `workflow-poc/test_agent_config_schema.py` with imports and a skipped placeholder, so subsequent test tasks have a home.
- [ ] T003 [P] Add Vitest spec stub `admin-console-ui/src/components/AgentConfigForm.test.tsx` with a render placeholder.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The shared config-schema core that every user story builds on — schema model, override store, effective-config resolver, extended validation config, DTOs, and frontend types.

**⚠️ CRITICAL**: No user-story work begins until this phase is complete.

- [X] T004 Create `workflow-poc/agent_config_schema.py` defining `AgentConfigField`, `AgentConfigGroup`, `AgentConfigSchema`, `EffectiveAgentConfig` dataclasses and the field-type enum (`text|textarea|prompt|number|boolean|string_list|enum|rule_list|template_list|secret`) per data-model.md, with `to_dict`/`from_dict` and a one-line Framework-First justification comment.
- [X] T005 Extend `ValidationKeywordConfig` in `workflow-poc/admin_console_models.py` with `constraint_rules: list`, `gap_question_templates: list`, and `acceptance_structure_tokens: list`, defaulting to today's `validator_logic` constants; update its `to_dict`/`from_dict` (tolerate missing keys for old stores).
- [X] T006 Add the `agent_config_overrides` table (PK `agent_id`, `values_json`, `updated_at`) plus `upsert_agent_config_override`, `get_agent_config_override`, `delete_agent_config_override_keys`, and `list…` methods in `workflow-poc/admin_console_store.py` — JSON-blob valued, created in the same `CREATE TABLE IF NOT EXISTS` block style; seeding must NOT touch this table (D3).
- [X] T007 Implement the effective-config resolver in `workflow-poc/agent_config_schema.py`: given an `agent_id`, merge the **editable** layers **shipped default → global `ValidationKeywordConfig` → per-agent override** (highest wins; precedence per research D2/D3) and return `EffectiveAgentConfig` (values + provenance `default`/`global`/`override`). Separately, when a per-workflow `WorkflowRuleSetDefinition` is in effect for a field, populate `workflow_in_effect` (read-only, `{workflow_id, value}`) WITHOUT folding it into the editable merge (FR-011). Pure function over injected config + override + optional workflow rule set (unit-testable, mocked).
- [X] T008 [P] Add Pydantic DTOs `AgentConfigFieldResponse`, `AgentConfigGroupResponse`, `AgentConfigSchemaResponse`, `AgentConfigUpdateRequest`, `AgentConfigResetRequest` in `workflow-poc/admin_console_api_models.py` per contracts/agent-config-api.md.
- [X] T009 [P] Add TypeScript types `AgentConfigField`, `AgentConfigGroup`, `AgentConfigSchema`, `AgentConfigFieldType` to `admin-console-ui/src/types.ts` mirroring the DTOs.
- [X] T010 Unit-test the resolver in `workflow-poc/test_agent_config_schema.py`: default-only, global-override, and per-agent-override cases each yield the right value AND the right `source` provenance (write first; make T007 green).

**Checkpoint**: schema model, store, resolver, DTOs, and FE types exist and resolver tests pass.

---

## Phase 3: User Story 1 — Operator sees the complete config of an agent (Priority: P1) 🎯 MVP

**Goal**: Every behavior-driving parameter of an agent (the validator as proof) is visible as labeled controls, including the previously-hidden constraint rules.

**Independent Test**: Open the DoR validator in the Agents tab; confirm prompt, keyword lists, thresholds, and constraint rules all render as labeled fields with nothing behavior-driving left to raw JSON.

### Tests for User Story 1 (write first, must fail)

- [X] T011 [P] [US1] Contract test in `workflow-poc/test_admin_console_api.py`: `GET /api/agents/worker_validator/config-schema` returns 200 with a `rule_list` field `constraint_rules` whose default is non-empty (proves the hidden criteria are surfaced); 404 for an unknown agent.
- [X] T012 [P] [US1] Unit test in `workflow-poc/test_agent_config_schema.py`: the validator's declared schema groups include prompt, criteria (keyword lists + constraint_rules), and thresholds, and marks `name`/`kind` `editable: false`.

### Implementation for User Story 1

- [X] T013 [US1] Declare the DoR validator's config schema (groups + fields, types, defaults, `required_placeholders: ["{schema}"]`, identity read-only) in `workflow-poc/agent_config_schema.py`, sourcing fields from the extended `ValidationKeywordConfig` (T005).
- [X] T014 [US1] Add `GET /api/agents/{agent_id}/config-schema` in `workflow-poc/admin_console_api.py`: resolve effective config (T007), project into `AgentConfigSchemaResponse` (including each field's `source` and any read-only `workflow_in_effect`), mask `secret` fields with the `__KEY_STORED__` sentinel; 404 when absent.
- [X] T015 [P] [US1] Add `getAgentConfigSchema(agentId)` to `admin-console-ui/src/api/client.ts` returning `AgentConfigSchema`.
- [X] T016 [US1] Create `admin-console-ui/src/components/AgentConfigForm.tsx` rendering a schema **read-only** first: each field type → a labeled display control; show `source` (default/overridden) and read-only badges; `secret` shows "stored", never a value.
- [X] T017 [US1] Wire `AgentConfigForm` into the validator detail in `admin-console-ui/src/pages/AgentBuilder.tsx` (Card view gains the full config surface; Raw stays as a supplementary toggle, not the only home for any field).

**Checkpoint**: US1 done — the validator's full configuration, including constraint rules, is visible in the UI (SC-001).

---

## Phase 4: User Story 2 — Operator edits an agent and the change takes effect (Priority: P1)

**Goal**: Surfaced parameters are editable, validated, persisted to the override layer (surviving cold start), read by the runtime, and reversible.

**Independent Test**: Edit a validator criterion, save, run a validation, see the outcome change; reset and see it revert.

### Tests for User Story 2 (write first, must fail)

- [X] T018 [P] [US2] Contract test in `workflow-poc/test_admin_console_api.py`: `PUT /api/agents/worker_validator/config` with `{min_words_for_llm: 25}` → 200, re-resolved schema shows `source: "override"`; subsequent GET reflects it.
- [X] T019 [P] [US2] Contract test: `PUT …/config` with a named `model` not in the provider live list → 422 with a specific message and prior config unchanged (FR-006).
- [X] T020 [P] [US2] Contract test: `PUT …/config` on a `secret` field with empty value preserves the stored secret (sentinel round-trip, FR-013).
- [X] T021 [P] [US2] Integration test in `workflow-poc/test_validator_logic.py`: after writing a `constraint_rules`/`min_words_for_llm` override, the validator runtime reads the edited value (single source of truth, FR-014).
- [X] T022 [P] [US2] Regression test in `workflow-poc/test_admin_console_store.py`: save an override, run `seed_builtin_agents()` (simulated cold start), and confirm the override still applies (D3 clobber guard).
- [X] T023 [P] [US2] Contract test: `POST /api/agents/worker_validator/config/reset` with a field key removes the override and the field reverts to `source: "default"`.

### Implementation for User Story 2

- [X] T024 [US2] Add `PUT /api/agents/{agent_id}/config` in `workflow-poc/admin_console_api.py`: validate against the schema (required non-empty, number bounds, enum membership, prompt `required_placeholders`, model live-list, well-formed rule/template items), write a sparse override via the store (T006), return the re-resolved schema; 422 on failure leaving prior config intact.
- [X] T025 [US2] Add `POST /api/agents/{agent_id}/config/reset` in `workflow-poc/admin_console_api.py`: delete the given keys (or all) from the override and return the re-resolved schema.
- [X] T026 [US2] Change `workflow-poc/validator_logic.py` to read keyword lists, thresholds, and constraint rules from the effective config (resolver), keeping the former module constants only as the seed defaults — no second runtime path.
- [X] T027 [US2] Change `workflow-poc/gap_logic.py` to read `gap_question_prompt`, `max_questions`, gap templates, and fallback from the effective config (same pattern as T026).
- [X] T028 [P] [US2] Add `saveAgentConfig(agentId, values)` and `resetAgentConfig(agentId, fieldKeys?)` to `admin-console-ui/src/api/client.ts`.
- [X] T029 [US2] Make `AgentConfigForm.tsx` editable: per-type editors (string_list chips, rule_list/template_list row editors, prompt/number/boolean/enum), dirty-tracking, Save + per-field and whole-agent Reset, and a clear overridden indicator.
- [X] T030 [US2] In `admin-console-ui/src/pages/AgentBuilder.tsx`, route the "Configure" action through `AgentConfigForm` save/reset, surface 422 messages inline, and refresh the schema on success (replacing the model+connectors-only `AgentForm` for behavior config).
- [ ] T030a [P] [US2] In-progress run semantics (FR-012/D7): show "changes apply to the next run" near the save action in `AgentConfigForm.tsx`, and add an integration test in `workflow-poc/test_validator_logic.py` proving a config change made after a node has read its config does NOT alter that in-flight node's result (config is captured at node entry), only subsequent runs.

**Checkpoint**: US1+US2 — operator can see AND change any surfaced parameter, changes take effect on the next run and survive cold start (SC-003/004/005).

---

## Phase 5: User Story 3 — Coverage holds for every agent, now and later (Priority: P2)

**Goal**: All agents (not just the validator) expose their full behavior-driving config through the same generic mechanism; identity read-only is labeled; new agents/fields surface with no per-agent UI work.

**Independent Test**: Open every agent and confirm complete surfaces; add a test agent with a novel field and confirm it auto-renders.

### Tests for User Story 3 (write first, must fail)

- [ ] T031 [P] [US3] Parametrized test in `workflow-poc/test_agent_config_schema.py`: every built-in agent id returns a schema, and for each, the behavior-driving keys in its `rails`/config are present as fields (no silent omission, SC-002).
- [ ] T032 [P] [US3] Test: a synthetic custom agent with an unrecognized `rails` key still yields a field for it via the generic projection (self-maintaining, SC-006).

### Implementation for User Story 3

- [ ] T033 [P] [US3] Declare config schemas for intake, gap, jira, ServiceNow poller, GitHub PR watcher, and Discord listener in `workflow-poc/agent_config_schema.py` (thresholds, poll interval, priority/category maps, writeback comment/state, `uses_llm`/`llm_use` as read-only/enum).
- [ ] T034 [US3] Add a generic `rails`-to-fields projection in `workflow-poc/agent_config_schema.py` so any agent without an explicit schema (custom agents) still surfaces every `rails` key as a typed field.
- [ ] T035 [US3] In `AgentConfigForm.tsx`, render read-only identity fields (`name`, `kind`) with an explicit "read-only — identity is authored via the assistant's agent-authoring (Dev Mode), not the config editor" label, so absence-of-edit is an explicit state (FR-008, SC-007). Note the distinction from FR-008a config parity (the assistant's config-parity path covers operator-editable config, not identity; identity changes use the separate authoring path) — keeps FR-008a and this label consistent (I2).
- [ ] T036 [US3] Ensure every field shows default-vs-override + reset consistently across all agents in `AgentConfigForm.tsx` / `AgentBuilder.tsx`.
- [ ] T036a [US3] Surface the per-workflow in-effect layer read-only: when a field has `workflow_in_effect`, `AgentConfigForm.tsx` shows the workflow's value with an "in effect for workflow X — edited in the Workflow editor" indicator and makes clear an agent-level edit will not change that workflow's runs (FR-011). Backend already supplies it via T007/T014.

**Checkpoint**: US3 — completeness guarantee holds across all agents and is self-maintaining.

---

## Phase 6: User Story 4 — Assistant changes config with instant, identical UI reflection (Priority: P2)

**Goal**: The assistant edits configuration via the same endpoints; changes appear in the Agents tab immediately and identically to operator edits; the UI advertises this.

**Independent Test**: Ask the assistant to change a validator setting; it appears at once, looks like an operator edit, and the next run honors it.

### Tests for User Story 4 (write first, must fail)

- [ ] T037 [P] [US4] Test in `workflow-poc/test_admin_console_api.py` (or assistant-tool test) that the assistant's config-change path invokes the same `PUT /api/agents/{id}/config` and yields an identical override (one write path, FR-008a).
- [ ] T038 [P] [US4] Frontend test that an `agent-config` draft signal triggers a schema re-fetch for the open agent in `admin-console-ui/src/pages/AgentBuilder.test.tsx`.

### Implementation for User Story 4

- [ ] T039 [US4] Extend the `DraftSignal` kind in `admin-console-ui/src/contexts/ChatContext.tsx` to include an `agent-config` change carrying the affected `agent_id`.
- [ ] T040 [US4] In `admin-console-ui/src/pages/AgentBuilder.tsx`, react to the `agent-config` signal (reuse the existing `draftSignal.nonce` effect) to re-fetch the schema instantly for the affected agent.
- [ ] T041 [US4] Wire the assistant's configuration-change action (backend assistant tool / handler) to call `PUT /api/agents/{id}/config` and emit the `agent-config` draft signal on success — no second write path.
- [ ] T042 [P] [US4] Add affordance text in `AgentBuilder.tsx` making clear the assistant can view and change any agent configuration (FR-008b).

**Checkpoint**: US4 — assistant and operator edits are indistinguishable and instantly reflected (SC-008).

---

## Phase 7: Polish & Cross-Cutting Concerns

- [ ] T043 [P] Update `CHANGELOG.md` with the agent config visibility/configurability feature (Article VI).
- [ ] T044 [P] Remove now-dead duplicate criteria paths: confirm `validator_logic.py`/`gap_logic.py` no longer branch on module constants vs config, leaving constants only as seed defaults.
- [ ] T045 [P] Add frontend unit tests for `AgentConfigForm` field editors (string_list, rule_list, template_list, secret sentinel) in `admin-console-ui/src/components/AgentConfigForm.test.tsx`.
- [ ] T046 Run `specs/002-agent-config-visibility/quickstart.md` end-to-end and record evidence (Article X) — including the cold-start and assistant-parity checks.
- [ ] T047 [P] Lint/format backend (ruff) and frontend (eslint) for all changed files.

---

## Dependencies & Execution Order

### Phase dependencies

- **Setup (P1)** → no deps.
- **Foundational (P2)** → after Setup. **BLOCKS all user stories.**
- **US1 (P3)** → after Foundational. MVP.
- **US2 (P4)** → after Foundational; builds on US1's schema/endpoint but is independently testable (its own write/runtime/reset paths).
- **US3 (P5)** → after Foundational; extends coverage. Independent of US2 except shared `AgentConfigForm`.
- **US4 (P6)** → after US2 (needs the PUT config endpoint).
- **Polish (P7)** → after desired stories.

### Within each story

- Tests first (Red), then models → resolver/schema → endpoint → frontend.
- Backend endpoint before the frontend that calls it.

### Parallel opportunities

- Setup T002/T003 in parallel.
- Foundational T008 (DTOs) and T009 (FE types) in parallel after T004; T010 after T007.
- US1 tests T011/T012 in parallel; client task T015 parallel to backend T013/T014.
- US2 tests T018–T023 all parallel; FE client T028 parallel to backend.
- US3 T031/T032 parallel; schema declarations T033 parallel.
- US4 T037/T038 parallel; T042 parallel.
- Polish T043/T045/T047 parallel.

---

## Parallel Example: User Story 2 tests

```text
# Launch US2 contract/integration tests together (all different files / independent):
T018 PUT config persists override + provenance      (test_admin_console_api.py)
T019 PUT invalid model → 422                         (test_admin_console_api.py)
T020 secret sentinel round-trip                      (test_admin_console_api.py)
T021 runtime reads edited value                      (test_validator_logic.py)
T022 cold-start clobber guard                        (test_admin_console_store.py)
T023 reset removes override                          (test_admin_console_api.py)
```

---

## Implementation Strategy

### MVP first (US1 only)

1. Setup → Foundational (critical: schema + override store + resolver).
2. US1 → **STOP and validate**: the validator's hidden criteria are now visible (SC-001). Demo.

### Incremental delivery

1. Foundation ready.
2. US1 (visibility) → demo MVP.
3. US2 (editing + persistence + runtime read) → demo a live criterion change (SC-003).
4. US3 (coverage across all agents, self-maintaining) → demo.
5. US4 (assistant parity) → demo.
6. Each story adds value without breaking the previous.

---

## Notes

- [P] = different files, no incomplete-task dependency.
- Verify each test fails before implementing (Article V).
- The **cold-start clobber guard (T022)** and **single-source-of-truth runtime read (T021)** are the two highest-risk correctness tasks — do not skip.
- Built-in agent identity stays read-only by design; everything behavior-driving is editable (clarification Q1).
- Commit per task or logical group on `feature/agent-config-visibility`; open the PR when gates are green.
