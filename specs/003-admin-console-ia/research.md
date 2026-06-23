# Phase 0 Research: Admin Console IA Redesign

This feature is an IA/flow reorganization over an existing React Router app. There were no open `NEEDS CLARIFICATION` markers in Technical Context (the one spec-level clarification — collaboration depth — was resolved before planning). Research below records the binding design decisions and the framework-first findings that keep us from rebuilding anything.

---

## R1 — How to express grouped navigation without a custom router

**Decision**: Use **React Router v6 nested routes** with a single **declarative nav model** (`navModel.ts`) as the source of truth, consumed by both the sidebar (`Layout.tsx`) and the route table (`App.tsx`). Section pages are **shell components** that render a sub-view tab strip plus an `<Outlet/>` for the active view.

**Rationale**: React Router already provides hierarchical routing, active-link state (`NavLink`/`useMatch`), index routes, and `Navigate` redirects. The flat `NAV_LINKS` array and flat `<Routes>` are simply restructured into a `sections[]` shape. This satisfies Article VII (Framework-First) — no hand-rolled router, no custom tab-state store; nav is data, routing is the framework.

**Alternatives considered**:
- *A custom tab/state manager for sections* — rejected: re-implements routing the framework already does; violates Framework-First.
- *Keep flat routes, only group the sidebar visually* — rejected: the URL would still be flat (`/observability`), so deep links wouldn't reflect the section model and "one place to monitor" wouldn't hold; sub-views couldn't share a section shell.
- *A separate top-level route per old page plus a parallel grouping map* — rejected: two sources of truth (routes vs grouping) drift; FR-011/FR-017 want one map.

## R2 — Final section model (answers the spec's Design Decisions D1–D6)

**Decision**: Five primary destinations — **four multi-view grouped sections** (Monitor, Automation, Configuration, Repos & Apps) **plus the single-view Review Queue** — with the Assistant dock and Help/User Guide reachable persistently (→ 5–6 visible top-level items).

| # | Section (working name) | Views | Owns the goal |
|---|------------------------|-------|---------------|
| 1 | **Monitor** | Overview · Pipeline · Metrics · Live | "What is happening / what happened" |
| 2 | **Review Queue** | (single) | "What needs my decision now" (action inbox) |
| 3 | **Automation** | Agents · Workflows · Policy | "Define and inspect the automation" |
| 4 | **Configuration** | Integrations · AI · Channels | "Connect and configure the system" |
| 5 | **Repos & Apps** | Test a Repo · Apps | "Run external code on demand" |
| — | **Assistant** (dock) + **User Guide** (help) | persistent | Author + learn |

**Rationale**: Directly realizes D1 (Live becomes a Monitor view, not a peer), D3 (Agents+Workflows together), D4 (Runtime dissolved; policy→Automation, AI→Config only), D5 (the four activity surfaces consolidated; configure-vs-monitor split preserved because Monitor is read and Configuration is write), and D6 (Channels under Config; Test-a-Repo+Apps together; Review Queue stays first-class; help persistent).

**Alternatives considered**:
- *Folding Review Queue into Monitor* — rejected: it is an **action** surface (approve/reject), not passive monitoring; operators come specifically to clear it; collapsing it would bury the console's most time-sensitive task.
- *Putting Policy under Configuration instead of Automation* — rejected: policy (SLAs/escalation/auto-reject/SimHITL) governs *how workflows run*, so it reads more naturally beside Workflows; Configuration stays "connect external systems + AI."
- *Keeping a separate top-level Dashboard* — rejected: Dashboard becomes Monitor → Overview (the at-a-glance view), removing one of the four redundant activity surfaces.

## R3 — Default view per section (index routes)

**Decision**: Each section's index route renders its most-used view: Monitor → **Pipeline** (the work-status view operators check most; Overview is a peer quick-glance), Automation → **Workflows**, Configuration → **Integrations**, Repos & Apps → **Test a Repo**.

**Rationale**: Index routes give a section a sensible landing without an extra click. Pipeline (not Overview) is Monitor's default because work-item status is the most frequent question; Overview remains a one-click peer. (This default is a tunable choice, not a hard requirement — see quickstart.)

**Alternatives considered**: Monitor → Overview as default — viable; deferred to Overview-as-peer because the user's mental model centers on the Pipeline.

## R4 — Backward-compatible routes (FR-012, no dead links)

**Decision**: Keep every existing path working via `<Route path="/old" element={<Navigate to="/new" replace/>}>`. Mapping:

| Old path | New path |
|----------|----------|
| `/` | `/monitor` (index → Pipeline) — `/` stays Monitor landing |
| `/pipeline` | `/monitor/pipeline` |
| `/observability` | `/monitor/metrics` |
| `/live` | `/monitor/live` |
| `/runtime` | `/automation/policy` (policy half) |
| `/workflows` | `/automation/workflows` |
| `/agents` | `/automation/agents` |
| `/watchers` | `/configuration/integrations` |
| `/routes` | `/configuration/channels` |
| `/test-repo` | `/repos-apps/test-repo` |
| `/apps` | `/repos-apps/apps` |
| `/approvals` | `/review-queue` |
| `/guide` | `/guide` (unchanged; reachable persistently) |
| `/build-pipeline`, `/production-pipeline` | `/monitor/pipeline` (legacy detail pages folded into Pipeline view) |

