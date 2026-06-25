# Feature Specification: Admin Console Information Architecture Redesign

**Feature Branch**: `feature/admin-console-ia` *(create on plan)*
**Spec Directory**: `specs/003-admin-console-ia`
**Created**: 2026-06-23
**Status**: Draft — clarification resolved 2026-06-23 (collaboration depth = shared visibility only)
**Input**: User description (paraphrased): "As a master UX designer, validate whether the admin console has the right tabs and experiences. Isn't 'Live Session' just the Pipeline? I wanted two people to be able to be in the application at once and test together, but Live Session seems duplicative — if it serves a real purpose, explain it. Do Agents and Workflows belong in different tabs or as modules in one tab? Should Runtime be part of Workflows or part of Config? Why is Observability separate from Runtime? Make sure the flow of the application actually makes sense. Also, the assistant's prompt input window is too small — it clips its own placeholder."

## Summary

The admin console has grown feature-by-feature into **13 flat top-level navigation items** with no grouping: Dashboard, Pipeline, Config, Channels, Review Queue, Runtime, Observability, Agents, Test a Repo, Apps, Live Session, Workflows, User Guide. The individual pages work, but the **information architecture (IA)** no longer reflects how an operator actually thinks about the system. Three problems dominate:

1. **The "what's happening now" view is split across four destinations.** Dashboard, Pipeline, Observability, and Live Session all answer some version of "what is the system doing right now / what did it do." An operator cannot tell which one to open, and the same event (e.g. a deployment) shows up in several of them with different framing. This is the source of the user's "isn't Live Session just the Pipeline?" question — the two *feel* duplicative because they live side-by-side as peer tabs while overlapping in purpose.

2. **The same settings have two front doors.** The AI/LLM settings panel is rendered on both the **Runtime** tab and inside **Config → AI**. "Runtime" itself bundles two unrelated concerns — workflow *policy* (SLAs, escalation, auto-reject, simulation HITL) and LLM *settings* — under one ambiguous name. An operator looking for "where do I set the model?" finds two answers, and "Runtime" tells them nothing about which concern lives there.

3. **Closely-related building blocks are scattered.** **Agents** and **Workflows** are two halves of one mental model (a workflow routes work to agents), yet sit as separate peer tabs. **Test a Repo** and **Apps** are both "run external code on demand," yet are separated by unrelated tabs. The nav order encodes no relationships, so the operator must hold the whole 13-item map in their head.

This feature redesigns the console's **navigation and grouping** so the flow matches the operator's mental model: a small number of clearly-named sections, each owning one job, with no destination duplicating another's purpose and no setting having two homes. It is an **IA and flow** change — it reorganizes, renames, consolidates, and (in one case) elevates existing experiences; it does not require rebuilding the underlying page functionality. It also fixes one concrete interaction defect: the assistant's composer input is too small and clips its placeholder text.

The redesign answers each of the user's questions with an explicit decision (see **Design Decisions** below), grounded in standard IA principles: group by user goal, one home per concept, names that describe the job, and progressive disclosure over flat breadth.

## Design Decisions *(the user's questions, answered)*

These are the substantive UX judgments this spec encodes. They are stated here so the reasoning is reviewable; the binding requirements follow in **Requirements**.

### D1 — "Live Session" vs "Pipeline": does Live Session serve a real purpose?

**Yes, but it is mis-framed as a peer of Pipeline, and that is why it reads as duplicative.** They are genuinely different:

- **Pipeline** is a *durable, status-oriented* view of work items (tickets) progressing intake → HITL → build → deploy → production → complete. It answers **"where does each piece of work stand?"** It is persistent and historical.
- **Live Session** is an *ephemeral, real-time* merged feed (repo-test runs + workflow execution logs + HITL checkpoints, polled every ~3s) intended for two people watching the same test as it happens. It answers **"what is occurring this second?"**

So Live Session is not literally Pipeline — but as a **separate top-level tab** it competes with Pipeline (and Dashboard and Observability) for "the place I look to see activity," which is exactly the confusion the user reported. **Decision:** Live Session's real value — a live, shared, real-time stream during paired testing — is preserved, but **not as a standalone destination**. It becomes a **real-time "Live" mode/view within the consolidated Activity area** (see D5), so there is one place to watch the system and the live feed is a lens on it, not a fourth competing tab. (The depth of the *collaboration* this enables — true presence/shared control vs. shared read-only visibility — is the one open clarification; see Clarifications.)

