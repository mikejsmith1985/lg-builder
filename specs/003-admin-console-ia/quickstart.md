# Quickstart: Verifying the Admin Console IA Redesign

This guide proves the feature works **by behavior** (Article X), not by "it compiles." It maps each check to a success criterion. Run against the admin console (`admin-console-ui`) with the backend (`workflow-poc`) available.

## Prerequisites

- `admin-console-ui` dependencies installed; dev server runnable (`npm run dev`) or the built bundle served by the backend.
- Dev mode known (toggle is `Ctrl+Shift+Z`); test both states for gating checks.
- Two browser sessions available for the paired-visibility check.

## Setup

```bash
# from repo root
cd admin-console-ui
npm install
npm run dev        # serves the console locally
# (backend) ensure workflow-poc API is reachable for live activity + approvals
```

## Verification scenarios

### V1 — Five to six grouped sections, not 13 flat tabs (FR-001, SC-002)

1. Open the console.
2. **Expect** the sidebar shows grouped sections: **Monitor, Review Queue, Automation, Configuration, Repos & Apps** (+ persistent Help/Assistant), not 13 ungrouped items.
3. **Pass** when top-level destinations number 5–6.

### V2 — One place to monitor; Live is a view, not a peer tab (FR-002/FR-003)

1. Click **Monitor**.
2. **Expect** sub-views: **Overview · Pipeline · Metrics · Live**. Pipeline is the landing view.
3. Open **Live**; **expect** the real-time feed (the former Live Session), clearly marked real-time/ephemeral, distinct from the durable Pipeline view.
4. **Pass** when Dashboard, Pipeline, Observability, and Live Session are all reachable only as Monitor views (no separate top-level tabs).

### V3 — Agents + Workflows together (FR-004)

1. Click **Automation**.
2. **Expect** sub-views **Workflows · Agents · Policy**, adjacent.
3. **Pass** when Agents and Workflows are reached from one section, not two unrelated tabs.

### V4 — Runtime dissolved; policy moved; AI has one home (FR-005/FR-006/FR-007, SC-003)

1. Confirm there is **no** top-level "Runtime" destination.
2. Go to **Automation → Policy**; **expect** SLAs, escalation, auto-reject, re-open, multi-response, and SimHITL controls.
3. Go to **Configuration → AI**; **expect** the AI/LLM settings (provider, model, key, prompt, temperature).
4. Search the whole console for the AI **model** field; **expect** it in exactly one place (Configuration → AI), nowhere else.
5. **Pass** when policy lives under Automation, AI lives only in Configuration, and no "Runtime" tab exists.

### V5 — No dead links; old bookmarks resolve (FR-012, SC-006)

Visit each old URL and confirm it lands on the new view:

| Visit | Lands on |
|-------|----------|
| `/pipeline` | Monitor → Pipeline |
| `/observability` | Monitor → Metrics |
| `/live` | Monitor → Live |
| `/runtime` | Automation → Policy |
| `/workflows` | Automation → Workflows |
| `/agents` | Automation → Agents |
| `/watchers` | Configuration → Integrations |
| `/routes` | Configuration → Channels |
| `/test-repo` | Repos & Apps → Test a Repo |
| `/apps` | Repos & Apps → Apps |
| `/approvals` | Review Queue |

**Pass** when all 11 resolve with no 404.

### V6 — Repos & Apps grouped; Channels under Config; Review Queue first-class (FR-008/FR-009/FR-010)

1. **Repos & Apps** shows **Test a Repo** and **Apps** adjacent.
2. **Channels** appears under **Configuration**, not as its own top-level tab.
3. **Review Queue** is still a direct top-level destination.
4. **Pass** when all three hold.

### V7 — Gating preserved after regrouping (FR-014)

1. With dev mode **off**, confirm dev-only capabilities (SimHITL controls, Test tab, agent creation) are hidden in their new homes.
2. Toggle dev mode **on** (`Ctrl+Shift+Z`); confirm they appear.
3. Deep-link to a dev-gated view with dev mode off; **expect** a graceful fallback to the section default (no exposure).
4. **Pass** when gating behaves exactly as before the redesign.

### V8 — Paired shared visibility + approval attribution (FR-013, SC-007)

1. Start a repo test or a run that produces a HITL checkpoint.
2. Open **Monitor → Live** in **two** browser sessions.
3. **Expect** both sessions show the same events within ~5 seconds.
4. Approve the HITL item (Review Queue); **expect** the Live event shows the **operator who approved**.
5. **Expect** no presence indicators, no shared/locked controls (out of scope by design).
6. **Pass** when both see the same stream and the approval is attributed.

### V9 — Assistant composer comfortable (FR-015, SC-008)

1. Open the assistant dock.
2. **Expect** the full placeholder "Ask anything, or describe what to build…" is visible, not clipped.
3. Type 6 lines; **expect** the box grows to ~4–5 lines then scrolls internally; Send stays aligned.
4. **Pass** when the placeholder is whole and the box auto-grows to a cap.

### V10 — Nothing lost (FR-017, SC-005)

Walk the CapabilityMap (data-model.md): for each of the 13 original destinations, confirm it exists in exactly one new location. **Pass** when all 13 are present and the only removed item is the duplicate AI panel.

## Expected outcome

All V1–V10 pass → the console presents 5–6 coherent sections, no setting has two homes, no old link breaks, gating and shared visibility behave as specified, and the assistant composer is usable. This satisfies SC-001 through SC-009.