**Rationale**: Bookmarks, in-app links, and any external references keep resolving. `replace` avoids polluting history. The AI half of old `/runtime` is intentionally **not** redirected to a duplicate — operators looking for AI settings find them in Configuration → AI (the single home); the policy half owns the `/runtime` redirect since that was Runtime's distinctive content.

**Alternatives considered**: Deleting old routes — rejected outright (FR-012). Redirecting `/runtime` to a combined page — rejected: would recreate the dual-concern ambiguity we're removing.

## R5 — Re-homing pages without rewriting them

**Decision**: Move page components under section shells via nested routes; **do not change page internals**. The shell renders `<SectionNav/>` (sub-view tabs from the nav model) and an `<Outlet/>`. Pages that were standalone (`Pipeline`, `Observability`, `LiveSession`, `Dashboard`, `AgentBuilder`, `WorkflowViewer`, `RepoTestRunner`, `AppsRegistry`, `WatcherManager`, `NotificationRoutes`) render unchanged inside the outlet.

**Rationale**: Spec Out-of-Scope forbids rebuilding page internals; this keeps the diff to routing + a thin shell. Risk is low and reversible.

**The one dissolved page — `Runtime.tsx`**: its **policy controls** (response/escalation SLAs, auto-reject, re-open, multi-response, SimHITL toggles) are extracted into an **Automation → Policy** view; its embedded `AiSettingsPanel` is **removed** (the identical panel already lives in `WatcherManager` Config → AI). Because `AiSettingsPanel` already does read-modify-write over `runtime.ai_runtime` while preserving `conversation_policy`, and the Policy view will read-modify-write `conversation_policy` while preserving `ai_runtime`, the two halves stay non-clobbering exactly as the two tabs do today — we are separating them by location, not changing their persistence contract.

**Alternatives considered**: Leaving the AI panel on both surfaces — rejected: that *is* the duplication defect (FR-006). Leaving Runtime intact as a hidden route — rejected: a hidden dual-concern page re-introduces confusion and a second AI home.

## R6 — AI settings single home (FR-006)

**Decision (A1 resolved)**: AI/LLM settings live in **one** place — a **dedicated Configuration → AI view** at `/configuration/ai` that mounts `AiSettingsPanel` directly, as a peer of Integrations and Channels. Two copies are removed: the Runtime page's embedded panel **and** the AI tab inside `WatcherManager` (Integrations). So `AiSettingsPanel` mounts under exactly one path.

**Rationale**: The original "keep it in the WatcherManager AI tab" idea left AI reachable from both `/configuration/integrations` (the tab) and a notional `/configuration/ai` view — two doors again, and unverifiable as "exactly one place." Promoting AI to its own Configuration view and deleting the WatcherManager tab makes the single-home guarantee literal and testable.

**Verification**: A test asserts `AiSettingsPanel` renders under `/configuration/ai` only, and is absent from `/configuration/integrations`, `/automation/policy`, and elsewhere (INV-3, SC-003).

**Alternatives considered**: AI as a tab inside Integrations (no separate view) — rejected: keeps two reachable paths and contradicts the nav model's peer-view listing (Integrations · AI · Channels).

## R7 — Activity attribution for paired testing (FR-013, shared visibility only)

**Decision**: Surface the **operator who took a HITL approval** on the corresponding Live-feed event, reusing the identity the Review Queue already records on stop events. **No** presence indicators, shared/locked controls, or conflict handling are added.

**Rationale**: The resolved clarification scopes collaboration to shared real-time visibility into automation; approvals are the only human action and their actor is already persisted. This is read-side surfacing — at most a field passed through an existing live-activity endpoint, no new storage, no new identity system.

**Alternatives considered**: Building presence/locking — explicitly out of scope (the tool models observation of automation, not user-to-user collaboration). Attributing every event to a person — rejected: automated events have no person; only HITL approvals do.

## R8 — Assistant composer sizing (FR-015)

**Decision**: Change the composer textarea in `ChatPanel.tsx` from a clipped single-row input to one that (a) shows its full placeholder, and (b) auto-grows with input up to a max height (~4–5 lines) before internal scroll. Today it is `rows={1} … max-h-32 resize-none`; the two-line placeholder ("Ask anything, or describe what to build…") clips because one row can't show both lines.

**Rationale**: The assistant is the primary authoring surface; a composer that hides its own prompt undermines that role. Auto-grow is a small, well-known textarea pattern (set height to `scrollHeight` on input, clamped to a max), no new dependency.

**Alternatives considered**: Just bumping to `rows={2}` — partial: fixes the clipped placeholder but not multi-line growth; we do both (min two lines + grow to cap). A rich editor component — rejected: over-engineering for a prompt box (Framework-First/Article XI restraint).

---

## Resolved unknowns summary

| Unknown | Resolution |
|---------|-----------|
| Grouping mechanism | React Router nested routes + declarative nav model (R1) |
| Section/view taxonomy | 5 sections + Review Queue (R2) |
| Section landing views | Index routes per section (R3) |
| Old-link compatibility | `Navigate` redirects for all old paths (R4) |
| Page rewrite risk | Re-home only; internals untouched (R5) |
| AI duplication | Single home in Configuration → AI; delete Runtime copy (R6) |
| Collaboration depth | Shared visibility + approval attribution only (R7) |
| Composer defect | Full placeholder + auto-grow to cap (R8) |
