---

description: "Task list for Admin Console Information Architecture Redesign"
---

# Tasks: Admin Console Information Architecture Redesign

**Input**: Design documents from `specs/003-admin-console-ia/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/ (all present)

**Tests**: INCLUDED — Constitution Article V mandates Red→Green→Refactor, so each story has failing tests written before implementation.

**Organization**: Tasks are grouped by user story (US1–US5 from spec.md) to enable independent implementation and testing.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (US1–US5)
- All paths are repo-relative from `C:\ProjectsWin\DBAI`

## Path Conventions

- Web app: frontend `admin-console-ui/src/`, backend `workflow-poc/`
- This feature is frontend-led; the only backend touch is a read-side `actor` passthrough.

## Remediation notes (post-`/speckit-analyze`, applied 2026-06-23)

- **One generic `SectionShell.tsx`** drives all sections from the nav model (Framework-First/DRY) — supersedes the per-section shells once listed in plan.md (now reconciled).
- **A1 resolved**: AI/LLM settings become a **dedicated Configuration → AI view** (`/configuration/ai`) mounting `AiSettingsPanel`; the AI **tab is removed from `WatcherManager`** so AI has exactly one home (T019–T021).
- **Added coverage tests** for FR-014 gating (T011) and the backend `actor` passthrough (T023) to honor Article V.
- View-wiring tasks (T014, T015) are **not** `[P]` — they edit the same file (`navModel.ts`).

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Directory scaffolding and changelog stub (branch `feature/admin-console-ia` already created from `main`).

- [x] T001 [P] Create `admin-console-ui/src/components/nav/` directory for the nav model + sub-components
- [x] T002 [P] Add a `## [Unreleased]` "Admin Console IA Redesign" stub entry to `CHANGELOG.md`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: The routing/sidebar **mechanism** that consumes a declarative nav model. Generic over model contents, so it is buildable before the model is populated. **No user story can be verified until this is complete.**

**⚠️ CRITICAL**: Blocks all of US1–US4 except the independent composer fix (US5).

- [x] T003 Define nav model types and empty exports in `admin-console-ui/src/components/nav/navModel.ts` (`NavSection`, `NavView`, `RouteRedirect`, plus empty `NAV_SECTIONS` and `ROUTE_REDIRECTS`) per `contracts/navigation-model.md`
- [x] T004 [P] Implement `admin-console-ui/src/components/nav/SectionNav.tsx` — renders a given section's `views` as sub-view tabs, filtered by `DevModeContext`, active view by path match
- [x] T005 Implement `admin-console-ui/src/pages/shells/SectionShell.tsx` — ONE generic shell rendering `SectionNav` + React Router `<Outlet/>`; a single-view section renders its view directly with no sub-tab strip
- [x] T006 Refactor `admin-console-ui/src/App.tsx` to generate routes from `NAV_SECTIONS` (one parent route per section with an index route → `defaultViewId` and a child route per view) and append `ROUTE_REDIRECTS` as `<Route element={<Navigate to=… replace/>}/>` (empty model ⇒ renders nothing yet)
- [x] T007 Refactor `admin-console-ui/src/components/Layout.tsx` sidebar to render grouped sections from `NAV_SECTIONS` (dev-mode filtered, active by `basePath` prefix), replacing the flat `NAV_LINKS` array

**Checkpoint**: Mechanism compiles; sidebar and routes are data-driven; with an empty model nothing renders — ready to populate.

---

## Phase 3: User Story 1 — Operator finds the one right place (Priority: P1) 🎯 MVP

**Goal**: Replace the flat 13 tabs with 5–6 grouped sections; re-home every page as a view; all old links resolve; dev-mode gating survives.

**Independent Test**: Give an operator goals ("see work status", "approve a PR", "manage agents", "run a repo test"); confirm first-try section selection and that 5–6 grouped destinations exist (quickstart V1, V5, V7, V10).

### Tests for User Story 1 ⚠️ (write first, must FAIL)