### D2 — The "two people testing together" need *(resolved 2026-06-23)*

The user's stated goal is **two people in the application at once, testing together** — but on reflection the user clarified the true nature of this: *"most of this process is automation that we're watching to make sure it functions correctly; I don't see the need for presence awareness or how the users would actually interact or collaborate in the tool."* That is the key insight. The two people are **not collaborating with each other** — they are **independently watching the same automated pipeline** to confirm it behaves. There is no shared editing, no handoff, no co-authoring.

**Decision:** Scope the capability to **shared real-time visibility only** — both people open the same Live view and see the same stream of automated events update in near-real-time. **No** presence indicators, **no** shared/locked controls, **no** conflict handling — these would model a collaboration that does not actually occur. The only human actions in the flow are HITL approvals, which already happen in the Review Queue and are already tied to the operator who took them; surfacing *that* in the feed is sufficient. This confirms and strengthens D1: "Live Session" is over-modeled as a collaboration surface; it is simply **Monitor in real-time mode**.

### D3 — Agents and Workflows: separate tabs or modules in one tab?

**One section, two modules.** Workflows orchestrate Agents; operators reason about them together. Keeping them as distant peer tabs fragments a single mental model. **Decision:** Group them under one **"Automation"** (working name) area with Agents and Workflows as sibling views within it. This also gives the workflow *policy* settings a natural home (see D4).

### D4 — "Runtime": part of Workflows or part of Config? And the duplicate AI panel

**Split it; the name "Runtime" goes away.** Runtime currently holds two unrelated things:

- **Workflow policy** (response/escalation SLAs, auto-reject, re-open, multi-response strategy, simulation HITL) — this governs *how workflows behave*, so it belongs with **Automation/Workflows** (D3).
- **AI/LLM settings** (provider, model, key, system prompt, temperature) — this is system configuration and is **already** in **Config → AI**. Having it in two places is a defect, not a feature. **Decision:** the LLM settings live in **Config** only (single home); the policy settings move next to Workflows. No tab is named the ambiguous "Runtime."

### D5 — Why is Observability separate from Runtime?

The *configure-vs-monitor* split is legitimate in principle — "how should it behave" (write) is a different job from "how did it behave" (read). **So Observability being separate from configuration is correct.** The actual problem is different: **monitoring is itself fragmented across Dashboard + Pipeline + Observability + Live Session.** **Decision:** consolidate those four into one **"Activity / Monitor"** area with distinct views — an at-a-glance Overview, the Pipeline timeline, health/HITL Metrics, and the real-time Live feed (D1) — so there is exactly one place to answer "what's happening," with sub-views for different altitudes. Observability/metrics is a view inside Monitor, not a competing tab, and remains separate from the Configuration area where settings are changed.

### D6 — Other observations (master-UX pass)

- **Channels** (notification routes) is configuration and can fold under **Configuration** rather than standing as its own top-level tab.
- **Review Queue** is an *action inbox* (approve/reject HITL) and is genuinely distinct from passive monitoring — it stays a first-class destination (operators come to the console specifically to clear it).
- **Test a Repo** and **Apps** are both "run external code on demand" and belong together (working name **"Repos & Apps"** or **"Run"**).
- **User Guide** stays as help, reachable from a persistent location rather than buried in the primary work nav.
- **Target shape:** roughly **5–6 grouped sections** instead of 13 flat items, e.g. *Monitor*, *Approvals*, *Automation*, *Configuration*, *Repos & Apps*, plus persistent *Assistant* and *Help*. Exact labels are open to refinement during planning; the binding requirement is the grouping and de-duplication, not the specific words.

### D7 — Assistant composer is too small

The always-present assistant's input box renders as a short single line that **clips its own placeholder text** ("…what to build" is cut off). For an assistant that is meant to be the primary authoring surface, the composer must comfortably show its placeholder and a few lines of a typed prompt, and grow as the user types. **Decision:** the composer is sized to show its full placeholder and multiple lines, and expands with input up to a reasonable cap before scrolling.

## User Scenarios & Testing *(mandatory)*

### User Story 1 — An operator finds the one right place to do a job (Priority: P1)

