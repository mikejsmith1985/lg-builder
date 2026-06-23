# Admin Console — Capabilities & User Manual

> The Admin Console is the human control plane for the AI-augmented SDLC
> workflow POC. It is where a human operator configures the integrations, watches
> the AI drive an idea from a raw ServiceNow incident all the way to a deployed,
> monitored production service, and steps in at Human-in-the-Loop (HITL)
> checkpoints to approve, modify, or reject the AI's work.

This guide is written for a technical project manager or operator — not a
developer. It explains **what the Admin Console can do** (capabilities) and **how to
use it** (a page-by-page manual), then documents the workflow lifecycle, the
configuration surface, and how the system is deployed.

---

## 1. What the Admin Console is

The Admin Console is a React single-page app (Vite) backed by a FastAPI service
(`admin_console_api.py`) and a SQLite store. It is the operator surface for the
SDLC workflow (Intake → Build → Deploy) plus a standalone production monitoring
watcher:

| Workflow | What it does | Driven by |
|----------|--------------|-----------|
| **Intake** | Normalizes a raw ServiceNow incident, validates it against a Definition of Ready (DoR), asks the Product Owner clarifying questions when needed, and creates a developer-ready Jira issue. | `continuous_live_runner.py` |
| **Build** | Assigns a developer, generates an AI implementation plan, pauses for a developer PR and a PR review, then merges and deploys the artifact. **Deploy is the workflow's deterministic terminal** — the Jira issue is moved to Done and the originating ServiceNow ticket is closed. | `build_workflow_runner.py` |
| **Production monitoring** (watcher, not a chained workflow) | Continuously scans the live deployment for defects via a monitoring provider (Azure App Insights, or a simulator) and, on a detected defect, **raises a new ServiceNow incident** — which re-enters Intake as its own bounded run. A production defect is just another intake; it is not part of the original ticket's lifecycle. | `production_monitoring_trigger.py` (hosted by `continuous_live_runner.py`) |

Intake is **event-driven**: a ServiceNow Business Rule pushes new incidents to an
in-process receiver (no polling for new tickets). The runner additionally hosts
background watchers — production monitoring, close-the-loop ticket closure, and
Jira↔ServiceNow sync — which it advances on each cycle, and it resumes any
HITL-answered runs. The console never blocks the runners; it configures them,
surfaces their state, and resolves their HITL checkpoints.

### The big picture

```
ServiceNow incident
        │  (Intake runner: normalize → DoR validate)
        ▼
   DoR met? ──no──► HITL checkpoint ──► Product Owner answers (Discord/console) ──► re-validate
        │ yes                                                   (bounded: parks as BLOCKED if unresolvable)
        ▼
   Jira issue created (e.g. SBRO-123)  ← Jira status: In Progress (on PR detected)
        │  (Build runner)
        ▼
   Developer assigned → AI plan → HITL: dev PR → HITL: PR review → merge & deploy
        │                                                             Jira → In Review
        ▼
   Production run → HITL: production verification → monitoring scan (retries up to 3×)
        │
   defect? ──yes──► spawn bug-fix intake (loops back to Build) ──► clean re-deploy
        │ no
        ▼
   PRODUCTION_COMPLETE  (Jira issue → Done and closed)
```

---

## 1a. How the console is organized (navigation)

The sidebar is grouped into a small set of sections, each owning one job. Sub-views
appear as a tab strip at the top of a section's page.

| Section | Views | What it's for |
|---------|-------|---------------|
| **Monitor** | Overview · Pipeline · Metrics · Live | See what's happening / what happened. The **Live** view is a real-time feed for watching automation during paired testing (a HITL approval shows who approved). |
| **Review Queue** | — | Approve or reject pending HITL decisions. Your action inbox. |
| **Automation** | Workflows · Agents · Policy | Inspect workflows, manage the agents they route to, and set conversation **Policy** (SLAs, escalation, auto-reject, SimHITL). |
| **Configuration** | Integrations · AI · Channels | Connect ServiceNow/Jira/GitHub/Runner, set **AI/LLM** settings (their single home), and manage notification channels. |
| **Repos & Apps** | Test a Repo · Apps | Run external code on demand — test any repository, or register/build/run apps. |
| **User Guide** | — | This manual (persistent Help entry). |

Older links still work: `/runtime` → Automation → Policy, `/observability` → Monitor →
Metrics, `/live` → Monitor → Live, `/watchers` → Configuration → Integrations, `/agents`
→ Automation → Agents, `/approvals` → Review Queue, etc. AI/LLM settings live **only** in
Configuration → AI (the old Runtime tab and the Config "AI" tab were removed so there is one home).

---

## 2. Core capabilities

- **The assistant — conversational workspace + focal point** — a built-in chat **dock**
  pinned to the right of every page (collapses to a slim edge rail; never a floating corner
  bubble). It answers questions about any feature in plain English, explains how things work,
  and helps you find and apply pre-built workflow templates. It opens automatically on first
  launch so each teammate connects their own AI key before using the shared URL.
- **Inline onboarding** — on first launch (or any launch before a key is set) the assistant
  guides the operator through choosing an AI provider, loading live models, and verifying
  the connection — all without leaving the page.