- [x] T008 [P] [US1] navModel content test in `admin-console-ui/src/components/nav/navModel.test.ts` — asserts 4 multi-view sections + Review Queue (INV-1), unique `purpose` per view (INV-2), every `defaultViewId ∈ views`, every CapabilityMap row mapped once (INV-6)
- [x] T009 [P] [US1] Routing redirect test in `admin-console-ui/src/App.test.tsx` — every old path (`/pipeline`,`/observability`,`/live`,`/runtime`,`/workflows`,`/agents`,`/watchers`,`/routes`,`/test-repo`,`/apps`,`/approvals`,`/build-pipeline`,`/production-pipeline`) resolves to its new path (INV-4, SC-006)
- [x] T010 [P] [US1] Layout grouped-sidebar test in `admin-console-ui/src/components/Layout.test.tsx` — renders 5–6 top-level destinations, not the old 13 (SC-002)
- [x] T011 [P] [US1] Dev-mode gating test in `admin-console-ui/src/components/nav/SectionNav.test.tsx` — a `requiresDevMode` view/section is hidden from sidebar and sub-tabs when dev mode is off, shown when on, and a deep link to a gated view while off falls back to the section default (FR-014, quickstart V7)

### Implementation for User Story 1

- [x] T012 [US1] Populate `NAV_SECTIONS` in `navModel.ts` — Monitor (overview/pipeline/metrics/live, default pipeline), Automation (workflows/agents/policy, default workflows), Configuration (integrations/ai/channels, default integrations), Repos & Apps (test-repo/apps, default test-repo), plus Review Queue as a single-view top-level entry; set `purpose` per view from data-model.md
- [x] T013 [US1] Populate `ROUTE_REDIRECTS` in `navModel.ts` with the full old→new map from `contracts/navigation-model.md` (incl. `/build-pipeline`,`/production-pipeline` → `/monitor/pipeline`)
- [x] T014 [US1] Wire Monitor view element refs in `navModel.ts` (no page-internal changes): `Dashboard`→overview, `Pipeline`→pipeline, `Observability`→metrics, `LiveSession`→live
- [x] T015 [US1] Wire Automation (`WorkflowViewer`→workflows, `AgentBuilder`→agents), Repos & Apps (`RepoTestRunner`→test-repo, `AppsRegistry`→apps), and Configuration (`WatcherManager`→integrations, `NotificationRoutes`→channels) view element refs in `navModel.ts`
- [x] T016 [US1] Add Review Queue (`StopEventQueue`) as a first-class top-level destination and a persistent Help/`UserGuide` entry outside the work sections (FR-010, FR-016)

**Checkpoint**: 5–6 grouped sections render; every page reachable in its new home; all old URLs resolve; gating intact. **MVP complete — deployable.**

---

## Phase 4: User Story 3 — No setting has two homes (Priority: P1)

**Goal**: Dissolve the ambiguous Runtime tab — move workflow policy to Automation → Policy, and make a dedicated Configuration → AI view the single home for AI/LLM settings (A1).

**Independent Test**: There is no "Runtime" destination; policy controls live under `/automation/policy`; `AiSettingsPanel` renders under `/configuration/ai` only — absent from Integrations and everywhere else (quickstart V4, SC-003).

### Tests for User Story 3 ⚠️ (write first, must FAIL)

- [x] T017 [P] [US3] AI single-home test in `admin-console-ui/src/components/config/AiSettingsPanel.test.tsx` (+ routing assertion) — `AiSettingsPanel` mounts under `/configuration/ai` only; absent from `/configuration/integrations` (WatcherManager), `/automation/policy`, and elsewhere (INV-3, FR-006)
- [x] T018 [P] [US3] No-Runtime test in `admin-console-ui/src/components/nav/navModel.test.ts` — no section/view labeled "Runtime"; a `policy` view exists at `/automation/policy` (INV-7, FR-005/FR-007)

### Implementation for User Story 3

- [x] T019 [US3] Create `admin-console-ui/src/pages/AutomationPolicy.tsx` from the conversation-policy controls in `Runtime.tsx` (response/escalation SLAs, auto-reject, re-open, multi-response, SimHITL toggles), preserving the existing read-modify-write over `conversation_policy` (must not clobber `ai_runtime`)
- [x] T020 [US3] Delete `admin-console-ui/src/pages/Runtime.tsx` and its `/runtime` route; remove the now-orphaned embedded `AiSettingsPanel` usage; ensure no import references the deleted page
- [x] T021 [US3] Make Configuration → AI a dedicated view at `/configuration/ai` mounting `AiSettingsPanel` directly, and **remove the AI tab from `WatcherManager.tsx`** (Integrations) so AI has exactly one home (FR-006, A1). Point Automation → `policy` at `AutomationPolicy.tsx`