A new operator opens the console and, without training, can correctly predict which section to open for a given goal — see what's happening, clear approvals, change a setting, manage automation — because sections are grouped by goal and named for the job they do.

**Why this priority**: The core complaint is that the flow doesn't make sense and tabs feel duplicative. If an operator still cannot predict where things live, the redesign has failed regardless of any other improvement.

**Independent Test**: Give an operator unfamiliar with the new layout a list of goals ("find where work item INC123 stands," "approve a pending PR," "change the LLM model," "see live activity while a teammate runs a test," "edit a workflow's escalation SLA"). Confirm they reach the correct section on the first try at a high rate, with no goal having two equally-plausible destinations.

**Acceptance Scenarios**:

1. **Given** the redesigned nav, **When** an operator wants to see overall activity, **Then** there is exactly one obvious destination (Monitor), and Pipeline, metrics, and the live feed are views within it rather than competing top-level tabs.
2. **Given** an operator wants to change the LLM model, **When** they look for it, **Then** it appears in exactly one place (Configuration), and no other tab offers a second copy of the same settings.
3. **Given** an operator wants to work with agents or workflows, **When** they navigate, **Then** both are reached from a single Automation section as related views, not from two unrelated tabs.

### User Story 2 — Two people watch the same automation in real-time (Priority: P1)

Two teammates are both in the console during a test run. Each independently sees the same live stream of automated pipeline events updating in near-real-time, so both can confirm the automation behaved correctly. They are observers of the same automation, not collaborators acting on each other's work.

**Why this priority**: This is the user's originally-stated reason for the Live Session concept, correctly scoped: the value is **shared real-time visibility into automation**, not collaboration mechanics. Preserving this as a real-time view (rather than a separate tab) is what justifies keeping the capability instead of deleting a duplicative-looking destination.

**Independent Test**: Two users open the Monitor → Live view during the same repo test. Confirm both see the same real-time events within a few seconds of each event occurring.

**Acceptance Scenarios**:

1. **Given** a live test run, **When** two operators view the Live feed, **Then** both see the same stream of repo-test, workflow, and HITL events updating in near-real-time.
2. **Given** a HITL approval taken during the session (the only human action in the flow), **When** it appears in the feed, **Then** it is shown alongside the operator who took it (consistent with the Review Queue), with no additional collaboration machinery.
3. **Given** the Live feed, **When** an operator opens it, **Then** it is reached as a view within Monitor and is clearly distinguished (real-time, ephemeral) from the durable Pipeline view in the same section.

### User Story 3 — No setting has two homes; no destination duplicates another (Priority: P1)

An operator can change any system setting in exactly one place, and every top-level destination owns a distinct job, so the same concept never appears as two competing tabs.

**Why this priority**: Duplication (Runtime/Config AI panel; the four overlapping activity views) is the concrete mechanism behind "the flow doesn't make sense." Eliminating it is what makes the IA trustworthy.

**Independent Test**: Enumerate every setting and every top-level destination. Confirm each setting resolves to a single owning location and each destination has a one-sentence purpose that does not overlap another's.

**Acceptance Scenarios**:

1. **Given** the AI/LLM settings, **When** an operator searches the console, **Then** they are editable in one location only, with no duplicate panel elsewhere.
2. **Given** the workflow policy settings (SLAs, escalation, auto-reject, simulation HITL), **When** an operator looks for them, **Then** they sit with Automation/Workflows and are no longer under a tab named "Runtime."
3. **Given** the full set of top-level destinations, **When** each is described in one sentence, **Then** no two descriptions overlap in primary purpose.

### User Story 4 — The console feels coherent at a glance (Priority: P2)

An operator perceives a small number of meaningful sections rather than a long flat list, and related capabilities sit next to each other.

**Why this priority**: Reducing 13 flat items to a handful of grouped sections is what lowers cognitive load and makes the app feel designed rather than accreted. It is high-value but secondary to removing outright duplication (Stories 1–3).

**Independent Test**: Show the new nav to an operator and ask them to describe the app's major areas. Confirm they name a small set of coherent groups and can place each old capability under one of them without hesitation.

**Acceptance Scenarios**:

