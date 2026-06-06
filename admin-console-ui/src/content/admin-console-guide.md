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

## 2. Core capabilities

- **The assistant — conversational workspace + focal point** — a built-in chat **dock**
  pinned to the right of every page (collapses to a slim edge rail; never a floating corner
  bubble). It answers questions about any feature, and — the primary way you work now —
  **authors your agents and playbooks** from plain English, applying changes via tools. It
  opens automatically on first launch so each teammate connects their own AI key before
  using the shared URL.
- **Inline onboarding** — on first launch (or any launch before a key is set) the assistant
  guides the operator through choosing an AI provider, loading live models, and verifying
  the connection — all without leaving the page.
- **Playbook #1 — the fixed SDLC flow** — the live workflow (intake → validation →
  gap/HITL on the not-ready path → Jira create → ServiceNow writeback) runs as a single
  validated playbook. The assistant can also apply the built-in templates (Software Feature
  Delivery, Customer Request, Incident Response, BPA Approval) conversationally. New agents
  and playbooks are **authored by the assistant** — there are no hand-built create forms;
  the UI is where you review, verify, and configure what it produces.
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
  to items that need attention (e.g. pending HITL decisions or active builds).
- **Pluggable production monitoring** — a `simulated` provider for CI/offline
  demos and a real **Azure Application Insights** provider that detects genuine
  `failed_request` telemetry via KQL, with a configurable retry loop (default:
  3 scans, 60 s apart) to catch errors that App Insights ingests with a delay.
- **Built-in test scenarios** — one-click "Ready Path" and "HITL Path" buttons
  create tagged ServiceNow incidents so an operator can exercise the whole chain
  on demand (Config → Test tab).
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
app: it is how you author, and how you get help. It is not just a configurator — it helps
with **every feature**, and it is the only way to create agents and playbooks (there are no
hand-build forms).

### What the assistant can do

| Task | Example prompt |
|------|---------------|
| Author an agent | "Create a worker that checks if a ticket is in the backlog" |
| Author a playbook | "Build a triage playbook: intake → validation → Jira" |
| Build from a spec | Paste a Mermaid diagram, or 📎 attach a .md/.mmd description |
| Apply a template | "Show me the available templates" |
| Explain any feature | "How does the HITL review queue work?" |
| Explain the pipeline | "Why is my ticket stuck in WAITING_DEV?" |

When the assistant authors something, you **review it before it's real**: a new agent jumps
into view on the Agents page with a "just created — review it" banner; a drafted playbook
auto-opens its graph preview for you to approve. Nothing is saved until you approve.

> **Building from a workflow spec:** hand the assistant a whole workflow as a Mermaid diagram
> *or* a plain-language description — paste it, or click 📎 to attach a `.md`/`.mmd`/`.txt`
> file (read in your browser; nothing is uploaded). The assistant reuses existing catalog
> agents where it can, creates only the missing ones, and drafts a playbook for your
> approval. Generated playbooks are **linear** today — if your spec has branches, it builds
> the best linear approximation and tells you what it couldn't express.

### Dock modes

| Button | Mode |
|--------|------|
| ⬓ | Docked to the right side (default) — page content sits beside it |
| ⛶ | Full screen — the assistant fills the viewport on a focused, centered column |
| ✕ | Collapse to a slim edge rail (click the rail to reopen) |

### Quick actions

Below the greeting, the assistant shows one-click prompts (e.g. "Create an agent", "Build a
playbook") to get started quickly. Click any to send it immediately.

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
  configuration, authored as part of the playbook rather than in a standalone form.
- **Test** — one-click **Run Ready Path Test**, **Run HITL Path Test**, and **Run
  Escalation Path Test** buttons that create tagged demo ServiceNow incidents
  (`POST /api/test/live-scenarios/...`). These need valid ServiceNow credentials —
  if they return a 502 with an auth error, fix the ServiceNow credentials first.

### The SDLC workflow — "Playbook #1"

> **What changed:** the step-by-step **Workflow Builder** page is gone, and so are the
> hand-built create forms. You now **describe** agents and playbooks to the assistant (or
> hand it a Mermaid/markdown spec) and it authors them for you to review and approve — the
> UI's job is to verify and configure, not to hand-wire pipelines. The built-in SDLC flow
> runs as a single fixed flow called **Playbook #1**.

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
  configuration. The parametric pieces are edited on the **Config** tabs; the structural
  pieces are authored as part of the playbook by the assistant.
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
(`notify_on_stop`, `notify_on_complete`, `notify_on_error`), and test delivery.

The **primary channel** (`poc-chat`) carries all HITL checkpoint notifications.
The **escalation channel** (`poc-escalation-chat`) receives SLA escalation alerts.
Both are seeded automatically on cold start from `DISCORD_WEBHOOK_URL` and
`DISCORD_ESCALATION_WEBHOOK_URL` environment variables.

### Pipeline (`/pipeline`)

The unified work-item view — the primary way to track any request end-to-end.
Every ServiceNow ticket that has entered the system appears here as a card,
keyed by its INC number, with all phases in one chronological timeline.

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

**Authoring is assistant-driven** — there is no manual "+ New playbook" form. Ask the
assistant (the dock on the right) to build one, or hand it a Mermaid/markdown spec. When it
drafts a playbook the **composer/preview opens automatically here**: you see the generated
graph, can tweak the ordered worker steps, click **Preview** to regenerate, and **Approve &
save to library** — saving is gated behind that human approval, and the graph is built only
from real registered workers (nothing is freeform). If the flow needs an agent that doesn't
exist yet, the assistant notices the gap and offers to **create that agent inline** (shaped to
fit the flow) before drafting — authoring a playbook discovers the agents it needs. There is
**no stored playbook→agent link**: at runtime the Supervisor routes to agents by their
description, so playbooks and agents stay independent. Generated playbooks can be deleted;
built-ins (Playbook #1) are protected. Generated playbooks are **linear** sequences for now;
branching flows like Playbook #1 stay built-in until generation widens.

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

**Authoring is assistant-driven** — there is no "+ New agent" form. Ask the assistant ("add a
worker that drafts release notes") and it creates the agent; the page **jumps to it with a
"just created — review it" banner** so you immediately see what was built. You can
**Configure** an agent — its identity (name, kind, persona, I/O contract) is authored by the
assistant and shown **read-only**; only the config knobs, **model** and **connectors**, are
editable — **Test** it on a sample input, and **delete** custom ones (built-ins are protected,
the Supervisor relies on them). Each connector on a card links to its field configuration
(**Config →** that connector). Offline testing currently covers the Definition-of-Ready
validator and the gap-question generator (no credentials needed); connector-backed agents
become testable when their live execution lands.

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

## 7. SimHITL demo mode (no human required)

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

## 8. Configuration reference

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

> **Note:** the DoR / AI evaluation prompt, the keyword hints (business value, user
> persona, acceptance criteria), and the ServiceNow / GitHub-write field settings are
> carried by Playbook #1 and drive runs. The parametric ones are edited on the **Config**
> tabs; the rest are authored as part of the playbook by the assistant, or set by the
> built-in template you apply (via the assistant).

### 11.2 What you do *not* change

- The **spine and the post-validation path** are fixed in Playbook #1: Intake →
  Validation → (Gap Analysis → HITL Pause on the not-ready path) → Jira Create →
  ServiceNow Writeback. The runners implement the spine and dispatch each action to
  its connector. To compose a bespoke flow, ask the assistant to author a new playbook.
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
