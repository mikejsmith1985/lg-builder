# Implementation Plan: Admin Console Information Architecture Redesign

**Branch**: `feature/admin-console-ia` (created from `main`) | **Date**: 2026-06-23 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/003-admin-console-ia/spec.md`

## Summary

Reorganize the admin console's **navigation and grouping** so the flow matches how an operator thinks, without rebuilding any page's internals. Today the console has **13 flat sidebar items** (`Layout.tsx` `NAV_LINKS`) with three structural defects: (1) four overlapping "what's happening" surfaces — Dashboard, Pipeline, Observability, Live Session; (2) one settings panel with two homes — the shared `AiSettingsPanel` on both the **Runtime** tab and **Config → AI**; (3) related building blocks scattered as peer tabs — Agents vs Workflows, Test-a-Repo vs Apps.

**Technical approach**: convert the flat `NAV_LINKS` array into a **grouped, hierarchical nav model** (sections → views) rendered by `Layout.tsx`, and convert the flat route table in `App.tsx` into **section routes with nested view routes**. The existing page components are **re-homed as views, not rewritten** — `Pipeline`, `Observability`, `LiveSession`, and `Dashboard` become views under a **Monitor** section; `AgentBuilder` + `WorkflowViewer` become views under **Automation**; `RepoTestRunner` + `AppsRegistry` under **Repos & Apps**; `WatcherManager` + `NotificationRoutes` under **Configuration**. The ambiguous **Runtime** page is dissolved: its workflow-policy controls move to a view under **Automation**, and its duplicate `AiSettingsPanel` is dropped (AI settings remain solely in Config). All current paths (`/runtime`, `/live`, `/observability`, `/routes`, …) get **redirects** to their new owning view so no bookmark or in-app link breaks. A small, isolated fix sizes the assistant composer (`ChatPanel.tsx` textarea) so it shows its full placeholder and grows with input. The only backend touch is ensuring the Live feed shows the operator on a HITL approval, which the Review Queue already records — so this is read-side surfacing, not a new data model.

## Technical Context

**Language/Version**: TypeScript 5 / React 18 (frontend, primary surface); Python 3.11 (backend, read-side only)

**Primary Dependencies**: React, React Router v6 (`react-router-dom`), Vite, Tailwind CSS. Existing app contexts: `ChatContext`, `FontSizeContext`, `DevModeContext`, `ThemeContext`. Backend (only if attribution surfacing needs it): FastAPI in `workflow-poc/`.

**Storage**: No new storage. Nav structure is static config in the frontend. HITL-approval operator identity is already persisted with stop events (Review Queue) — reused, not added.

**Testing**: Vitest + React Testing Library (frontend, `admin-console-ui/src/**/*.test.tsx`); `pytest` (backend) only if a read-side endpoint changes. Three-layer separation per Article V — unit (mocked, <10ms) vs integration vs UX.

**Target Platform**: Azure Container Apps (scale-to-zero) — single FastAPI service + static React bundle served together.

**Project Type**: Web application — `admin-console-ui/` (frontend) + `workflow-poc/` (backend).

**Performance Goals**: Operator-perceived: navigating between sections/views is instant (client-side routing, no full reload); the composer grows without input lag. SC-009 target: locate a specific setting in under 15s via a single path.

**Constraints**: **No page internals rebuilt** — pages are re-homed, not rewritten (spec Out of Scope). **No capability lost** — every one of today's 13 destinations maps to exactly one new location (FR-017, the Capability Map). **No dead links** — every old route resolves (FR-012). **Gating preserved** — dev-mode-gated capabilities (SimHITL, Test tab, agent creation) keep their gating after regrouping (FR-014). **No collaboration machinery** — shared visibility only, no presence/locking (FR-013).

**Scale/Scope**: 13 destinations → 5–6 sections; ~15 existing routes restructured + redirects; 1 nav model refactor (`Layout.tsx`); 1 route refactor (`App.tsx`); 2 pages re-homed as sub-tabbed shells (Monitor, Automation); 1 page dissolved (Runtime); 1 composer fix (`ChatPanel.tsx`).

## Constitution Check

*GATE: must pass before Phase 0 research; re-checked after Phase 1 design.*

- **Article VII — Framework-First (primary gate)**: **PASS**. Grouped/nested navigation is provided by **React Router v6 nested routes** + a data-driven nav array — we use the framework's routing, not a hand-rolled router or a custom tab state machine. No new framework-shaped abstraction (no custom router, no bespoke state store) is introduced. The nav model is plain declarative config consumed by existing `<NavLink>`/`<Routes>`. Recorded at the nav-model module.
- **Article IV — Code Quality**: **PASS**. Self-documenting section/view names; `is_/has_/should_` booleans; functions <40 lines (nav rendering is a small map); one-line purpose comment per file; doc comment on the exported nav model and the route shell components.
- **Article V — Testing (Red→Green→Refactor)**: **PASS**. Failing tests first: nav renders N grouped sections; each old route redirects to its new view; AI settings appear in exactly one place; composer placeholder is not clipped and grows. Unit (mocked router) kept separate from any UX check.
- **Article VI — Documentation Discipline**: **PASS**. Update `CHANGELOG.md` in the PR; the in-app **User Guide** (`UserGuide.tsx` content markdown) is updated to describe the new sections (it documents capabilities, not an ad-hoc status doc). No auxiliary summary docs.
- **Article IX — Vault Zero-Knowledge**: **PASS / N/A**. AI settings move location but keep the existing `__KEY_STORED__` sentinel round-trip in `AiSettingsPanel`; no secret is read or relocated in plaintext.
- **Article X — Verification & Proof**: **PASS**. Acceptance proven by behavior, not 200s: open the app, confirm 5–6 sections, click each old URL and land on the right view, confirm the AI model field exists in exactly one place, confirm the composer shows its full placeholder (quickstart.md).
- **Article XI — Output Restraint**: **PASS**. No new dashboards introduced; the redesign *reduces* surface count. No markdown status summaries.

No violations requiring Complexity Tracking.

## Project Structure

### Documentation (this feature)

```text
specs/003-admin-console-ia/
├── plan.md              # This file
├── spec.md              # Feature specification (clarification resolved)
├── research.md          # Phase 0 — IA + routing decisions
├── data-model.md        # Phase 1 — nav model entities + capability map
├── quickstart.md        # Phase 1 — manual verification walkthrough
├── contracts/
│   ├── navigation-model.md     # Phase 1 — the section/view nav contract + redirect map
│   └── composer-behavior.md    # Phase 1 — assistant composer sizing contract
├── checklists/
│   └── requirements.md  # Spec quality checklist (passing)
└── tasks.md             # Phase 2 — /speckit-tasks output (NOT created here)
```

### Source Code (repository root)

```text
admin-console-ui/                          # Frontend (React + TS + Vite + Tailwind)
└── src/
    ├── App.tsx                            # Flat routes → section routes w/ nested view routes + redirects
    ├── components/
    │   ├── Layout.tsx                     # NAV_LINKS (flat 13) → NAV_SECTIONS (grouped) + grouped sidebar render
    │   ├── nav/navModel.ts                # NEW — declarative section→view nav model (single source of truth)
    │   ├── nav/SectionNav.tsx             # NEW — renders a section's sub-view tabs (used by section shells)
    │   └── chat/ChatPanel.tsx             # Composer textarea: full placeholder + auto-grow (FR-015)
    ├── pages/
    │   ├── shells/SectionShell.tsx        # NEW — ONE generic section shell (renders SectionNav + <Outlet/> from the nav model; supersedes per-section shells)
    │   ├── AutomationPolicy.tsx           # NEW — workflow-policy view extracted from the dissolved Runtime page
    │   ├── Dashboard.tsx                  # Re-homed as Monitor → Overview (unchanged internals)
    │   ├── Pipeline.tsx                   # Re-homed as Monitor → Pipeline (unchanged internals)
    │   ├── Observability.tsx              # Re-homed as Monitor → Metrics (unchanged internals)
    │   ├── LiveSession.tsx                # Re-homed as Monitor → Live (unchanged internals; attribution surfaced)
    │   ├── AgentBuilder.tsx               # Re-homed as Automation → Agents (unchanged internals)
    │   ├── WorkflowViewer.tsx             # Re-homed as Automation → Workflows (unchanged internals)
    │   ├── Runtime.tsx                    # DISSOLVED — policy → AutomationPolicy.tsx; embedded AI panel dropped
    │   ├── WatcherManager.tsx             # Re-homed as Configuration → Integrations; its internal AI tab is REMOVED (AI now a dedicated Configuration → AI view)
    │   ├── NotificationRoutes.tsx         # Re-homed as Configuration → Channels (unchanged internals)
    │   ├── RepoTestRunner.tsx             # Re-homed as Repos & Apps → Test a Repo (unchanged internals)
    │   ├── AppsRegistry.tsx               # Re-homed as Repos & Apps → Apps (unchanged internals)
    │   ├── StopEventQueue.tsx             # Review Queue — stays first-class top-level (unchanged)
    │   └── UserGuide.tsx                  # Help — persistent location; content md updated for new IA
    └── content/
        └── admin-console-guide.md         # User Guide copy updated to describe the new sections

workflow-poc/                              # Backend — read-side only
└── (live-activity endpoint)              # Ensure HITL-approval events carry the acting operator (already stored)
```

**Structure Decision**: Web application (Option 2). The change is concentrated in the frontend shell: a new declarative nav model (`components/nav/navModel.ts`) is the single source of truth consumed by both `Layout.tsx` (sidebar) and `App.tsx` (routes). Section **shell** components host re-homed pages as nested-route views via React Router `<Outlet>`. Existing page components move location in the route tree but keep their internals. The `Runtime` page is the only page removed; its two concerns are reassigned (policy → Automation view, AI → already in Config). Backend work is limited to surfacing already-stored approval attribution.

## Complexity Tracking

> No Constitution Check violations — this section intentionally empty.