1. **Given** the redesigned nav, **When** an operator scans it, **Then** they see roughly 5–6 grouped sections rather than 13 ungrouped items.
2. **Given** the grouped nav, **When** an operator looks for two related capabilities (e.g. Agents and Workflows, or Test a Repo and Apps), **Then** they find them adjacent within the same section.

### User Story 5 — The assistant composer is comfortable to use (Priority: P2)

An operator using the always-present assistant sees the full placeholder prompt and can type a multi-line request that the input grows to accommodate.

**Why this priority**: The assistant is positioned as the primary authoring surface; a composer that clips its own placeholder undermines that role. It is a contained interaction fix, independent of the IA work.

**Independent Test**: Open the assistant on a typical window size. Confirm the placeholder is fully visible (not clipped), and that typing several lines expands the input up to a cap before it scrolls internally.

**Acceptance Scenarios**:

1. **Given** the assistant composer at a typical window size, **When** it is empty, **Then** its placeholder text is fully visible and not cut off.
2. **Given** the composer, **When** the operator types multiple lines, **Then** the input grows to show them up to a reasonable maximum height, after which it scrolls internally.

### Edge Cases

- **Deep links / bookmarks** to old routes (e.g. `/runtime`, `/live`, `/observability`) must not dead-end; they should resolve to the new owning location so existing bookmarks and in-app links keep working.
- **In-app references** (e.g. Dashboard "recently completed" linking to Pipeline) must point at the new consolidated locations.
- **Dev-mode-gated capabilities** (simulation HITL, Test tab, agent creation) must retain their gating after being regrouped — regrouping must not expose a hidden capability.
- **Empty states**: each consolidated section must read sensibly when its sub-views have no data (e.g. Monitor with no active work, Live feed with no events).
- **Permission/role boundaries**: if any capability was implicitly separated by who uses it, consolidating must not grant access a user did not previously have.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: The console MUST present its capabilities as a small set of grouped sections (target 5–6) organized by user goal, rather than as a flat list of ~13 peer tabs.
- **FR-002**: The "what's happening now / what happened" capabilities currently split across Dashboard, Pipeline, Observability, and Live Session MUST be consolidated into a single **Monitor** area, with distinct non-overlapping views (at-a-glance overview, durable Pipeline timeline, health/HITL metrics, and a real-time Live feed).
- **FR-003**: The real-time activity feed (formerly Live Session) MUST be preserved as a **view within Monitor**, clearly distinguished as real-time/ephemeral from the durable Pipeline view, and MUST NOT exist as a competing top-level destination.
- **FR-004**: Agents and Workflows MUST be reachable from a single **Automation** section as related sibling views, not as two unrelated top-level tabs.
- **FR-005**: Workflow policy settings (response/escalation SLAs, auto-reject, re-open, multi-response strategy, simulation HITL) MUST be located with the Automation/Workflows area and MUST NOT live under a tab named "Runtime."
- **FR-006**: AI/LLM settings (provider, model, key, system prompt, temperature, integration mode) MUST be editable in exactly one location (Configuration) with no duplicate panel elsewhere in the console.
- **FR-007**: The ambiguous "Runtime" top-level tab MUST be removed as a destination, its two concerns reassigned per FR-005 and FR-006.
- **FR-008**: Notification channels (currently "Channels") MUST be grouped under Configuration rather than standing as a separate top-level destination.
- **FR-009**: "Test a Repo" and "Apps" MUST be grouped together as related "run external code on demand" capabilities within one section.
- **FR-010**: The Review Queue (HITL approve/reject inbox) MUST remain a first-class, directly-reachable destination distinct from passive monitoring.
- **FR-011**: Every top-level destination MUST have a single distinct primary purpose; no two destinations may share the same primary purpose.
- **FR-012**: Every existing route MUST continue to resolve — old paths (e.g. `/runtime`, `/live`, `/observability`, `/routes`) MUST redirect or map to their new owning location so existing bookmarks and in-app links do not break.
- **FR-013**: During paired testing, two operators viewing the Live feed MUST independently see the same real-time stream of automated events. HITL approvals (the only human actions) MUST be shown alongside the operator who took them, consistent with the Review Queue. The feature MUST NOT add presence indicators, shared/locked controls, or conflict handling — the tool models observation of automation, not user-to-user collaboration.
- **FR-014**: Regrouping MUST preserve all existing gating and permission boundaries (e.g. dev-mode-gated simulation HITL, Test tab, agent creation) — no capability may become reachable that was previously hidden or restricted.
- **FR-015**: The assistant composer MUST display its full placeholder text without clipping and MUST grow with multi-line input up to a reasonable maximum height before scrolling internally.
- **FR-016**: The User Guide / help MUST remain reachable from a persistent location rather than occupying a slot in the primary work navigation.
- **FR-017**: The redesign MUST NOT remove any capability that exists today; every current capability must map to exactly one place in the new structure.