- **Playbook #1 — the fixed SDLC flow** — the live workflow (intake → validation →
  gap/HITL on the not-ready path → Jira create → ServiceNow writeback) runs as a single
  validated playbook. The assistant can also apply the built-in templates (Software Feature
  Delivery, Customer Request, Incident Response, BPA Approval) conversationally. The UI is
  where you review, verify, and configure the workflow.
- **Integration configuration** — ServiceNow, Jira, GitHub (both read-only PR
  auto-detection *and* an App-authenticated **write** connector for issue
  create/comment/label/close), the AI provider (Anthropic / OpenAI / Gemini), Langfuse
  observability, and notification channels — each with a one-click "Test connection" /
  "Save & Verify" button that gives a real pass/fail rather than just confirming the save.
- **Human-in-the-Loop queue** — every workflow pause surfaces as a stop event
  the operator can **approve**, **reject**, **modify** (with notes), or
  **reopen**. Build-phase PR review checkpoints also show structured
  Approve / Reject (code issue) / Reject (requirements) buttons.
- **Jira auto-transitions** — the build runner automatically moves the linked
  Jira issue through the board: PR detected → In Progress; build approved /
  deploying → In Review; production complete (clean monitoring) → Done.
- **Multi-platform HITL notifications** — checkpoints are pushed to Discord,
  Microsoft Teams, Slack, or Webex; humans reply in-channel and the reply bridge
  feeds the decision back into the workflow. The bridge accepts both Discord
  threaded replies *and* natural standalone messages ("approved", "verified") in
  the checkpoint channel.
- **Unified Pipeline view** — a single page shows every request as a nested
  timeline from the originating ServiceNow ticket through intake, HITL, Jira
  creation, developer build, and production monitoring. Filter by status to scope
  to items that need attention. Work items stale beyond their expected stage
  duration are flagged with a ⏱ badge. The **Trigger Health Bar** above the filter
  shows live green/amber/red/grey chips for every background trigger. The
  **Close-Loop Status** panel below the work items lists all Jira↔ServiceNow links,
  their DoD block reason (if any), and recently closed tickets.
- **Definition of Done (DoD) gate** — symmetric exit gate to the Definition of
  Ready entry gate. Before the close-the-loop trigger closes the originating
  ServiceNow ticket, it verifies that a merged GitHub PR is linked to the Jira
  issue (and optionally that an LLM acceptance-criteria check passes). If the gate
  fails, the close is deferred and the block reason is posted as a Jira comment and
  shown in the Close-Loop Status panel.
- **Ops alert channel** — set `OPS_WEBHOOK_URL` in the environment and a `poc-ops`
  Discord channel is automatically seeded with `notify_on_trigger_error=true`. Any
  background trigger failure fires an alert there immediately on the first failure
  transition, without touching the HITL (workflow stop) channels.
- **Pluggable production monitoring** — a `simulated` provider for CI/offline
  demos and a real **Azure Application Insights** provider that detects genuine
  `failed_request` telemetry via KQL, with a configurable retry loop (default:
  3 scans, 60 s apart) to catch errors that App Insights ingests with a delay.
- **Built-in test scenarios** — one-click "Ready Path" and "HITL Path" buttons
  create tagged ServiceNow incidents so an operator can exercise the whole chain
  on demand (Config → Test tab).
- **Multi-workflow routing** — named workflow blueprints with field-based routing
  rules route incoming ServiceNow tickets to different pipeline step sequences.
  Rules use `equals`, `not_equals`, `contains`, and `starts_with` operators
  (AND logic; first-match-wins); a default blueprint catches everything else.
- **Observability** — an execution-log timeline plus optional Langfuse tracing of
  every LLM call. Langfuse connectivity is verified live when you save the keys.
- **SimHITL demo mode** — automated Discord "Product Owner" and "Boss" bots that
  answer checkpoints with a real LLM, so the full chain can be demonstrated with
  no human in the loop (POC-only, gated behind `SIM_HITL_MODE=true`).
- **Adjustable text size** — a font-size control (A / Aa / A) in the header lets
  each operator set their preferred reading size (range: −10 to +10 steps from
  the 17 px default); preference is saved per browser.

---

## 3. First-run setup — connecting your AI key

On every launch the app opens the **assistant dock** automatically (right side of the
page). The background dims (spotlight effect) to draw attention to it. For teammates on a
shared URL, this ensures each person connects their **own** AI provider key rather than
inheriting whatever is stored from a previous session.

The inline setup form walks you through three steps:

1. **Choose an AI provider** — Anthropic (Claude), OpenAI (GPT), or Gemini.
2. **Paste your API key and click "Load models"** — the assistant fetches the live
   model list from that provider using the key you just entered. No hardcoded
   names; the dropdown always reflects what's actually available.
3. **Pick a model and click "Connect & start"** — the key is validated against
   the provider, stored obfuscated in SQLite, and never displayed back to you.
   The dock switches to normal chat mode.

**Skip for now** — click this link (or anywhere on the dim backdrop) if you want
to explore the console without connecting a key. The assistant will be in chat mode but
will warn you when it tries to make an AI call.

Once a key is connected, the assistant stays docked across navigation. Collapse it to the
slim edge rail or expand it full-screen using the buttons in its header.

