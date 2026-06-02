# DBAI Admin Console — Capabilities & User Manual

> The DBAI Admin Console is the human control plane for the AI-augmented SDLC
> workflow POC. It is where a human operator configures the integrations, watches
> the AI drive an idea from a raw ServiceNow incident all the way to a deployed,
> monitored production service, and steps in at Human-in-the-Loop (HITL)
> checkpoints to approve, modify, or reject the AI's work.

This guide is written for a technical project manager or operator — not a
developer. It explains **what the console can do** (capabilities) and **how to
use it** (a page-by-page manual), then documents the workflow lifecycle, the
configuration surface, and how the system is deployed.

---

## 1. What the Admin Console is

The console is a React single-page app (Vite) backed by a FastAPI service
(`admin_console_api.py`) and a SQLite store. It is the operator surface for three
chained AI workflows:

| Workflow | What it does | Driven by |
|----------|--------------|-----------|
| **Intake** | Normalizes a raw ServiceNow incident, validates it against a Definition of Ready (DoR), asks the Product Owner clarifying questions when needed, and creates a developer-ready Jira issue. | `continuous_live_runner.py` |
| **Build** | Assigns a developer, generates an AI implementation plan, pauses for a developer PR and a PR review, then merges and deploys the artifact. | `build_workflow_runner.py` |
| **Production** | Pauses for human production verification, scans the live deployment for defects via a monitoring provider, and — on a detected defect — spawns a bug-fix intake so the loop closes itself. | `production_workflow_runner.py` |

The workflows run as independent background runners that poll the same SQLite
store the console reads and writes. The console never blocks the runners; it
configures them, surfaces their state, and resolves their HITL checkpoints.

### The big picture

```
ServiceNow incident
        │  (Intake runner: normalize → DoR validate)
        ▼
   DoR met? ──no──► HITL checkpoint ──► Product Owner answers (Discord/console) ──► re-validate
        │ yes                                                   (bounded: parks as BLOCKED if unresolvable)
        ▼
   Jira issue created (e.g. SBRO-123)
        │  (Build runner)
        ▼
   Developer assigned → AI plan → HITL: dev PR → HITL: PR review → merge & deploy
        │
        ▼
   Production run → HITL: production verification → monitoring scan
        │
   defect? ──yes──► spawn bug-fix intake (loops back to Build) ──► clean re-deploy
        │ no
        ▼
   PRODUCTION_COMPLETE  (Jira issue closed)
```

---

## 2. Core capabilities

- **Zero-touch first-run setup** — a fresh deployment prompts only for the
  operator's LLM provider key and model; everything else is pre-seeded.
- **Integration configuration** — ServiceNow, Jira, the AI provider
  (Anthropic / OpenAI / Gemini), Langfuse observability, and notification
  channels, each with a one-click "Test connection" button.
- **Workflow Builder** — a rules editor that defines the Definition of Ready,
  the gap-question templates, and which steps run on the "ready" vs "not-ready"
  paths.
- **Human-in-the-Loop queue** — every workflow pause surfaces as a stop event the
  operator can **approve**, **reject**, **modify** (with notes), or **reopen**.
- **Multi-platform HITL notifications** — checkpoints are pushed to Discord,
  Microsoft Teams, Slack, or Webex; humans reply in-channel and the reply bridge
  feeds the decision back into the workflow.
- **Unified Pipeline view** — a single page shows every request as a nested
  timeline from the originating ServiceNow ticket through intake, HITL, Jira
  creation, developer build, and production monitoring. Filter by status to scope
  to items that need attention (e.g. pending HITL decisions or active builds).
- **Pluggable production monitoring** — a `simulated` provider for CI/offline
  demos and a real **Azure Application Insights** provider that detects genuine
  `failed_request` telemetry via KQL.
- **Built-in test scenarios** — one-click "Ready Path" and "HITL Path" buttons
  create tagged ServiceNow incidents so an operator can exercise the whole chain
  on demand.
