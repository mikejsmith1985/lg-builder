# Phase 0 Research — Full Agent Configurability & Visibility

Decisions that resolve the spec's open technical questions, each grounded in the current code.

## D1 — Generic, declarative config schema (resolves FR-010)

**Decision**: Each agent exposes a **declarative config schema**: a list of typed, labeled fields grouped into sections, each field carrying `{key, label, type, default, editable, secret, help, options}`. A backend resolver attaches the *current effective value* and its *provenance* to each field. The UI renders any schema generically — no per-agent UI code.

**Field types** needed by today's agents: `text`, `textarea`, `prompt` (multi-line, may contain `{placeholders}`), `number`, `boolean`, `string_list` (keyword lists), `enum` (e.g. `fallback`), `rule_list` (constraint rules: name + relevance keywords + satisfaction keywords + missing-reason), `template_list` (gap-question templates), `secret` (sentinel-masked).

**Rationale**: The request is "every agent or node." A bespoke panel per agent (rejected alternative) re-creates the exact blind spot the next time an agent is added. A declarative schema makes coverage *self-maintaining* (SC-006): a new agent or field appears automatically.

**Where schemas come from**: built-in agents declare their schema next to their record in `agent_registry.py` / `agent_config_schema.py`; an agent's free-form `rails` map also projects into the schema (so `uses_llm`, `poll_interval_seconds`, `max_questions`, `fallback`, `llm_use` become real controls instead of raw JSON). Custom agents fall back to a generic schema derived from their `rails` keys.

## D2 — One effective config, three copies collapsed (resolves FR-011, FR-014)

**Problem found in code**: the DoR validator's criteria exist in **three uncoordinated places**:
1. Hardcoded module constants in `validator_logic.py` (`BUSINESS_VALUE_KEYWORDS`, `DEFAULT_CONSTRAINT_RULES`, `MIN_WORD_COUNT_FOR_LLM_VALIDATION`, …).
2. `ValidationKeywordConfig` (global; in `AdminConsoleConfig.validation`), editable via `PUT /api/config/validation` — but it **lacks** `validation_constraint_rules` and `gap_question_templates`.
3. `WorkflowRuleSetDefinition` (per-workflow) — the only place that *has* constraint rules and gap templates, but it has **no edit API**.

This is exactly why the validator "references criteria not visible in the UI": the constraint rules and gap templates have no surface at all.

**Decision**: Define a **single effective-config resolution** per agent. There are two distinct override mechanisms and they must not be conflated:

- **Editable layers (the Agents tab edits these), lowest→highest precedence:** **shipped default (former module constants) → operator global override (`ValidationKeywordConfig`, extended with constraint rules + gap templates) → per-agent override (`agent_config_overrides`, the new operator/assistant edit target)**. The per-agent override wins. This resolution is what the runtime reads on the standard pipeline and what the Agents tab edits — so what the operator sees is what runs (FR-014, SC-003).
- **Per-workflow rule set (`WorkflowRuleSetDefinition`) — a separate, scoped layer:** when a run executes under a workflow that defines its own rule set, that rule set is *in effect for that run only*. For this feature it is surfaced **read-only** in the Agents tab with an explicit "in effect for workflow X — edited in the Workflow editor" indicator, so an operator is never misled into thinking an agent-level edit will change a workflow-scoped run (FR-011). Making per-workflow rule sets editable from the Agents tab is **deferred** (recorded in Out of Scope).

The runtime (`validator_logic.py`, `gap_logic.py`) reads criteria from this resolver, **not** from module constants. Each field's provenance (`default` / `global` / `override`, plus a `workflow` *in-effect* flag) is surfaced (FR-011, SC-007).

**Scope note**: `ValidationKeywordConfig` is extended with `constraint_rules` and `gap_question_templates` so the global layer can express everything the per-workflow layer can. The module constants in `validator_logic.py` become the *seed defaults* of that config, not a separate runtime path.

## D3 — Built-in edits must survive cold-start re-seeding (resolves FR-005 for built-ins)

**Problem found in code**: `admin_console_store.seed_builtin_agents()` runs on every cold start and **unconditionally upserts** the built-in catalog (`upsert_agent_record` does `INSERT … ON CONFLICT DO UPDATE SET record_json = excluded.record_json`). On Azure Container Apps scale-to-zero, cold starts are frequent — so any operator/assistant edit to a built-in agent (e.g. the validator's prompt or criteria) would be **silently wiped**.

**Decision**: Persist operator/assistant config edits in a **separate override layer** (a new `agent_config_overrides` store keyed by `agent_id`, JSON-blob valued) that seeding never touches. On read, the effective config = built-in seed **merged with** the saved override (override wins). Seeding continues to refresh built-in *definitions* (so catalog updates still flow) without erasing *overrides*.

**Rejected alternative**: switching seeding to insert-or-ignore — it would freeze the built-in catalog so future definition improvements never reach existing databases.

## D4 — Assistant edits via the same path, instant UI refresh (resolves FR-008a/008b)

**Decision**: The assistant changes configuration by calling the **same** `PUT /api/agents/{id}/config` (and `/reset`) endpoints an operator uses — there is exactly one write path, so an assistant change and an operator change are indistinguishable (FR-008a). The UI refreshes immediately by reusing the existing `ChatContext` **`draftSignal`** mechanism (already used when the assistant authors an agent — `AgentBuilder.tsx` reacts to `draftSignal.nonce`): extend it with a `config`/`agent-config` signal kind so the open agent re-fetches its schema the instant the assistant saves. The Agents tab also shows affordance text that the assistant can change any configuration (FR-008b).

## D5 — Secret/sentinel handling reused (resolves FR-013)

**Decision**: Any `secret`-typed config field uses the existing `__KEY_STORED__` sentinel convention (already used for AI keys): the schema returns the sentinel rather than the value, an empty/sentinel submit preserves the stored value, and a real submit replaces it. No secret value enters a response, log, or the schema payload (Article IX).

## D6 — Edit validation before save (resolves FR-006)

**Decision**: Saves are validated server-side and rejected with a specific 422 message, leaving the prior config intact: a named `model` must be a real model from the provider's live list (reuse the runtime-config validation already in place); required fields (e.g. `dor_llm_prompt`) must be non-empty; numbers within sane bounds; list/rule items well-formed; prompt placeholders (`{schema}`, `{title}`, `{count}`, …) must be preserved for prompts that require them. `AgentRecord.__post_init__` already rejects bad `kind`/empty id/empty description on the record path.

## D7 — In-progress run semantics (resolves FR-012)

**Decision**: A run uses the configuration **captured at the node's entry**; a config change mid-run affects only subsequent runs/nodes, not the value a node already read. This matches the LangGraph node model (each node reads config when it executes) and gives a predictable, stated rule. Documented in the config-schema module and surfaced in the UI as "changes apply to the next run."

## D8 — Read-only vs editable, default vs override (resolves FR-007, FR-008, SC-007)

**Decision**: Per the clarification, **prompts and criteria are editable**; pure **identity** (`name`, `kind`) stays read-only but fully visible and labeled as such. Every field reports `editable` and `source` (default/global/workflow/override); the UI shows an "overridden" indicator and a per-field (and whole-agent) **Reset to default** that deletes the override entry, falling back to the seed/default.

## Open items intentionally deferred (per spec Out of Scope)

- Fine-grained edit permissions / roles.
- Full change-history/audit UI beyond default-vs-override + reset.
- Authoring brand-new agents from scratch as a primary flow (existing Dev-Mode create path unchanged).