---

## 4. The assistant — your in-app workspace

The assistant is the chat **dock** built into the console and the **focal point** of the
app: it is how you get help with **every feature**, in plain English.

### What the assistant can do

| Task | Example prompt |
|------|---------------|
| Apply a template | "Show me the available templates" |
| Explain any feature | "How does the HITL review queue work?" |
| Explain the pipeline | "Why is my ticket stuck in WAITING_DEV?" |
| Read your setup | "What sources are connected?" |

When the assistant applies a change (like a template), it describes what will change and
asks you to confirm first. Your connection credentials are always preserved.

### Dock modes

| Button | Mode |
|--------|------|
| ⬓ | Docked to the right side (default) — page content sits beside it |
| ⛶ | Full screen — the assistant fills the viewport on a focused, centered column |
| ✕ | Collapse to a slim edge rail (click the rail to reopen) |

### Quick actions

Below the greeting, the assistant shows one-click prompts (e.g. "Show me the workflow
templates", "How does the review queue work?") to get started quickly. Click any to send it immediately.

### How the assistant is powered

The assistant uses whichever AI provider you connected in the onboarding form. It reads your
workflow configuration, the current pipeline state, and this user manual as its source of
truth, then calls tools to make actual changes when you ask. It always describes what it
will change *before* changing it and waits for your confirmation; saving a playbook always
requires your explicit approval.

---

## 5. Page-by-page manual

The left navigation (in order) maps to these pages (route in parentheses).
**Pipeline** is the primary operational view — start here to track any work item.

### Dashboard (`/`)

The landing page. Shows overall system health: count of pending HITL approvals
(amber badge if any), active notification channels, and configured validation
rules. A **Recent Completions** section lists the last 10 fully resolved pipeline
runs so completed work doesn't just disappear.

Quick Actions at the bottom give one-click links to the most common tasks:
Review Approvals, Configure Channels, Configure Runtime, and Configure Sources.

### Runtime (`/runtime`)

The AI + conversation control panel. Configure:

- **AI runtime** — provider, model (populated live from the provider), system
  prompt, temperature, and the credential (entered as a password, stored
  obfuscated; never displayed back). You can also set your key here after
  skipping the assistant onboarding. This is the **same panel** that appears on the
  **Config → AI** tab — edit it from whichever page you're on; both read and
  write the one stored setting, so they never conflict.
- **Conversation policy** — the primary HITL channel platform, **response SLA**
  and **escalation SLA** (minutes), auto-reject on timeout, reopen allowed, and
  the multi-response policy (first-response-wins).
- **SimHITL** — enable the simulated Product Owner mode and set the SimHITL
  webhook for demos.
- **Langfuse observability** — public key, secret key, host URL. Click
  **Save & Verify** to save *and* immediately test connectivity — you see
  "✓ Connected" or "✗ Invalid keys" rather than just a save confirmation.
  Langfuse is enabled by default; disable it if you don't have an account.

Saved via `PUT /api/config/runtime` and `PUT /api/config/langfuse`.

### Config (`/watchers`)

Integration configuration, organized into tabs:

- **ServiceNow** — instance URL, credentials, the incident query filter, field
  mappings (title, description, requester role fields), and writeback settings.
  New incidents arrive by **push** (a ServiceNow Business Rule webhook), so there is
  no new-ticket polling. **"Test connection" does an authenticated read** — a wrong
  username/password fails the test (it no longer just pings the URL), so bad
  credentials surface here instead of as a later 502 when creating an incident.
  Every field has an ⓘ tooltip explaining it in plain English.
- **Jira** — base URL, account email, API token, and **project key** (e.g.
  `SBRO`). The Admin Console is the source of truth for the project key.
- **AI** — the AI provider, model (loaded live), API key, integration mode,
  system prompt, and temperature. This is the same editor as **Runtime → AI
  runtime**; saving from either page updates the one shared setting.
- **GitHub** — repository (`owner/repo`), Personal Access Token (stored masked),
  and branch pattern (default: `{jira_id}`). Once saved, the build runner polls
  GitHub every ~15 s and auto-advances the build when a matching PR is found. This
  is the **read-only** PR-detection integration. **"Test connection"** does an
  authenticated read of the repository with the token, so an invalid token or repo
  fails the test. The separate App-authenticated **write** connector (for
  Create/Writeback/Close → GitHub actions) is part of the stored Playbook #1
  configuration, part of the stored Playbook #1 settings rather than a standalone form.

### The SDLC workflow — "Playbook #1"

> **What changed:** the step-by-step **Workflow Builder** page is gone. The built-in SDLC
> flow runs as a single fixed flow called **Playbook #1**; the UI's job is to verify and
> configure it, and to apply pre-built templates via the assistant.

**Playbook #1** is the live SDLC flow, and it keeps running unchanged:

**Intake → Validation → (Gap Analysis → HITL Pause, on the not-ready path) → Jira Create → ServiceNow Writeback.**

What this means for you today:

- **Templates (via the assistant)** — the built-in templates exist and the assistant can apply
  them conversationally. Ask *"show me the available templates"* or *"apply the approval
  workflow"*. The catalog includes **Software Feature Delivery**, **Customer Request**,
  **Incident Response**, and a straight-through **BPA Approval**. Applying one swaps the
  active Playbook #1 settings; your ServiceNow / Jira / GitHub credentials are always
  preserved.
- **Settings carried by Playbook #1** — the DoR/AI evaluation prompt, keyword hints, and
  word/question limits (validation); the ServiceNow intake **field mappings** and
  writeback; the **GitHub App write connector** (App ID / installation / PEM); and the
  **ServiceNow close-on-production** settings are all part of the stored Playbook #1
  configuration. The parametric pieces are edited on the **Config** tabs.
- **What you can still edit now** lives on the **Config** page (ServiceNow, Jira, the AI
  provider, and the read-only GitHub PR-detection connection) and the **Runtime** page (the
  same AI provider panel, conversation policy, Langfuse). The AI settings are intentionally
  reachable from both.

The blueprint is still readable via `GET /api/config` (so monitoring views and the runtime
share one picture); it is simply no longer edited from the console in this release.

### Review Queue (`/approvals`)

The Human-in-the-Loop work queue. Every paused workflow appears as a stop event
showing the ticket, why it paused, and the questions asked. For each item:

- **Approve** — let the workflow proceed.
- **Reject** — stop the workflow; the source ticket is updated.
- **Modify** — supply corrected/clarifying input and resume.
- **Reopen** — re-open a previously resolved checkpoint.

**Build PR review checkpoints** additionally show three structured buttons:
- **Approve PR** — merge is approved, build continues to deployment.
- **Reject — code issue** — implementation problem; developer should fix and
  resubmit.
- **Reject — requirements** — the requirements were unclear; route back to intake
  for clarification.

This is the console-side equivalent of replying in the Discord channel — both
routes resolve the same checkpoint. Reply via Discord with keywords (`approve`,
`reject_code`, `reject_requirements`, `verified`, `issue_found`) or as a plain
natural-language message in the checkpoint channel.

### Notification Routes (`/routes`)

Configure where HITL checkpoints are delivered. Add channels (Discord, Teams,
Slack, Webex) with their webhooks, choose which events notify each channel
(`notify_on_stop`, `notify_on_complete`, `notify_on_error`, `notify_on_trigger_error`),
and test delivery.

The **primary channel** (`poc-chat`) carries all HITL checkpoint notifications.
The **escalation channel** (`poc-escalation-chat`) receives SLA escalation alerts.
Both are seeded automatically on cold start from `DISCORD_WEBHOOK_URL` and
`DISCORD_ESCALATION_WEBHOOK_URL` environment variables.

The **ops channel** (`poc-ops`) receives infrastructure alerts when a background
trigger fails. It is seeded from `OPS_WEBHOOK_URL` with `notify_on_trigger_error=true`
and all other events disabled — it fires only on the first error transition per run,
not on every cycle. Discord webhooks support custom `username` per message so no new
bot registration is needed.

### Pipeline (`/pipeline`)

The unified work-item view — the primary way to track any request end-to-end.
Every ServiceNow ticket that has entered the system appears here as a card,
keyed by its INC number, with all phases in one chronological timeline.

**Trigger Health Bar** (above the filter bar) — shows a chip per background trigger:
- 🟢 Green / pulsing — healthy, last cycle within expected interval
- 🟡 Amber — stale (no cycle for >3× the expected interval); runner may be down
- 🔴 Red — last cycle errored; hover for the error message
- ⬜ Grey — trigger is disabled (step not in the active blueprint)

Work item cards show a ⏱ **Stale** badge when a ticket has not advanced in:
pending HITL (>1h) · building (>2h) · deploying (>30m) · in production (>24h).

**Close-Loop Status panel** (below the work items) — lists all Jira↔ServiceNow
links recorded by the runner. The DoD block reason column shows why the close-the-loop
trigger is not yet closing a ticket (e.g. "No merged GitHub PR is linked to SBRO-67").
Recently closed tickets collapse into a togglable section.

**Filter bar** scopes the list:

| Filter | What it shows |
|---|---|
| All | Every work item, newest activity first |
| Pending HITL | Waiting for a human decision — act on these first |
| Building | Currently in the developer build phase |
| In Production | Deployed and under monitoring |
| Complete | Fully resolved (including defect-fix cycles) |

**Work item card — expanded:** a chronological event timeline across all phases:

| Stage | Example events |
|---|---|
| 📋 Intake | Workflow started, DoR: Not Ready / Ready |
| 💬 HITL | Checkpoint created, PO replied, resolved |
| 🎫 Jira | Issue created (links to Jira) |
| 🔧 Build | Developer assigned, AI plan, PR submitted (links to PR), PR reviewed, merged |
| 🚀 Production | Deployed, verified, defect detected, bug-fix intake spawned |

### Build Pipeline (`/build-pipeline`) — advanced / secondary

Flat table of build runs for manual intervention — start a build run by hand,
submit a PR URL directly, or review AI plan details. Not needed for normal
operation; the intake runner and GitHub poller handle the build pipeline
automatically.

### Production Pipeline (`/production-pipeline`) — advanced / secondary

Flat table of production runs for monitoring configuration (simulated vs Azure
App Insights backend, defect auto-spawn toggle) and manual verification decisions
when the Discord reply bridge is not in use.

### Observability (`/observability`)

The execution-log timeline — a chronological record of every workflow event
(validation, gap analysis, checkpoint created/resolved, Jira created, deploy,
defect detected). Langfuse connection status is shown here; when Langfuse is
active every LLM call is also traced in the Langfuse dashboard.

### Playbooks (`/playbooks`)

The library of registered playbooks — the gated, deterministic flows the Supervisor routes
work to. Each playbook shows its **trigger** ("run me when…"), a description, and its graph.
**Playbook #1** (the live SDLC flow) shows the fixed spine (Intake → Validation →
Definition-of-Ready gate) and its two branches (Ready → Jira; Not ready → gap questions →
Product Owner pause).