- **Observability** — an execution-log timeline plus optional Langfuse tracing of
  every LLM call.
- **SimHITL demo mode** — automated Discord "Product Owner" and "Boss" bots that
  answer checkpoints with a real LLM, so the full chain can be demonstrated with
  no human in the loop (POC-only, gated behind `SIM_HITL_MODE=true`).

---

## 3. First-run setup

On first launch the app calls `GET /api/setup/status`. If the deployment has no
AI key configured, the **Setup Wizard** replaces the whole UI until it is
completed:

1. **Choose an AI provider** — Anthropic, OpenAI, or Gemini.
2. **Paste your API key and pick a model** — the key is validated against the
   provider, stored obfuscated in SQLite, and never displayed back.
3. **Finish** — the console seeds the rest of the configuration from environment
   variables (`startup_configure.py`) and drops you onto the Dashboard.

Existing deployments (a key already present) skip the wizard entirely.

---

## 4. Page-by-page manual

The left navigation (in order) maps to these pages (route in parentheses).
**Pipeline** is the primary operational view — start here to track any work item.
Build Pipeline and Production Pipeline are secondary pages for advanced use:

### Dashboard (`/`)
The landing page. Shows overall system status (`GET /api/status`,
`GET /api/runtime/status`): whether the runners are live, counts of active
workflows and pending approvals, and recent activity. Start here to confirm the
stack is healthy.

### Runtime (`/runtime`)
The AI + conversation control panel. Configure:
- **AI runtime** — provider, model, system prompt, temperature, and the
  credential (entered as a password, stored obfuscated; a "Remove stored key"
  control clears it). The model dropdown is populated live from the provider.
- **Conversation policy** — the primary HITL channel platform, the **response
  SLA** and **escalation SLA** (minutes), auto-reject on timeout, reopen
  allowed, and the multi-response policy (e.g. first-response-wins).
- **SimHITL** — enable the simulated Product Owner mode and set the SimHITL
  webhook for demos.
Saved via `PUT /api/config/runtime`; "Test AI" verifies the key live.

### Watchers (`/watchers`)
Integration configuration, organized into tabs:
- **ServiceNow** — instance URL, credentials, the incident query, and field
  mappings; "Test connection" validates live.
- **Jira** — base URL, account email, API token, and **project key** (e.g.
  `SBRO`). The admin console is the source of truth for the project key — a
  configured value always wins over any environment default.
- **Test** — one-click **Run Ready Path Test** and **Run HITL Path Test**
  buttons that create tagged demo incidents (`POST /api/test/live-scenarios/...`)
  and a live log of the result.

### Workflow Builder / Rules (`/rules`)
Defines workflow behavior without code: the Definition of Ready criteria, the
gap-question templates used when a criterion is missing, the maximum number of
clarification questions, and which steps execute on the ready vs not-ready paths.
Saved via `PUT /api/config/workflow-blueprint`.

### Approvals — Stop Event Queue (`/approvals`)
The Human-in-the-Loop work queue. Every paused workflow appears as a stop event
showing the ticket, why it paused, and the questions asked. For each item the
operator can:
- **Approve** (`POST /api/stops/{id}/approve`) — let the workflow proceed.
- **Reject** (`/reject`) — stop the workflow; the source ticket is updated.
- **Modify** (`/modify`) — supply corrected/clarifying input and resume.
- **Reopen** (`/reopen`) — re-open a previously resolved checkpoint.
This is the console-side equivalent of replying in the Discord channel — both
routes resolve the same checkpoint.

### Notification Routes (`/routes`)
Configure where HITL checkpoints are delivered. Add channels (Discord, Teams,
Slack, Webex) with their webhooks, choose which events notify each channel, and
test delivery with `POST /api/config/test-notification/{channel}`.

### Pipeline (`/pipeline`)
The unified work-item view — the primary way to track any request end-to-end.
Every ServiceNow ticket that has entered the system appears here as a card,
keyed by its INC number, with all phases in one chronological timeline.

