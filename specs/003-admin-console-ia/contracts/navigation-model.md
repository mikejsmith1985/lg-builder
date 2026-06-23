# Contract: Navigation Model (section → view) + Redirect Map

This is the **UI navigation contract** the redesign must satisfy. It is the single source of truth consumed by `Layout.tsx` (sidebar) and `App.tsx` (routes). Shape is illustrative TypeScript; the binding part is the structure, the paths, the redirects, and the invariants.

## Shape

```ts
// components/nav/navModel.ts — single source of truth for sidebar + routes
export interface NavView {
  id: string;            // kebab, unique within section
  label: string;         // sub-tab label
  path: string;          // `${section.basePath}/${id}`
  element: React.ReactNode;
  requiresDevMode?: boolean;
  purpose: string;       // one-line distinct primary purpose (FR-011)
}

export interface NavSection {
  id: string;            // kebab, unique
  label: string;
  icon: string;
  basePath: string;      // `/${id}`
  views: NavView[];
  defaultViewId: string; // index route target; must be a member of views
  requiresDevMode?: boolean;
}

export const NAV_SECTIONS: NavSection[];        // the model
export const ROUTE_REDIRECTS: { from: string; to: string }[];  // FR-012
```

## The model (binding)

| Section | basePath | Views (id → label → path) | default |
|---------|----------|---------------------------|---------|
| Monitor | `/monitor` | `overview`→Overview→`/monitor/overview` · `pipeline`→Pipeline→`/monitor/pipeline` · `metrics`→Metrics→`/monitor/metrics` · `live`→Live→`/monitor/live` | `pipeline` |
| Review Queue | `/review-queue` | (single view, no sub-tabs) | — |
| Automation | `/automation` | `workflows`→Workflows→`/automation/workflows` · `agents`→Agents→`/automation/agents` · `policy`→Policy→`/automation/policy` | `workflows` |
| Configuration | `/configuration` | `integrations`→Integrations→`/configuration/integrations` · `ai`→AI→`/configuration/ai` · `channels`→Channels→`/configuration/channels` | `integrations` |
| Repos & Apps | `/repos-apps` | `test-repo`→Test a Repo→`/repos-apps/test-repo` · `apps`→Apps→`/repos-apps/apps` | `test-repo` |

Notes:
- **Configuration → AI** (`/configuration/ai`) is a **dedicated view that mounts `AiSettingsPanel` directly** — a peer of Integrations and Channels. The AI **tab is removed from `WatcherManager`** (Integrations) so the AI/LLM settings render in exactly one place (FR-006). This is the resolved design for A1; the alternative (AI as a tab inside Integrations) was rejected because it would leave AI reachable from two paths and make INV-3 unverifiable.
- **Top-level destinations**: **4 multi-view sections** (Monitor, Automation, Configuration, Repos & Apps) **+ Review Queue** (single-view) = **5 primary destinations**; **Help / User Guide** (`/guide`) and the **Assistant** dock are persistent entries outside the work sections (→ 5–6 visible top-level items, satisfying SC-002).

## Redirect map (binding — FR-012)

```
/                       → Monitor landing (index → /monitor/pipeline)
/pipeline               → /monitor/pipeline
/observability          → /monitor/metrics
/live                   → /monitor/live
/runtime                → /automation/policy
/workflows              → /automation/workflows
/agents                 → /automation/agents
/watchers               → /configuration/integrations
/routes                 → /configuration/channels
/test-repo              → /repos-apps/test-repo
/apps                   → /repos-apps/apps
/approvals              → /review-queue
/build-pipeline         → /monitor/pipeline
/production-pipeline    → /monitor/pipeline
/guide                  → /guide (unchanged)
```

## Invariants (must hold — testable)

- **INV-1 (FR-001/SC-002)**: there are **4 multi-view work sections** (Monitor, Automation, Configuration, Repos & Apps) **+ Review Queue** (single-view) = **5 primary destinations**, plus a persistent Help/Guide entry → **5–6 visible top-level items**; never the old flat 13.
- **INV-2 (FR-011/SC-004)**: every `NavView.purpose` is unique — no two views (or sections) share a primary purpose.
- **INV-3 (FR-006/SC-003)**: the `AiSettingsPanel` renders under exactly one path — `/configuration/ai` — and is absent from `/configuration/integrations` (WatcherManager), `/automation/policy`, and everywhere else.
- **INV-4 (FR-012/SC-006)**: every `from` in the redirect map resolves to a live `to`; no old path 404s.
- **INV-5 (FR-014)**: a `requiresDevMode` section/view is absent from the sidebar and not directly routable when dev mode is off (deep link falls back to the section default).
- **INV-6 (FR-017/SC-005)**: every row of the CapabilityMap (data-model.md) has exactly one live destination; the only removed item is the duplicate AI panel.
- **INV-7 (FR-005)**: workflow policy controls render under `/automation/policy`; no destination is named "Runtime".

## Consumer contract

- `Layout.tsx` renders the sidebar by mapping `NAV_SECTIONS` (filtered by dev mode), with Review Queue and a persistent Help/Assistant entry. Active section is derived from `location.pathname` via `basePath` prefix match (as the current `SidebarNavLink` already does).
- Section shells render a `<SectionNav/>` (the section's `views`, dev-mode filtered) + `<Outlet/>`. A section with a single view renders that view with no sub-tab strip.
- `App.tsx` builds `<Route>` trees from `NAV_SECTIONS` (parent route per section with index + per-view child routes) and appends `ROUTE_REDIRECTS` as `<Route element={<Navigate to=… replace/>}>`.