There is **no stored playbook→agent link**: at runtime the Supervisor routes to agents by
their description, so playbooks and agents stay independent. Built-in playbooks (Playbook #1)
are protected.

**Run a playbook** with **Run (offline)** to see it execute over the agent workforce: the
console shows a per-step **trace** — which agents ran, were skipped, or errored, with each
one's result. The analytical workers (Definition-of-Ready validation, gap questions) run
right there with no credentials; connector-backed steps (ServiceNow intake, Jira create)
are honestly marked *skipped* offline and run for real when the live connectors are wired in
a credentialed deployment. This is how the Supervisor, the registry, and the playbooks come
together — the same runner drives the offline trace here and the live flow in production.

### Agents (`/agents`)

The workforce. Agents are the single-purpose units the Supervisor routes work to —
**watchers** (always-on event sources like the production monitoring watcher that raises a
ServiceNow incident on a detected defect) and **workers**
(summoned on demand, like the Definition-of-Ready validator). This one screen serves both
audiences: a business **card** view (name, what it does, connectors, inputs/outputs) and a
**Raw** toggle showing the exact underlying record.

**Full configuration & visibility.** Each agent now shows its **complete behavior-driving
configuration** — every setting that actually changes what it does at run time — as labeled,
editable controls, not just model/connectors and not buried in raw JSON. For the Definition-of-Ready
validator that means its **prompt, keyword lists, constraint rules, and thresholds**; for the
gap-analysis questioner its **prompt, question templates, and limits**; and for every other agent
its operational settings. The mechanism is schema-driven, so a new agent or a new setting appears
automatically without per-agent UI work.

Each field shows whether it's the shipped **default** or has been **overridden**, with a
**reset-to-default**, and edits **take effect on the next run** (no code change or redeploy). Edits
are validated before saving (a bad value is rejected with a clear message, leaving the prior config
intact). Pure **identity** (name, kind) is shown but read-only. Secret-bearing fields use the
masked-sentinel convention and never reveal the stored value. You can also **Test** an agent on a
sample input. Built-ins are protected from deletion — the Supervisor relies on them.

**The assistant can do all of this too.** Ask the assistant (right-hand panel) to view or change any
agent's configuration — e.g. "show the DoR validator's criteria" or "add 'compliance' to the
validator's business-value keywords." It edits the **same** configuration you would by hand (one
source of truth), and the change appears in the Agents tab immediately and identically to a manual
edit. Changing an agent's **identity** (name/kind/persona) is done through the assistant's
agent-authoring flow, not the config editor.