**Filter bar** scopes the list to items that need attention:

| Filter | What it shows |
|---|---|
| All | Every work item, newest activity first |
| Pending HITL | Waiting for a human decision — act on these first |
| Building | Currently in the developer build phase |
| In Production | Deployed and under monitoring |
| Complete | Fully resolved (including defect-fix cycles) |

**Work item card — collapsed:**
SNow ticket ID + title · Jira badge + link · overall status · PR link · last updated

**Work item card — expanded:** a chronological event timeline across all phases:

| Stage | Example events |
|---|---|
| 📋 Intake | Workflow started, DoR: Not Ready / Ready |
| 💬 HITL | Checkpoint created, PO replied, resolved |
| 🎫 Jira | Issue created (links to Jira) |
| 🔧 Build | Developer assigned, AI plan, PR submitted (links to PR), PR reviewed, merged |
| 🚀 Production | Deployed, verified, defect detected, bug-fix intake spawned |

**GitHub PR Detection** (collapsible config section on this page):

| Field | What to enter |
|---|---|
| GitHub Repository | `owner/repo` — e.g. `smithbros/ai-transformation-vision` |
| Personal Access Token | GitHub PAT with `repo` scope. Stored masked (`***`). |
| Branch Pattern | `{jira_id}` (default) — matched against open PR branch names |

Once saved, the build runner polls GitHub every 15 s. When a matching PR is
found the workflow advances automatically and a Discord notification is posted.

### Build Pipeline (`/build-pipeline`) — advanced / secondary
Flat table of build runs for manual intervention — start a build run by hand,
submit a PR URL directly, or review AI plan details. Not needed for normal
operation; the intake runner and GitHub poller handle the build pipeline
automatically.

### Production Pipeline (`/production-pipeline`) — advanced / secondary
Flat table of production runs for monitoring configuration (simulated vs Azure
App Insights backend, defect auto-spawn toggle) and manual verification
decisions when the Discord reply bridge is not in use.

### Observability (`/observability`)
The execution-log timeline (`GET /api/execution-log`) — a chronological record of
every workflow event (validation, gap analysis, checkpoint created/resolved,
Jira created, deploy, defect detected). When Langfuse is configured, every LLM
call is also traced there.

### Diagrams (`/diagrams`)
Renders the SDLC architecture and per-workflow diagrams for orientation and
stakeholder walkthroughs.

---

## 5. The HITL lifecycle (how a pause works)

1. A workflow node needs human input and creates a **checkpoint** (the HITL
   coordinator records a stop event and writes a checkpoint file).