**Checkpoint**: Runtime gone; policy under Automation; AI editable in exactly one place.

---

## Phase 5: User Story 2 — Two people watch the same automation (Priority: P1)

**Goal**: Live is a Monitor view (already re-homed in US1); add HITL-approval attribution so a human action shows who took it. No collaboration machinery.

**Independent Test**: Two sessions on Monitor → Live see the same events within ~5s; an approval shows the acting operator; no presence/locking UI exists (quickstart V8, SC-007).

### Tests for User Story 2 ⚠️ (write first, must FAIL)

- [x] T022 [P] [US2] Live attribution test in `admin-console-ui/src/pages/LiveSession.test.tsx` — a HITL approval event renders the acting operator; automated events render no actor; no presence/shared-control elements present (FR-013)
- [~] T023 [P] [US2] Backend `actor` test — **N/A (no backend change needed).** Attribution reuses the operator already returned on stop events (`responderEmail` from `/api/stops`); no new endpoint/field was added, so there is nothing new to test at the backend. Frontend attribution is covered by T022 (`LiveSession.test.tsx`).

### Implementation for User Story 2

- [~] T024 [US2] Backend `actor` passthrough — **N/A (already provided).** `/api/stops` already returns `responderEmail` (the operator who acted); `LiveSession` now surfaces it directly (T025). No backend change was required.
- [x] T025 [US2] `admin-console-ui/src/pages/LiveSession.tsx`: surface `actor` on HITL events in the feed; confirm the ~3s real-time polling is unchanged and add no presence/locking UI

**Checkpoint**: Paired shared visibility works; approvals are attributed; scope held to observation-only.

---

## Phase 6: User Story 4 — The console feels coherent at a glance (Priority: P2)

**Goal**: Finalize grouping so the operator perceives a small set of coherent sections with related items adjacent.

**Independent Test**: Sidebar shows 5–6 grouped sections; Agents adjacent to Workflows; Test a Repo adjacent to Apps (quickstart V1, V6, SC-002).

### Tests for User Story 4 ⚠️ (write first, must FAIL)

- [x] T026 [P] [US4] Coherence test in `admin-console-ui/src/components/Layout.test.tsx` — exactly 5–6 grouped top-level destinations; within Automation, Agents and Workflows adjacent; within Repos & Apps, Test a Repo and Apps adjacent; single-view sections render without a sub-tab strip

### Implementation for User Story 4

- [x] T027 [US4] Finalize section labels, order, and icons in `navModel.ts` for at-a-glance coherence; confirm Review Queue (single view) renders with no sub-tabs and Help/Assistant sit outside the work sections

**Checkpoint**: Grouping reads as designed, not accreted.

---

## Phase 7: User Story 5 — The assistant composer is comfortable (Priority: P2)

**Goal**: The composer shows its full placeholder and grows with multi-line input. Fully independent of the IA work.

**Independent Test**: Placeholder fully visible; typing 6 lines grows the box to ~4–5 lines then scrolls; Send stays aligned (quickstart V9, SC-008).

### Tests for User Story 5 ⚠️ (write first, must FAIL)

- [x] T028 [P] [US5] Composer test in `admin-console-ui/src/components/chat/ChatPanel.test.tsx` — empty composer shows the full placeholder (min two lines of height, C-1); simulated multi-line input grows height to a clamped max then scrolls (C-2)

### Implementation for User Story 5

- [x] T029 [US5] In `admin-console-ui/src/components/chat/ChatPanel.tsx`, change the composer `<textarea>` (line ~236) to a min-height of two lines and auto-grow to `min(scrollHeight, max)` on input, keeping `resize-none` and Send-button alignment (FR-015, contract `composer-behavior.md`)

**Checkpoint**: Composer is usable; no clipped placeholder.

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: Documentation, cleanup, and full behavioral validation.