### Test a Repo (`/test-repo`)

**Point the pipeline at any repository and run its tests** — self-service, no admin setup.
Enter a **repository** (`owner/repo` or a full GitHub URL) and an **access token**, optionally a
**branch** (defaults to the repo's default branch) and a **test command** (otherwise Python/Node
is auto-detected), then **Run tests**. Results appear in the **My runs** table and auto-refresh
through their lifecycle: **queued → running → passed / failed / no_tests / aborted**.

Key behaviours an operator (or the assistant) should know:

- **Your token is never stored.** It is sent only with the trigger request, used to check access and
  clone, then dropped; only a non-reversible `owner_key` (a salted hash of the token) is kept, and it
  is what powers the per-person **My runs** view.
- **Access is checked before anything runs.** A repository your token can't access is refused up
  front (no run is created, no code fetched).
- **Isolated and bounded.** Each run executes in its own throwaway container with a time and
  resource limit; a run that exceeds its bound, crashes, or never reports back is resolved to
  `aborted` (no run hangs).
- **Queued, not rejected, at capacity.** When the concurrency limit is reached, a new run waits in
  line and starts when a slot frees; only a genuinely overloaded queue is turned away (retry shortly).
- **Local/demo mode.** With `REPO_TEST_EXECUTOR=sim` the page works end-to-end with **no Azure** —
  outcomes are simulated from the repo name (contains "fail" → failed, "notest" → no_tests, else
  passed) so you can click through the whole flow. Real cloud execution requires the test-runner
  Azure Container Apps Job (`deploy/aca/job-runner` + `deploy.sh`) and the env vars
  `REPO_TEST_JOB_NAME`, `REPO_TEST_RESOURCE_GROUP`, `APP_PUBLIC_URL`.

### Apps (`/apps`)

