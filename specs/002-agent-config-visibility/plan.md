# Implementation Plan: Full Agent Configurability & Visibility

**Branch**: `feature/agent-config-visibility` (to be created from `main`) | **Date**: 2026-06-22 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/002-agent-config-visibility/spec.md`

## Summary

Make every agent/node in the admin-console **Agents** tab fully visible and configurable from the UI, with the DoR validator as the proof case. Today the Agent Builder shows name/kind/description/system-prompt (read-only) and lets an operator edit only `model` + `connectors`; the parameters that actually drive behavior — the validator's keyword lists, constraint rules, thresholds, gap-question templates, and a separately-stored pair of LLM prompts — are invisible or appear only as raw JSON, and live in three uncoordinated copies.

**Technical approach**: introduce a single **declarative per-agent config schema** that the backend derives from each agent's effective configuration and the UI renders generically (so new agents/fields surface with no per-agent UI work — FR-010). Resolve the validator's criteria into **one effective config** the runtime reads and the UI edits (FR-011), close the **cold-start clobber** so built-in edits persist, and route **assistant edits through the same endpoints** with immediate UI refresh (FR-008a). Edits are validated before save and carry default-vs-override provenance with reset-to-default.

## Technical Context

**Language/Version**: Python 3.11 (backend); TypeScript 5 / React 18 (frontend)

**Primary Dependencies**: Backend — FastAPI, Pydantic, stdlib `sqlite3`, LangGraph (runtime, unchanged here). Frontend — React, React Router, Vite, Tailwind CSS.

**Storage**: SQLite via `admin_console_store.py`. Two relevant stores: the `agent_records` table (one row per agent; full record in a single `record_json` JSON blob) and the column-per-section `AdminConsoleConfig` full-config (holds `ValidationKeywordConfig` under its `validation` section). A new override layer is added for per-agent config that must survive built-in re-seeding.

**Testing**: `pytest` (backend unit + integration, `workflow-poc/test_*.py`); Vitest + React Testing Library (frontend, `admin-console-ui`). Three-layer separation per Constitution Article V — unit fully mocked (<10ms), integration against the real SQLite store, UX as needed.

**Target Platform**: Azure Container Apps (scale-to-zero), single FastAPI service + static React bundle. Cold starts are frequent — re-seeding behavior is load-bearing.

**Project Type**: Web application — `admin-console-ui/` (frontend) + `workflow-poc/` (backend API + LangGraph runtime).

**Performance Goals**: Operator-perceived: config view loads and saves feel instant (<1s round-trip); a saved criterion change is honored on the next validation run (SC-003, under 2 min end-to-end including a run).

**Constraints**: No drift between displayed and effective configuration (single source of truth — FR-014). Zero-knowledge secret handling preserved (sentinel round-trip — FR-013). New record/config fields must not require `ALTER TABLE` (JSON-blob convention already in place). Built-in agent edits must survive cold-start re-seeding.

**Scale/Scope**: 7 built-in agents today (4 workers, 3 watchers) + custom agents; one validated screen surface; ~3 new endpoints; one new override store method; one new declarative schema layer.

## Constitution Check

*GATE: must pass before Phase 0 research; re-checked after Phase 1 design.*

- **Article VII — Framework-First (primary gate)**: PASS with intent. We extend the existing agent record, the existing full-config store, and the existing `/api/agents` surface rather than building a parallel config system. The one genuinely new abstraction — the declarative config schema — is justified because no existing layer maps an agent's heterogeneous, multi-located config into one editable, self-describing surface (the documented gap for FR-010). Justification recorded at the schema module.
- **Article IV — Code Quality**: PASS. Self-documenting names, `is_/has_` booleans, functions <40 lines, doc comments, one-line purpose per file.
- **Article V — Testing (Red→Green→Refactor)**: PASS. Failing tests precede implementation; unit (mocked, <10ms) vs integration (real SQLite) kept separate.
- **Article IX — Vault Zero-Knowledge**: PASS. Secret-typed config fields use the existing `__KEY_STORED__` sentinel; values never surfaced.
- **Article X — Verification & Proof**: PASS. Acceptance proven by editing a validator criterion in the UI and observing the next run honor it (not just a 200) — SC-003.
- **Article XI — Output Restraint**: PASS. No new dashboards; reuse `refactor_plan.html` only if needed.

No violations requiring Complexity Tracking.

## Project Structure

### Documentation (this feature)

```text
specs/002-agent-config-visibility/
├── plan.md              # This file
├── spec.md              # Feature specification (clarifications resolved)
├── research.md          # Phase 0 — key technical decisions
├── data-model.md        # Phase 1 — config-schema entities
├── quickstart.md        # Phase 1 — manual verification walkthrough
├── contracts/
│   └── agent-config-api.md   # Phase 1 — endpoint contracts
└── tasks.md             # Phase 2 — /speckit-tasks output
```

### Source Code (repository root)

```text
workflow-poc/                         # Backend (FastAPI + LangGraph runtime)
├── agent_registry.py                 # AgentRecord + built-in catalog (add config_schema declaration)
├── agent_config_schema.py            # NEW — declarative per-agent config schema + effective-config resolver
├── admin_console_models.py           # ValidationKeywordConfig, WorkflowRuleSetDefinition, default prompts
├── admin_console_store.py            # SQLite store; agent_records + full config (add override layer + merge-on-read)
├── admin_console_api.py              # FastAPI endpoints (add config-schema GET, config PUT, reset POST)
├── admin_console_api_models.py       # Pydantic request/response models (add config schema/value DTOs)
├── validator_logic.py                # DoR validator (read criteria from the one effective config, not module constants)
├── gap_logic.py                      # Gap questioner (read templates from the one effective config)
└── test_*.py                         # pytest unit + integration

admin-console-ui/                     # Frontend (React + TS + Vite + Tailwind)
└── src/
    ├── pages/AgentBuilder.tsx        # Agents tab — replace config-only edit form with generic schema-rendered surface
    ├── components/AgentConfigForm.tsx# NEW — generic renderer for the declarative config schema
    ├── api/client.ts                 # Add getAgentConfigSchema / saveAgentConfig / resetAgentConfig
    ├── types.ts                      # Add AgentConfigSchema/Field/Value types
    └── contexts/ChatContext.tsx      # Existing draftSignal — extend to signal config changes for instant refresh
```

**Structure Decision**: Existing web-app split is reused. The only new modules are `agent_config_schema.py` (backend declarative schema + resolver) and `AgentConfigForm.tsx` (frontend generic renderer); everything else extends files that already own the relevant concern.

## Complexity Tracking

> No Constitution violations — table intentionally omitted.