### Key Entities

- **Navigation Section**: a top-level grouped area of the console (e.g. Monitor, Approvals, Automation, Configuration, Repos & Apps), owning one user goal and containing one or more views.
- **View**: a sub-destination within a section (e.g. Monitor → Overview / Pipeline / Metrics / Live), each with a single purpose.
- **Setting**: a configurable value (integration credential, AI/LLM parameter, workflow policy) that must resolve to exactly one owning location.
- **Activity Event**: a timestamped occurrence (repo-test run, workflow log line, HITL checkpoint) surfaced in the Monitor/Live view, optionally attributed to a person.
- **Capability Map**: the explicit mapping from each of today's 13 destinations to its place in the new structure (used to prove FR-017 — nothing lost).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An operator unfamiliar with the new layout reaches the correct section for a given goal on the first attempt in at least **90%** of trials across a representative set of goals.
- **SC-002**: The number of top-level navigation destinations is reduced from **13 to 5–6** grouped sections.
- **SC-003**: **Zero** settings have more than one editing location (verified by enumerating every setting and its owning location).
- **SC-004**: **Zero** pairs of top-level destinations share the same one-sentence primary purpose (verified by the destination purpose enumeration).
- **SC-005**: **100%** of today's capabilities are present in the new structure, each mapped to exactly one location (verified against the Capability Map).
- **SC-006**: **100%** of pre-existing routes/bookmarks resolve to a valid location after the change (no dead links).
- **SC-007**: Two operators in a paired session both observe the same activity event within **5 seconds** of its occurrence; HITL approvals show the acting operator in **100%** of cases. No presence/collaboration UI is introduced.
- **SC-008**: The assistant composer shows its full placeholder with **no clipping** at standard window sizes, and expands to show at least **4–5 lines** of typed input before internal scrolling.
- **SC-009**: Time for an operator to locate a specific setting (e.g. the LLM model) drops measurably versus the current layout (target: under **15 seconds**, single navigation path).

## Assumptions

- This is an IA/flow and grouping redesign over **existing** page functionality; the underlying capabilities (Pipeline data, Observability metrics, agent registry, workflow viewer, config forms) remain and are re-homed, not rebuilt.
- The audience is internal operators/POs/admins using the console to drive and observe the AI SDLC pipeline; there is no anonymous public audience.
- Section labels in this spec (Monitor, Automation, Repos & Apps, etc.) are working names; exact wording is finalized during planning and is not itself a binding requirement (the grouping and de-duplication are).
- "Two people testing together" means **shared real-time visibility into automation only** (resolved 2026-06-23). The tool is an observation surface for an automated pipeline, not a user-to-user collaboration surface; presence indicators, shared/locked controls, and conflict resolution are explicitly excluded.
- Existing dev-mode gating, per-user key storage, and theme/font controls continue to function unchanged.

## Out of Scope

- Rebuilding or redesigning the internals of any individual page (e.g. changing what metrics Observability computes, or how agents are authored).
- Backend/data-model changes beyond what is needed to attribute activity events to people and to keep old routes resolving.
- Authentication/identity system changes (beyond surfacing an already-known operator identity for attribution).
- Mobile-specific redesign beyond ensuring the grouped nav and composer behave acceptably at small widths.
- Visual restyling/branding unrelated to the IA change and the composer fix.

## Clarifications

### Resolved

1. **Collaboration depth for "two people testing together"** (2026-06-23) — **Shared real-time visibility only.** The user clarified the process is mostly automation being watched for correctness, with no real user-to-user interaction in the tool. Scope is limited to both operators seeing the same live event stream; HITL approvals show the acting operator. Presence awareness, shared/locked controls, and conflict handling are explicitly out of scope. Reflected in D2, User Story 2, FR-013, SC-007, and Assumptions.