**Register a repo once, build it, then run it on demand — with no 24×7 cost.** This is the
reusable-app companion to *Test a Repo*: instead of a one-shot test run, you keep a built app around
and launch it whenever you want.

How it works:

- **Register + build.** Give the app a **name** (unique; also its folder key), a **repository**
  (`owner/repo` or URL), a **run command** (e.g. `python app.py`, `npm start`), optionally a **build
  command** (else auto-detect: `pip install` / `npm ci`) and an **access token** (private repos only —
  used once to clone, never stored). On register, the repo is cloned and **built once** into
  `/apps/<name>` on a shared persistent volume.
- **Run on demand.** Hit **Run** and the app executes its run command in its **own isolated,
  scale-to-zero container** — you pay only for the seconds it runs. Reusing the cached build means no
  rebuild each time. The result (succeeded / failed), summary, and **logs** are recorded on the card.
- **Update / remove.** **Rebuild** re-pulls and rebuilds the app from its repo (after the code
  changed); **Remove** deletes it from the registry. Full lifecycle, manageable per app.
- **Status** flows **registered → building → ready → (running) → ready**, or **build_failed**. Only a
  **ready** app can be run. The list auto-refreshes.

Why this shape (so the assistant can explain it): the built artifact lives on a durable **Azure Files
volume** (cheap storage), and execution happens in **on-demand containers that scale to zero** — so
apps are reusable and cost ~nothing when idle, without an always-on server. This is deliberately
**not** the full agentic SDLC pipeline — it's just build-once / run-on-demand.

- **Local/demo mode.** With `APP_EXECUTOR=sim` (or before the Azure Files volume is wired) the page
  works end-to-end with **no Azure** — build and run outcomes are synthesized so you can click
  through register → build → run → logs. Real execution uses the test-runner Container Apps Job with
  the `/apps` volume mounted (`deploy.sh`).

### Live Session (`/live`)

**A shared, real-time activity feed for paired testing.** One auto-refreshing (every 3s) stream that
merges everything happening across the app so two people can watch together: every **repo-test run**
(any user, with status), **workflow** execution-log events (intake → validation → HITL → build …),
and pending **HITL checkpoints** — newest first, each tagged by kind and timestamped. Read-only;
since there's no login, activity is attributed by repo / ticket / owner-hash, not named people.

### Workflows (`/workflow-routes`)

Configure **named workflow blueprints** — each blueprint defines which pipeline
steps run for tickets that match it and the routing rules that select it.

**How routing works**

Incoming ServiceNow tickets are evaluated top-to-bottom against the list of
non-default blueprints. The first blueprint whose *all* rules match wins
(AND logic within a blueprint). If no blueprint matches, the blueprint marked
**default** is used. If no named blueprints are configured, every ticket takes
the standard Playbook #1 pipeline.

**Routing rule operators** (all case-insensitive string comparison):

| Operator | Behaviour |
|----------|-----------|
| `equals` | Field value exactly matches the rule value |
| `not_equals` | Field value does not match |
| `contains` | Rule value appears anywhere in the field |
| `starts_with` | Field value begins with the rule value |

Fields can be **dot-separated paths** to walk nested SNow payloads, e.g.
`category.value` to match against `{"category": {"value": "security"}}`.

**Pipeline steps** on a blueprint control which steps run for matched tickets.
Skipped steps are bypassed entirely — e.g. remove `hitl_pause` for tickets that
need no human review.

**Example — route security incidents to a hardened pipeline:**
1. Click **+ New blueprint** and name it "Security Incidents".
2. Add a routing rule: `category` → `equals` → `security`.
3. Select only the steps you want (e.g. `intake`, `validation`, `jira_create`,
   `servicenow_close`).
4. Add a second blueprint named "All Others", check **Default**, and leave rules
   empty — it will catch everything that doesn't match.

### User Guide (`/guide`)

This manual, rendered in-app. Always reflects the current deployed version.

---

## 6. The HITL lifecycle (how a pause works)

1. A workflow node needs human input and creates a **checkpoint** (the HITL
   coordinator records a stop event and writes a checkpoint file).
2. The configured notifier posts the checkpoint to the channel(s) — for Discord,
   this is a formatted message with the ticket title and reply instructions.
3. A human responds — either in Discord (threaded reply **or** a natural
   standalone message containing the decision keyword) or via the Review Queue
   buttons in the console.
4. The Discord bridge or the console API writes a resume record to the store.
5. On the next poll cycle (typically ≤15 s) the runner picks up the resume,
   calls the orchestrator, and the workflow continues from where it paused.

**SLA timers** — if no response arrives within the configured response SLA
(minutes), the checkpoint is escalated to the escalation channel. If still
unresolved after the total SLA, the checkpoint is auto-rejected (if
`is_auto_reject_enabled` is set).

---

## 7. Definition of Done gate

The DoD gate is the symmetric exit to the Definition of Ready entry gate. It runs
inside the **close-the-loop trigger** and fires once a Jira issue reaches Done.

### What it checks

1. **PR merged** (default: `require_pr_merged=True`) — a merged GitHub pull request
   must be linked to the Jira issue (via the GitHub remote-links API or Jira remote
   link). If no merged PR is found, the close is deferred.
