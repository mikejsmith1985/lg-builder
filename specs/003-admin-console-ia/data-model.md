# Phase 1 Data Model: Admin Console IA Redesign

This feature introduces **no new persisted data**. The "model" here is the **client-side declarative navigation model** plus the **capability map** that proves nothing is lost (FR-017). The only runtime data touched is an existing field (the operator on a HITL approval) surfaced on an existing activity event.

---

## Entity: NavSection

A top-level grouped destination in the sidebar.

| Field | Type | Rules |
|-------|------|-------|
| `id` | string | kebab-case, unique (e.g. `monitor`, `automation`). Used in the URL segment. |
| `label` | string | Human label shown in the sidebar (e.g. "Monitor"). |
| `icon` | string | Glyph (matches existing `NAV_LINKS` icon style). |
| `basePath` | string | `/<id>` (e.g. `/monitor`). |
| `views` | NavView[] | One or more; if exactly one, the section renders that view directly (no sub-tab strip). |
| `defaultViewId` | string | The view rendered by the section's index route (R3). Must reference a member of `views`. |
| `requiresDevMode` | boolean | If true, the whole section is hidden unless dev mode is on (default false). |

**Validation**: `defaultViewId` ∈ `views[].id`; `id` unique across sections; every `view.path` unique across the whole model.

## Entity: NavView

A sub-destination within a section.

| Field | Type | Rules |
|-------|------|-------|
| `id` | string | kebab-case, unique within its section (e.g. `pipeline`, `live`). |
| `label` | string | Sub-tab label (e.g. "Live"). |
| `path` | string | Full route, `<section.basePath>/<id>` (e.g. `/monitor/live`). |
| `element` | component ref | The re-homed page component rendered in the section `<Outlet/>`. |
| `requiresDevMode` | boolean | If true, the view's sub-tab is hidden unless dev mode is on (e.g. SimHITL policy bits). Default false. |
| `purpose` | string (one line) | Single distinct primary purpose — used to assert FR-011 (no two destinations overlap). |

**Validation**: no two `NavView.purpose` values describe the same primary purpose (FR-011 / SC-004); `path` resolves to a real route in `App.tsx`.

## Entity: RouteRedirect

A backward-compatibility mapping from an old flat path to its new owning view (FR-012).

| Field | Type | Rules |
|-------|------|-------|
| `from` | string | An old path that exists today (e.g. `/observability`). |
| `to` | string | The new owning path (e.g. `/monitor/metrics`). |
| `replace` | boolean | Always true (don't pollute history). |

**Validation**: every path currently present in today's `App.tsx` `<Routes>` appears as either a live `NavView.path`, a `RouteRedirect.from`, or the unchanged `/guide` — no current path is left unmapped (SC-006).

## Entity: CapabilityMap (proof artifact, not code)

The explicit one-to-one mapping from each of today's destinations to its new home — the evidence for FR-017 / SC-005.

| # | Today (label · route · file) | New location | Notes |
|---|------------------------------|--------------|-------|
| 1 | Dashboard · `/` · Dashboard.tsx | Monitor → Overview (`/monitor/overview`) | At-a-glance view |
| 2 | Pipeline · `/pipeline` · Pipeline.tsx | Monitor → Pipeline (`/monitor/pipeline`) | Section default |
| 3 | Observability · `/observability` · Observability.tsx | Monitor → Metrics (`/monitor/metrics`) | Health/HITL metrics |
| 4 | Live Session · `/live` · LiveSession.tsx | Monitor → Live (`/monitor/live`) | Real-time feed + approval attribution |
| 5 | Review Queue · `/approvals` · StopEventQueue.tsx | Review Queue (`/review-queue`) | Stays first-class |
| 6 | Agents · `/agents` · AgentBuilder.tsx | Automation → Agents (`/automation/agents`) | |
| 7 | Workflows · `/workflows` · WorkflowViewer.tsx | Automation → Workflows (`/automation/workflows`) | Section default |
| 8 | Runtime (policy half) · `/runtime` · Runtime.tsx | Automation → Policy (`/automation/policy`) | SLAs/escalation/auto-reject/SimHITL |
| 9 | Runtime (AI half) · `/runtime` · Runtime.tsx | Configuration → AI (`/configuration/ai`) | Capability **kept**; the *duplicate* embedded panel is removed (FR-006) |
| 10 | Config · `/watchers` · WatcherManager.tsx | Configuration → Integrations (`/configuration/integrations`) | Internal AI tab **removed**; AI now a dedicated `/configuration/ai` view (A1) — sole AI home |
| 11 | Channels · `/routes` · NotificationRoutes.tsx | Configuration → Channels (`/configuration/channels`) | |
| 12 | Test a Repo · `/test-repo` · RepoTestRunner.tsx | Repos & Apps → Test a Repo (`/repos-apps/test-repo`) | Section default |
| 13 | Apps · `/apps` · AppsRegistry.tsx | Repos & Apps → Apps (`/repos-apps/apps`) | |
| 14 | User Guide · `/guide` · UserGuide.tsx | Help (`/guide`, persistent entry) | Out of primary work nav |
| 15 | Build/Production Pipeline · `/build-pipeline`,`/production-pipeline` | Monitor → Pipeline | Legacy detail routes folded |

**Coverage check**: 13 visible destinations (+2 legacy routes) → all mapped; 0 capabilities dropped; the only deletion is the *duplicate* AI panel (row 9), which is a removal of redundancy, not a capability.

## Entity: ActivityEvent (existing — one field surfaced)

The Live feed item (repo-test run / workflow log / HITL checkpoint). **No schema change**; one already-stored field is surfaced.

| Field | Type | Change |
|-------|------|--------|
| `kind` | enum (repo_test, workflow_log, hitl) | unchanged |
| `timestamp` | ISO datetime | unchanged |
| `summary` | string | unchanged |
| `actor` | string \| null | **surfaced** — for `hitl` approval events, the operator who approved (already recorded on the stop event by the Review Queue). Null for automated events. |

**Validation**: `actor` is populated only for human HITL actions; automated events keep `actor = null` (R7). No presence/collaboration fields are added.

---

## State / flow notes

- The nav model is **static** (module constant) — no runtime mutation, no persistence, no migration.
- Dev-mode gating is enforced by reading the existing `DevModeContext`; gated sections/views are filtered out of both the sidebar render and (defensively) guarded at the route so a deep link to a gated view while dev mode is off resolves to the section default (FR-014).
- No `ALTER TABLE`, no new store methods, no new endpoints required for the IA change; the only backend touch is read-side passthrough of `actor` on the live-activity response if not already present.