- [x] T030 [P] Update the in-app User Guide copy in `admin-console-ui/src/content/admin-console-guide.md` to describe the new sections (Monitor / Review Queue / Automation / Configuration / Repos & Apps)
- [x] T031 [P] Finalize the `CHANGELOG.md` entry with the IA redesign summary (13 → 5–6 sections, Runtime dissolved, AI single home, composer fix)
- [x] T032 Remove dead code: old flat `NAV_LINKS` remnants, unused imports (`Runtime`, `BuildPipeline`/`ProductionPipeline` if fully folded); run typecheck + lint clean
- [ ] T033 Run `quickstart.md` V1–V10 against the running app and record pass/fail (Article X behavioral proof, SC-001…SC-009) — **DEFERRED**: requires launching the app + a two-browser paired-session check (V8); not runnable headless in this session. Automated coverage for V1–V7/V9/V10 is green via the new unit/integration tests; V8's live two-session timing still needs a manual pass.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: no dependencies.
- **Foundational (Phase 2)**: depends on Setup; **blocks US1–US4** (US5 is independent and may start any time after Setup).
- **US1 (Phase 3)**: depends on Foundational. The MVP.
- **US3 (Phase 4)**: depends on US1 (needs the populated sections/routes to re-home policy + assert AI single-home).
- **US2 (Phase 5)**: depends on US1 (Live view must exist); backend tasks T023/T024 can start in parallel with US1.
- **US4 (Phase 6)**: depends on US1 (polishes the populated model).
- **US5 (Phase 7)**: independent — only needs Setup.
- **Polish (Phase 8)**: depends on all targeted stories complete.

### User Story Dependencies

- US1 (P1) → foundation only; the substrate other stories build on.
- US3 (P1) → builds on US1's structure; independently testable (AI single-home, no Runtime).
- US2 (P1) → builds on US1's Live view; independently testable (attribution); backend half parallelizable.
- US4 (P2) → builds on US1; independently testable (coherence/adjacency).
- US5 (P2) → fully independent; independently testable (composer).

### Within Each User Story

- Tests written and FAILING before implementation (Article V).
- Model/data (`navModel.ts`) before consumers; consumers before integration.
- Story complete and its checkpoint validated before moving on.

### Parallel Opportunities

- Setup: T001, T002 in parallel.
- Foundational: T004 parallel with T003; T005/T006/T007 follow the types.
- US1 tests T008–T011 in parallel; **T012–T015 are sequential** (all edit `navModel.ts`).
- US5 (T028–T029) can run start-to-finish in parallel with the entire IA track (different files).
- US2 backend (T023 test, T024 impl) parallel with US1 frontend work.
- Polish: T030, T031 in parallel.

---

## Parallel Example: User Story 1

```bash
# Launch US1 tests together (must fail first):
Task: "navModel content test in admin-console-ui/src/components/nav/navModel.test.ts"
Task: "Routing redirect test in admin-console-ui/src/App.test.tsx"
Task: "Layout grouped-sidebar test in admin-console-ui/src/components/Layout.test.tsx"
Task: "Dev-mode gating test in admin-console-ui/src/components/nav/SectionNav.test.tsx"

# Then populate/wire the model SEQUENTIALLY (same file navModel.ts):
#   T012 → T013 → T014 → T015
```

---

## Implementation Strategy

### MVP First (User Story 1 only)

1. Phase 1 Setup → Phase 2 Foundational (the data-driven nav/route mechanism).
2. Phase 3 US1: populate the model, re-home pages, add redirects, preserve gating.
3. **STOP and VALIDATE**: quickstart V1/V5/V7/V10 — 5–6 sections, no dead links, gating intact, nothing lost.
4. Deploy/demo: this alone fixes the core "flow doesn't make sense" complaint.

### Incremental Delivery

1. Foundation + US1 → MVP (grouped, findable, no broken links).
2. US3 → dissolve Runtime / single AI home → demo.
3. US2 → paired visibility + attribution → demo.
4. US4 → coherence polish → demo.
5. US5 → composer fix (can ship any time; independent).
6. Polish → docs + quickstart sign-off.

### Parallel Team Strategy

- Dev A: Foundational → US1 (the substrate).
- Dev B: US5 composer fix immediately (independent), then US3 after US1.
- Dev C: US2 backend `actor` passthrough early, frontend after US1's Live view lands.

---

## Notes

- [P] = different files, no incomplete-task dependency.
- Re-homing tasks must **not** alter page internals (spec Out of Scope) — only the route/model location changes. The two exceptions that *do* change internals are intentional: removing the AI tab from `WatcherManager` (T021) and extracting policy from `Runtime` (T019).
- Dev-mode gating (`DevModeContext`) must survive regrouping — tested in T011, validated in quickstart V7 (FR-014).
- Never commit `team.env` or secrets; `AiSettingsPanel` keeps the `__KEY_STORED__` sentinel round-trip (Article IX).
- Commit after each task or logical group; open the PR once US1 (MVP) is green.