2. **LLM acceptance-criteria check** (optional, `llm_ac_check_enabled=False` by
   default) — an LLM re-reads the original ticket description and the acceptance
   criteria and confirms they are addressed.

### What happens when it blocks

- The ServiceNow ticket is **not** closed — it stays open.
- The block reason is posted as a Jira comment (e.g. "No merged GitHub pull request
  is linked to SBRO-67.").
- The **dod_block_reason** column is updated in the link registry, and it appears
  in amber in the **Close-Loop Status** panel on the Pipeline page.
- On the next trigger cycle the check is re-evaluated — once the PR is linked, the
  gate passes and the ticket closes automatically.

### SimHITL behaviour

SimHITL runs have no real GitHub PRs. With `require_pr_merged=True` (default), the
DoD gate always blocks auto-close for SimHITL. Set `require_pr_merged=False` in the
DoD config (Config → Workflow Blueprint → definition_of_done step) **or** link a real
merged PR to the Jira issue to allow close.

---

## 8. SimHITL demo mode (no human required)

When `SIM_HITL_MODE=true` is set on the container (or toggled on the Runtime
page), two Discord bots take over the HITL roles automatically:

- **DBAI-TestBot** (primary channel) — acts as the developer / PO, answers
  intake clarification questions using a real LLM, and submits PR approvals.
- **Boss Nass** (escalation channel) — handles escalated checkpoints.

The bots use the same AI provider as the rest of the system. They answer the
*actual* questions posed by the workflow — not canned keywords — so the
conversation looks realistic.

SimHITL is a POC-only feature. For real human testing, set `SIM_HITL_MODE=false`
(or disable it on the Runtime page) and reply to Discord checkpoints yourself.

---

## 9. Configuration reference

### Environment variables (team.env / ACA secrets)

| Variable | Purpose |
|---|---|
| `JIRA_BASE_URL` | Jira instance base URL |
| `JIRA_USERNAME` | Jira account email |
| `JIRA_API_TOKEN` | Jira API token (seeded into DB on cold start) |
| `JIRA_PROJECT_KEY` | Default Jira project key |
| `SERVICE_NOW_INSTANCE_URL` | ServiceNow instance URL |
| `SNOW_DEV_ADMIN_USERNAME` | ServiceNow username |
| `SNOW_DEV_ADMIN_PASSWORD` | ServiceNow password |
| `GITHUB_API_TOKEN` | GitHub PAT for PR polling (seeded on cold start) |
| `GITHUB_REPO_URL` | GitHub repo (`owner/repo`) for PR polling |
| `DISCORD_WEBHOOK_URL` | Primary Discord webhook (primary checkpoint channel) |
| `DISCORD_ESCALATION_WEBHOOK_URL` | Escalation Discord webhook |
| `SIM_HITL_MODE` | `true` to enable SimHITL bots |
| `AZURE_APP_INSIGHTS_APP_ID` | App Insights application ID for production monitoring |
| `LANGFUSE_PUBLIC_KEY` | Langfuse public key (seeded on cold start) |
| `LANGFUSE_SECRET_KEY` | Langfuse secret key |
| `MODEL_NAME` | LLM model name used by the runners |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY` | Provider key for the runners |
| `OPS_WEBHOOK_URL` | Discord webhook URL for infrastructure alerts (trigger failures); seeds `poc-ops` channel with `notify_on_trigger_error=true` on cold start |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | When set, all pipeline events are exported to the specified OTLP endpoint (Datadog, Grafana, Honeycomb, Splunk, etc.) in addition to structured log lines |
| `OTEL_SERVICE_NAME` | Service name reported in OTEL traces (default: `dbai-pipeline`) |

Cold-start seeding: on every container start, `startup_configure.py` reads these
variables and writes them into the SQLite DB so the console and runners are fully
configured even after a scale-to-zero restart. The AI key entered through the assistant
onboarding or the Runtime page is stored separately (obfuscated in SQLite) and
bridged into the runners' environment automatically.

### Monitoring scan retry (production)

The production runner re-scans App Insights up to `monitoring_scan_max_attempts`
times (default: 3) with `monitoring_scan_retry_delay_seconds` between attempts
(default: 60 s). This handles the typical 1–3 minute ingest lag. The scan stops
early when defects are found or when the query fails — retrying is only useful
while the result is "clean and no error."

---

## 9. Deployment

### Local (Docker Compose)

```bash
# Copy and fill in secrets
cp team.env.example team.env

# Start everything (Admin Console API, runners, UI, invoice-processor)
docker compose up --build

# Admin Console:  http://localhost:3000
# Invoice API:    http://localhost:8001
```

### Azure Container Apps

The combined single-container image serves nginx (SPA + API proxy) + uvicorn
(FastAPI) + all runners under supervisord. It scales to zero when idle.

```bash
# Build and push
docker build -f deploy/aca/Dockerfile -t <registry>/dbai-admin:latest .
docker push <registry>/dbai-admin:latest

# Roll a new revision
az containerapp update \
  --name dbai-poc \
  --resource-group dbai-poc-rg \
  --image <registry>/dbai-admin:latest \
  --revision-suffix <unique-suffix>
```

Live URL: `https://dbai-poc.gentledune-76ebb71e.eastus.azurecontainerapps.io`

Secrets are injected via ACA secret references mapped to environment variables;
Forge Vault handles the API key at runtime.

---

## 10. Walkthrough: a software feature request end-to-end

### What the scenario is

This walkthrough exercises the full idea-to-production chain using the
**invoice-processor** app (already deployed and wired to Azure App Insights).

A new ServiceNow ticket requests a feature for the invoice API. The AI validates
it, creates a Jira issue, assigns a developer, generates an implementation plan,
pauses for PR review, approves the merge, verifies the production deployment, and
scans for defects.

### Before you start

1. Open the console and let the assistant walk you through connecting your AI key.
2. Playbook #1 (Intake → Validation → Gap Analysis → HITL Pause → Jira Create →
   ServiceNow Writeback) is active by default — or ask the assistant to apply the
   **Software Feature Delivery** template.
