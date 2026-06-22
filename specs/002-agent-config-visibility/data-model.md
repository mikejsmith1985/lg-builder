# Phase 1 Data Model — Full Agent Configurability & Visibility

Entities for the declarative config-schema surface. New types are additive; existing types (`AgentRecord`, `AgentIoContract`, `ValidationKeywordConfig`, `WorkflowRuleSetDefinition`) are reused/extended, not replaced.

## AgentConfigSchema

The full, self-describing config surface for one agent.

| Field | Type | Notes |
|-------|------|-------|
| `agent_id` | string | Owning agent (e.g. `worker_validator`). |
| `groups` | AgentConfigGroup[] | Ordered, labeled sections of fields. |

Derived per request by the resolver; not persisted as-is.

## AgentConfigGroup

A labeled section within a schema (e.g. "Identity", "Prompt", "DoR Criteria", "Thresholds", "Operational rails").

| Field | Type | Notes |
|-------|------|-------|
| `key` | string | Stable section key. |
| `label` | string | Human label. |
| `fields` | AgentConfigField[] | Ordered fields. |

## AgentConfigField

One configurable (or read-only) parameter, with its current value and provenance.

| Field | Type | Notes |
|-------|------|-------|
| `key` | string | Stable field key (path within the agent's config). |
| `label` | string | Human label. |
| `type` | enum | `text` \| `textarea` \| `prompt` \| `number` \| `boolean` \| `string_list` \| `enum` \| `rule_list` \| `template_list` \| `secret`. |
| `value` | any | Current effective value (sentinel for `secret`). |
| `default` | any | Shipped default, for the reset affordance. |
| `source` | enum | `default` \| `global` \| `override` — provenance of the *editable* effective value (SC-007). |
| `workflow_in_effect` | object? | When a per-workflow rule set currently shadows this field for a workflow-scoped run: `{workflow_id, value}`, surfaced **read-only** with an "edited in the Workflow editor" pointer (FR-011). Absent when no per-workflow rule set applies. |
| `editable` | boolean | False for identity (`name`, `kind`) — still visible (FR-008). |
| `secret` | boolean | True → sentinel-masked round-trip (FR-013). |
| `help` | string? | Optional guidance (e.g. which placeholders a prompt must keep). |
| `options` | string[]? | For `enum`. |
| `required_placeholders` | string[]? | For `prompt` — tokens that must survive an edit (e.g. `{schema}`). |

**Validation rules**: required fields non-empty; `number` within declared bounds; `enum` ∈ `options`; `prompt` retains `required_placeholders`; `model` (when named) ∈ provider live list; `rule_list`/`template_list` items structurally complete.

## EffectiveAgentConfig

The resolved values + provenance the runtime reads and the UI edits (one source of truth — FR-014).

| Field | Type | Notes |
|-------|------|-------|
| `agent_id` | string | |
| `values` | map<string, any> | Field key → effective value. |
| `provenance` | map<string, source> | Field key → where the value came from. |

Resolution precedence of the **editable** value (D2), highest wins: **per-agent override → global override → shipped default**. The **per-workflow rule set** is a *separate scoped layer*, not part of this merge: when a workflow defines one it is *in effect for that workflow's runs only* and is surfaced read-only (`workflow_in_effect`), edited in the Workflow editor (deferred), never silently overriding what the Agents tab shows as editable.

## AgentConfigOverride (persisted)

Operator/assistant edits, stored apart from the built-in seed so cold-start re-seeding cannot erase them (D3).

| Field | Type | Notes |
|-------|------|-------|
| `agent_id` | string (PK) | |
| `values_json` | JSON blob | Sparse — only overridden field keys. |
| `updated_at` | string (ISO) | |

New SQLite table `agent_config_overrides`; JSON-blob valued (no `ALTER TABLE` for new fields), consistent with the existing `agent_records` convention.

## ConstraintRule  *(the validator's hidden criteria — now editable)*

Mirrors `ValidatorConstraintRule` / `ValidationConstraintRuleDefinition` already in code.

| Field | Type | Notes |
|-------|------|-------|
| `rule_name` | string | e.g. "API Dependency Constraint". |
| `relevance_keywords` | string[] | When the rule applies. |
| `satisfaction_keywords` | string[] | Evidence that satisfies it. |
| `missing_reason` | string | Message when unsatisfied. |

Surfaced as a `rule_list` field on the DoR validator. Seed defaults = today's `DEFAULT_CONSTRAINT_RULES`.

## GapQuestionTemplate  *(also hidden today — now editable)*

Mirrors `GapQuestionTemplateDefinition`.

| Field | Type | Notes |
|-------|------|-------|
| `criterion_name` | string | e.g. "Business Value". |
| `question_text` | string | The clarification question. |
| `existing_info_keywords` | string[] | Skip-if-present signals. |

Surfaced as a `template_list` field on the Gap-Analysis Questioner.

## ValidationKeywordConfig  *(extended)*

Existing dataclass in `admin_console_models.py`, extended so the global layer can express everything the per-workflow layer can.

| Existing | New |
|----------|-----|
| `business_value_keywords`, `user_persona_keywords`, `acceptance_criteria_keywords`, `min_words_for_llm`, `max_gap_questions`, `dor_llm_prompt`, `gap_question_prompt` | `constraint_rules: ConstraintRule[]`, `gap_question_templates: GapQuestionTemplate[]`, `acceptance_structure_tokens: string[]` |

Backed by the existing `validation` section of the column-per-section full config (JSON within that section — no new column needed).

## Per-agent field inventory (built-ins)

| Agent | Editable behavior fields surfaced |
|-------|-----------------------------------|
| Intake Normalizer | `uses_llm` (ro), priority map, default category/priority/requester (from rule set) |
| **DoR Validator** | `dor_llm_prompt` (prompt), `business_value_keywords`/`user_persona_keywords`/`acceptance_criteria_keywords`/`acceptance_structure_tokens` (string_list), `min_words_for_llm` (number), **`constraint_rules` (rule_list)**, `model`, `fallback` (enum) |
| Gap-Analysis Questioner | `gap_question_prompt` (prompt), `max_questions` (number), **`gap_question_templates` (template_list)**, `gap_fallback_question` (text), `model`, `fallback` (enum) |
| Jira Story Author | `uses_llm` (ro), writeback ready comment/state, `connectors` |
| ServiceNow Poller | `poll_interval_seconds` (number), poll query/limit, `connectors` |
| GitHub PR Watcher | `uses_llm` (ro), `connectors` |
| Discord HITL Listener | `llm_use` (enum/ro), `connectors` |
| (any custom agent) | identity (ro) + generic fields projected from its `rails` keys |