2. The configured notifier posts the checkpoint to the channel(s) — for Discord,
   a structured message with the stage, checkpoint id, and explicit reply
   instructions. (The **workflow identity** posts these — never the Product
   Owner's identity.)
3. A human replies — either in-channel (the reply bridge classifies the reply with
   keyword + LLM intent detection) or on the **Approvals** page.
4. The decision (approve / modify / reject) is written back to the checkpoint and
   the runner resumes the workflow from where it paused.
5. **SLA enforcement** runs each poll: if no response arrives within the response
   SLA the checkpoint is escalated; if the full SLA elapses and auto-reject is
   enabled, it is rejected and the source ticket updated.

The intake clarification loop is **bounded** — if the Product Owner's answers
never satisfy the Definition of Ready after the configured number of rounds, the
ticket is parked as `BLOCKED` for senior review instead of looping forever.

---

## 6. SimHITL demo mode (no human required)

For demonstrations, SimHITL mode replaces the human with two automated Discord
personas (POC-only; the bots refuse to start unless `SIM_HITL_MODE=true`):

- **DBAI-TestBot** — the Product Owner on the primary channel. It reads the actual
  clarifying questions in a checkpoint and answers them with a **real LLM**, then
  answers the build PR and production-verification checkpoints.
- **DBAI-BossBot** — the escalation authority on the escalation channel. If the
  response SLA expires without DBAI-TestBot answering, the checkpoint escalates
  and DBAI-BossBot provides an override decision.

This proves the entire idea → production → bug-fix loop end-to-end with zero human
interaction, while using the same checkpoint/notification/reply machinery the
real human path uses.

---

## 7. Configuration reference

| Area | Endpoint | Notes |
|------|----------|-------|
| Runtime (AI + conversation policy + SimHITL) | `PUT /api/config/runtime` | AI key stored obfuscated |
| ServiceNow | `PUT /api/config/servicenow` | + `GET /fields`, `POST /test-servicenow` |
| Jira | `PUT /api/config/jira` | project key authoritative |
| Build workflow | `PUT /api/config/build-workflow` | assignment mode + default developer |
| Production workflow | `PUT /api/config/production-workflow` | monitoring provider + defect auto-spawn |
| Workflow blueprint | `PUT /api/config/workflow-blueprint` | DoR + gap questions + path steps |
| Field mappings | `PUT /api/config/field-mappings` | ServiceNow → normalized fields |
| Notification channels | `POST /api/config/channels` | Discord / Teams / Slack / Webex |
| Langfuse | `PUT /api/config/langfuse` | LLM tracing |
| Full config (read) | `GET /api/config` | everything, for verification |

**Secrets are never stored in the database in plaintext.** Provider API keys are
obfuscated; the Azure App Insights API key is injected at runtime via the
`AZURE_APP_INSIGHTS_API_KEY` environment variable (Forge Vault pattern), never
through the UI.

---

## 8. Deployment

### Local (Docker Compose)
From the repository root, with team credentials in `team.env`:

```bash
docker compose up --build -d --force-recreate --remove-orphans
# Admin console:  http://localhost:3000
```

The compose stack builds the admin API + UI and the workflow runner from the
current source, so a rebuild always picks up the latest code.

### Azure Container Apps
The admin console runs on ACA (scale-to-zero). A typical redeploy of the admin
image:

```bash
docker build -f deploy/aca/Dockerfile -t <registry>/dbai-admin:latest .
docker push <registry>/dbai-admin:latest
az containerapp update --name dbai-poc --resource-group dbai-poc-rg \
  --image <registry>/dbai-admin:latest --output table
```

The demonstrator **hello-world** application (the app the workflow builds,
deploys, and monitors) is a separate image/container app; for the
production-monitoring leg to detect a real defect it must be instrumented with
`azure-monitor-opentelemetry` so its `/hello` failures surface in Application
Insights.

On every ACA cold start, `startup_configure.py` re-seeds the console
configuration (Jira project, SimHITL, App Insights, AI provider, Langfuse) from
environment variables so the deployment comes up ready to use.

---

## 9. Walkthrough: the built-in Hello World scenario

The repository ships a complete, self-contained reference scenario so you can see
the entire idea → build → production → bug-fix loop run against real services
without inventing your own feature. Understanding it is the fastest way to learn
the platform — and it is the template you copy when you build something real
(section 10).

### What the scenario is

- **The target application** — `hello-world-app/`, a tiny FastAPI service with one
  endpoint, `/hello`, deployed to Azure Container Apps. It is the stand-in for
  "the thing the AI builds and operates."
- **The deliberate defect** — the app reads an `INTRODUCE_BUG` environment
  variable. When `false`, `/hello` returns `200 {"message": "Hello, World!"}`.
  When `true`, `/hello` returns **HTTP 500** (the "missing exclamation mark"
  defect). The Docker image never changes — the build's deploy step just toggles
  the env var, which is enough to make App Insights record a real
  `failed_request`.
- **The detection** — the production monitoring scan runs a KQL query against
  Azure Application Insights for failed requests; the 500 surfaces as a
  `DefectSignal`, which triggers an automatic bug-fix.
- **The two ServiceNow scenarios** — both describe the same hello-world feature so
  the narrative is coherent:
  - **Ready Path** — a Definition-of-Ready-complete incident that sails straight
    through intake to Jira with no clarification.
  - **HITL Path** — a deliberately vague incident ("we need a little hello-world
    app for the team") that forces a clarification checkpoint before it can
    proceed.

### Running it from the console (operator-driven)

1. Complete setup and configure ServiceNow + Jira + a notification channel
   (sections 3–4). For a hands-off demo, enable **SimHITL** on **Runtime**.
2. Go to **Watchers → Test** and click **Run HITL Path Test**. This creates a
   tagged, vague ServiceNow incident.
3. The **Intake** runner picks it up, fails the DoR check, generates clarifying
   questions, and pauses at a checkpoint. You'll see it on **Approvals** and in
   your HITL channel.
4. Answer the questions — either on **Approvals** (Modify/Approve) or by replying
   in the channel. (In SimHITL mode, DBAI-TestBot answers automatically.) Intake
   re-validates and creates a Jira issue (e.g. `SBRO-NN`).
5. The **Build** runner takes over: assigns the developer, generates the AI plan,
   and pauses for a developer PR, then a PR review. Answer both (or let SimHITL).
   Watch the status climb on **Pipeline** to `DEPLOYING`.
6. The build's deploy step ships the **buggy** hello-world (for the defect demo),
   and a **Production** run is created. It pauses for production verification —
   answer it on **Approvals** / in-channel.
7. Generate a little traffic to `/hello` so the 500s are recorded (the monitoring
   scan reads real telemetry). The **Production** monitoring scan detects the
   defect, **spawns a bug-fix intake**, and the loop re-runs the build to deploy
   a clean version. When the scan comes back clean the run reaches
   `PRODUCTION_COMPLETE` and the Jira issue is closed.
8. Follow the whole thing on **Pipeline** and
   **Observability**.

### Running it from the live harness (one command, end-to-end)

For a scripted, repeatable full-chain run there is a launcher that boots every
backend process (admin API, both SimHITL bots, all three runners) in order:

```bash
cd workflow-poc
# secrets injected + team.env sourced first; then:
python run_live_harness.py --introduce-defect
```

`--introduce-defect` makes the initial build deploy the genuinely buggy app so the
monitoring → defect → bug-fix loop fires against **real** App Insights. Other
flags: `--sim-build` (wire the ACA deploy without the bug), `--force-escalation`
(testbot stays silent so the SLA escalates to DBAI-BossBot), and `--reset`
(clear local run state and close the harness's own test incidents for a clean
baseline). The Playwright specs `live-e2e-setup.spec.ts` (configures the console)
and `live-e2e-drive.spec.ts` (drives and asserts every handoff) automate the
operator steps above.

### What "done" looks like

A completed production run shows, on **Pipeline** (expand the work item), a non-empty
**defects detected** list and a **spawned bug-fix intake run**, ending at
`PRODUCTION_COMPLETE` — i.e. the system found its own bug, fixed it, and verified
the fix, with humans only approving at the checkpoints.

---

## 10. Extending the flow to a more complex feature

The workflow engine is **generic** — intake normalization, DoR validation, gap
questions, AI planning, the HITL checkpoints, SLA/escalation, notifications, and
the defect → bug-fix loop are all reusable as-is. To run the same flow for a real,
more complex deliverable you customize **three things**; everything else stays the
same.

### 10.1 The three things you change

1. **The target application + how it's deployed.**
   The hello-world app is a placeholder. Replace it with your real service and
   replace the deploy step that ships it:
   - The build's merge/deploy stage currently calls a small deployment service
     (`hello_world_aca_deployment.py`) that toggles an env var on an ACA app.
     Swap this for your real deployment mechanism — your CI/CD pipeline, an
     `az containerapp`/Kubernetes deploy, a Terraform apply, etc. Keep the same
     contract: the stage receives the build context and returns success/failure.
   - **The artifact must be observable.** Defect detection only works if your app
     emits telemetry the monitoring provider can query (instrument it with App
     Insights / OpenTelemetry, or whatever your monitoring backend reads).

2. **The signal that defines "a defect" for your app.**
   Monitoring is pluggable via the `MonitoringProvider` abstraction
   (`monitoring_providers.py`). Hello-world uses
   `AzureAppInsightsMonitoringProvider` with a KQL query for failed requests. For
   a complex app you either:
   - tune the App Insights query to your app's real failure signature (specific
     exceptions, error rates, latency thresholds, failed dependencies), or
   - implement a new provider (Datadog, PagerDuty, Prometheus, synthetic checks)
     by subclassing `MonitoringProvider` and registering it in the factory.
   Whatever returns a `DefectSignal` drives the same automatic bug-fix loop.

3. **The Definition of Ready and the Jira target.**
   - In **Workflow Builder**, set the DoR criteria and gap-question templates that
     match your domain (a payments feature needs different "ready" criteria than a
     hello-world app). This is what decides when intake can proceed vs. must ask
     the Product Owner for more.
   - On **Watchers → Jira**, point at the real project key so issues land in the
     right backlog.

### 10.2 What you do *not* change

- **Intake** — feeding from ServiceNow incidents, normalization, and the
  clarify → re-validate loop work for any ticket content.
- **HITL** — the checkpoint/notification/reply machinery, the Approvals queue,
  SLA escalation, and auto-reject are domain-agnostic.
- **AI planning** — the planning agent generates an implementation brief from
  whatever the (now richer) requirements are.
- **The bug-fix loop** — a detected defect always spawns a bug-fix intake that
  re-enters the build workflow; clean re-deploy clears it.

### 10.3 Recommended path to your first real feature

1. **Start from the scenario.** Copy `hello-world-app/` to a new app, get it
   building and deploying through the same build stage, and confirm it appears on
   **Pipeline** — before adding complexity.
2. **Make it observable, then prove detection.** Wire your telemetry, point the
   monitoring provider at your real failure signal, and verify a deliberately
   broken deploy is detected on **Pipeline** (the hello-world
   `INTRODUCE_BUG` trick is the template: have a way to deploy a known-bad build
   to prove the loop).
3. **Author the DoR.** In **Workflow Builder**, encode what "ready to build" means
   for this feature; run a vague incident through the **HITL Path** to confirm the
   right clarifying questions are asked.
4. **Scale the HITL.** Keep humans at the same checkpoints (DoR clarification, dev
   PR, PR review, production verification). For higher-risk features, tighten the
   SLAs and require human (not SimHITL) approval; SimHITL remains a demo/CI tool.
5. **Iterate on the plan quality.** As features get more complex, refine the AI
   planning system prompt (on **Runtime**) and the DoR so the generated brief and
   the clarifying questions stay genuinely useful.

The guiding principle: **the platform automates the *process* (intake → build →
deploy → monitor → fix) and keeps humans at the decision points; you supply the
*content* (the app, its deploy, its "what is a defect" signal, and its Definition
of Ready).**

---

## 11. Quick start for a new operator

1. Open the console; complete the **Setup Wizard** (AI key + model).
2. On **Watchers**, confirm ServiceNow and Jira (set the Jira project key) and
   click **Test connection** on each.
3. On **Runtime**, set the conversation policy (channel, SLAs) and, for a demo,
   enable **SimHITL**.
4. On **Notification Routes**, add and test your HITL channel.
5. On **Watchers → Test**, click **Run HITL Path Test** to create a demo incident
   (or run the live harness — section 9).
6. Watch it flow on **Pipeline**; resolve any
   pauses on **Approvals** (or let SimHITL answer them); follow events on
   **Observability**.

---

*This document is a living reference. Keep it in step with the console as pages,
endpoints, and workflow behavior evolve.*
