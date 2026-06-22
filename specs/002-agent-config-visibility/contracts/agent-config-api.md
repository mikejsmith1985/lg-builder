# Phase 1 Contracts — Agent Config API

New + extended endpoints on the existing FastAPI app (`admin_console_api.py`). All paths are additive; the existing `/api/agents` CRUD is preserved and extended to round-trip the full record.

## GET `/api/agents/{agent_id}/config-schema`

Return the declarative config schema for an agent, with current effective values and provenance.

- **200** → `AgentConfigSchemaResponse`:
  ```json
  {
    "agent_id": "worker_validator",
    "groups": [
      {
        "key": "prompt",
        "label": "Prompt",
        "fields": [
          {
            "key": "dor_llm_prompt", "label": "DoR system prompt", "type": "prompt",
            "value": "You are a strict Definition of Ready...", "default": "You are a strict...",
            "source": "default", "editable": true, "secret": false,
            "required_placeholders": ["{schema}"]
          }
        ]
      },
      {
        "key": "criteria",
        "label": "DoR Criteria",
        "fields": [
          { "key": "business_value_keywords", "label": "Business value keywords", "type": "string_list",
            "value": ["business value","roi","impact"], "default": ["business value","roi","impact"],
            "source": "default", "editable": true, "secret": false },
          { "key": "constraint_rules", "label": "Constraint rules", "type": "rule_list",
            "value": [{"rule_name":"API Dependency Constraint","relevance_keywords":["api"],
                       "satisfaction_keywords":["rate limit"],"missing_reason":"..."}],
            "default": [/* DEFAULT_CONSTRAINT_RULES */], "source": "default",
            "editable": true, "secret": false }
        ]
      }
    ]
  }
  ```
- **404** → agent not found.
- Secret fields return the `__KEY_STORED__` sentinel in `value`, never the real secret (FR-013).
- `source` is one of `default`/`global`/`override` (the editable layer's provenance). A field MAY additionally carry a read-only `workflow_in_effect: {workflow_id, value}` when a per-workflow rule set currently shadows it for a workflow-scoped run; the UI surfaces this read-only with an "edited in the Workflow editor" pointer and does not fold it into the editable value (FR-011).

## PUT `/api/agents/{agent_id}/config`

Persist edits to one or more behavior-driving fields. Used identically by the operator UI and the assistant (FR-008a).

- **Request** `AgentConfigUpdateRequest`:
  ```json
  { "values": { "dor_llm_prompt": "You are a strict...", "min_words_for_llm": 25,
                "constraint_rules": [ /* edited rules */ ] } }
  ```
  Sparse — only changed keys need be sent. Omitted/empty `secret` fields preserve the stored value.
- **200** → updated `AgentConfigSchemaResponse` (re-resolved values + provenance; edited fields now `source: "override"`).
- **422** → validation failure with a specific message (FR-006); prior config left intact. Examples: unknown/named model not in the provider live list; required field blank; `prompt` missing a `required_placeholder`; malformed `rule_list` item; number out of bounds.
- **403** → identity-only field edit attempt on a read-only field, or Dev-Mode-gated action where applicable.
- **Effect**: writes to `agent_config_overrides` (survives cold-start re-seeding, D3); takes effect on the next run (FR-005, D7). No `record_json` clobber risk for built-ins.

## POST `/api/agents/{agent_id}/config/reset`

Restore default(s) for an agent — per field or whole-agent (FR-007).

- **Request** `AgentConfigResetRequest`:
  ```json
  { "field_keys": ["min_words_for_llm"] }
  ```
  Omit `field_keys` (or send `[]`) to reset the entire agent to defaults.
- **200** → updated `AgentConfigSchemaResponse` (reset fields revert to `source: "default"`/`"global"`).
- **404** → agent not found.
- **Effect**: deletes the matching keys from `agent_config_overrides`; effective config falls back to global/shipped default.

## Extended: GET/PUT `/api/agents` and `/api/agents/{agent_id}`

The record already carries `system_prompt`, `rails`, `io_contract`; `PUT /api/agents/{id}` already rebuilds the full record server-side. **Change**: the frontend edit path must stop dropping `system_prompt`/`rails` (today it re-sends identity unchanged and only writes `model`+`connectors`). Behavior-driving rails edits route through `PUT /api/agents/{id}/config` (above); the legacy `PUT /api/agents/{id}` stays for identity/connector/model and full-record (Dev-Mode create) writes.

## Compatibility note

`PUT /api/config/validation` (global `ValidationKeywordConfig`) remains, now accepting the extended fields (`constraint_rules`, `gap_question_templates`, `acceptance_structure_tokens`). The per-agent config endpoints are the primary surface; this endpoint stays for the global-defaults editor and back-compat.

## Contract tests (Red first)

1. GET config-schema for `worker_validator` returns `constraint_rules` as a `rule_list` field with non-empty defaults (proves the previously-hidden criteria are surfaced).
2. PUT config changing `min_words_for_llm` returns 200 and a re-resolved schema with `source: "override"`; a subsequent GET reflects it.
3. PUT config with a named model not in the live list returns 422 and leaves prior config unchanged.
4. PUT config on a `secret` field with empty value preserves the stored secret (sentinel round-trip).
5. After a simulated cold-start re-seed, a built-in agent's saved override still applies (clobber regression guard).
6. POST reset removes the override and the field reverts to default.
7. A change written via the config endpoint is the same value the validator runtime reads (single-source-of-truth check).