3. In Config, confirm ServiceNow and Jira credentials are saved and tested.
4. In Notification Routes, confirm the primary Discord channel is active.

### Create the ServiceNow ticket

Open ServiceNow and create a new Incident with:

- **Short description:** `Add per-line-item discount support to the invoice processor API`
- **Description:** (see the long description in your walkthrough notes — includes
  requirements, acceptance criteria, and the expected HTTP 422 on invalid input)

### Follow the pipeline

| Step | What you'll see | What to do |
|---|---|---|
| ~15 s | Pipeline card appears (INC number) | Watch the Intake stage fill in |
| DoR check | Discord: "Does this ticket have business value?" | Reply `approve` or let SimHITL answer |
| Jira | Jira issue created (e.g. SBRO-456) | Jira board shows "Backlog" |
| Build | Developer assigned, AI plan generated | Check Pipeline → Build stage |
| PR | Discord: "PR detected" | Jira moves to "In Progress" |
| PR review | Discord/console: Approve PR / Reject | Click Approve PR in Review Queue |
| Deploy | Build completes | Jira moves to "In Review" |
| Production | Discord: "Production verification required" | Reply `verified` |
| Monitoring | App Insights scan (up to 3 retries) | Watch for MONITORING_CLEAN or DEFECTS_DETECTED |
| Complete | Jira → Done | Pipeline card shows PRODUCTION_COMPLETE |

### What "done" looks like

- Pipeline card: `PRODUCTION_COMPLETE`
- Jira issue: **Done** (auto-transitioned)
- ServiceNow ticket: writeback comment added, state updated
- Langfuse dashboard: full LLM trace of every AI call in the run

---

## 11. Extending the flow to your own features

### 11.1 What you can tune today

**Notification channels** (Notification Routes) — point the webhooks at the
Discord / Teams / Slack channel your team actually watches.

**Connections** (Config / Runtime) — ServiceNow, Jira, GitHub PR-detection, the AI
provider, conversation policy, and Langfuse are all editable now.

**Workflow routing** (Workflows) — use named blueprints with routing rules to send
different ticket types (security incidents, change requests, feature work) down
different pipeline step sequences without deploying a separate environment.

> **Note:** the DoR / AI evaluation prompt, the keyword hints (business value, user
> persona, acceptance criteria), and the ServiceNow / GitHub-write field settings are
> carried by Playbook #1 and drive runs. The parametric ones are edited on the **Config**
> tabs; the rest are authored as part of the playbook by the assistant, or set by the
> built-in template you apply (via the assistant).

### 11.2 What you do *not* change

- The **spine and the post-validation path** are fixed in Playbook #1: Intake →
  Validation → (Gap Analysis → HITL Pause on the not-ready path) → Jira Create →
  ServiceNow Writeback. The runners implement the spine and dispatch each action to
  its connector.
- The ServiceNow and Jira field mappings carried by Playbook #1 cover most standard
  schemas; they only matter if your ServiceNow uses non-standard field names.
- The GitHub poller, Discord bridge, and App Insights scanner are infrastructure
  — they are configured via environment variables and the Config page, not edited.

### 11.3 Recommended path to your first real feature

1. Ask the assistant to apply the **Software Feature Delivery** template (or just run with
   the active Playbook #1).
2. Create a real (but small, low-risk) ticket in ServiceNow and watch it flow.
3. Use the assistant to ask questions as you go — it knows the whole app and can
   explain any behaviour you're unsure about.

---

## 12. Quick start for a new operator

1. **Open the console** — the assistant opens automatically.
2. **Connect your AI key** — choose Anthropic/OpenAI/Gemini, paste your key,
   load models, pick one, and click "Connect & start".
3. **Check Config** — confirm ServiceNow and Jira are connected (green "Test
   connection" result on the Config page).
4. **Confirm the workflow** — Playbook #1 is active by default; ask the assistant to
   apply a different template if you'd prefer one.
5. **Create a test ticket** — use Config → Test → "Run Ready Path Test" to
   create a tagged ServiceNow incident automatically.
6. **Watch Pipeline** — your ticket should appear within ~15 s and progress
   through the stages. Any HITL checkpoints will appear in Discord and in the
   Review Queue.
7. **Ask the assistant** — if anything is unclear at any point, open the assistant and ask.
   It reads this manual and the live configuration, so its answers are specific
   to your current setup.
