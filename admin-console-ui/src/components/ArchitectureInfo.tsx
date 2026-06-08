// ArchitectureInfo — an architect-facing companion to the plain-language InfoTip.
//
// The field-level InfoTips explain things "like a child" (what each control is for). This is the
// technical counterpart: a single button in the app header that, for whatever page you're on,
// answers what the LangGraph framework drives, what the LLM does, what the Admin Console (our own code)
// owns, where the data physically lives, and who governs it. Content lives in one reviewable
// ARCHITECTURE_FACTS map. The popover renders into a portal so it is never clipped by a page
// container's overflow and never runs off the screen edge.
import { useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocation } from 'react-router-dom';

export interface ArchitectureFacts {
  /** One-line, slightly-technical "what this page is" for an architect. */
  summary: string;
  /** What the LangGraph framework itself drives on this page (vs. our code). */
  langgraph: string;
  /** The LLM's responsibility here, or "None". */
  llm: string;
  /** What the Admin Console (our own application code) owns. */
  lgBuilder: string;
  /** Where the data/behavior physically lives (table, external system, in-memory, UI-only). */
  livesIn: string;
  /** Who/what governs or controls it (config, toggle, rules, code). */
  governedBy: string;
  /** Optional paid/managed services that could enhance this page — never required (free path works). */
  paidEnhancements: string;
}

export type ArchitecturePageKey =
  | 'dashboard'
  | 'pipeline'
  | 'config'
  | 'routes'
  | 'reviewQueue'
  | 'runtime'
  | 'observability'
  | 'agents'
  | 'playbooks'
  | 'workflowRoutes'
  | 'guide';

export const ARCHITECTURE_FACTS: Record<ArchitecturePageKey, ArchitectureFacts> = {
  dashboard: {
    summary: 'A read-only rollup of live workflow health — counts and recent activity.',
    langgraph: 'None directly. The numbers are aggregated from what the LangGraph runs have already written.',
    llm: 'None.',
    lgBuilder: 'Our code: the API aggregates the counts (pending approvals, active channels, active agents) and this React page renders them.',
    livesIn: 'Derived live from the admin-console SQLite DB (full_config + workflow_stop_events). It has no table of its own.',
    governedBy: 'Nothing to configure here — it reflects whatever the other pages have set.',
    paidEnhancements: 'Optional: a managed observability tier (LangSmith, or Langfuse Cloud) adds hosted dashboards + alerting on these metrics. The free self-hosted path covers it today.',
  },
  pipeline: {
    summary: 'Per-ticket, end-to-end status from a ServiceNow ticket through to production.',
    langgraph: "LangGraph's StateGraph runs each ticket's intake flow (nodes + conditional edges, async ainvoke); the live graph state is checkpointed as it runs.",
    llm: 'During a run the Validator and Gap agents call an LLM via LangChain chat models (with_structured_output for the DoR verdict). The view itself just reads the results.',
    lgBuilder: 'Our code: the intake + build runners (deploy is the SDLC terminal) plus the production monitoring watcher, the execution-log writer, and this read-only timeline UI.',
    livesIn: 'SQLite: workflow_execution_log, build_workflow_runs (admin DB); live workflow state in workflow_state.sqlite3 via LangGraph\'s native checkpointer (thread_id == run_id) — no custom checkpointer.',
    governedBy: 'The intake + build runners plus the workflow blueprint and runtime config.',
    paidEnhancements: 'Optional: LangGraph Platform/Server adds hosted run history, replay/time-travel, and webhooks; LangSmith gives a hosted per-run trace timeline. Free path: live astream + this view.',
  },
  config: {
    summary: 'Connections to external systems, the Definition-of-Ready rules, watchers, and live test scenarios.',
    langgraph: 'None. These are the inputs the LangGraph runs consume (credentials, rules) — not part of the graph itself.',
    llm: 'None directly — this is configuration. The DoR rules set here shape what the LLM validator/gap agents are asked to check.',
    lgBuilder: 'Our code: the connector adapters (ServiceNow / Jira / GitHub), the watcher definitions, the DoR rule set, and the live-test harness.',
    livesIn: 'SQLite full_config (servicenow_json / jira_json / github_json / validation_json) and agent_records for watchers, in the admin DB.',
    governedBy: 'You, here. Saved credentials are preserved across partial saves.',
    paidEnhancements: 'None needed — connectors are self-hosted and free. (Enterprise iPaaS/connector platforms exist but are external to LangGraph and not required.)',
  },
  routes: {
    summary: 'Where the system posts alerts (Discord / Teams / Slack / Webex) when a workflow stops, completes, or errors.',
    langgraph: 'None. Notifications are fired by our HITL coordinator when a run reaches a checkpoint.',
    llm: 'None.',
    lgBuilder: 'Our code: a MultiChannelNotifier fans each event out to every enabled channel, with a webhook adapter per platform.',
    livesIn: 'SQLite full_config (notification_channels) in the admin DB. Discord webhooks are plain outbound URLs bound to one channel.',
    governedBy: 'Per-channel toggles (notify on stop / complete / error). The escalation channel is escalation-only (SLA-breach), separate from the HITL post.',
    paidEnhancements: 'None needed — webhooks are free. (A managed incident/alerting tool like PagerDuty could front escalations, but it is optional and external.)',
  },
  reviewQueue: {
    summary: 'The human-in-the-loop queue: workflows paused, waiting for a person to approve or answer.',
    langgraph: "LangGraph pauses the run with its native interrupt() primitive and resumes it with Command(resume=…) — the pause/resume is a LangGraph built-in, not hand-rolled.",
    llm: 'None for the queue mechanics. The clarification questions shown come from the Gap agent (LLM).',
    lgBuilder: 'Our code: the HITL coordinator creates the checkpoint record, lists it here, and feeds your decision back into the graph via Command(resume).',
    livesIn: 'SQLite workflow_stop_events (+ workflow_stop_responses) in the admin DB for the UI queue; the paused graph state is owned by LangGraph\'s checkpointer in workflow_state.sqlite3 (thread_id == run_id).',
    governedBy: 'is_not_ready_path_enabled gates whether pauses happen; conversation_policy sets the SLA, auto-reject, and SimHITL behavior.',
    paidEnhancements: 'Optional: LangGraph Platform/Server offers a managed HITL run-queue (Threads/Runs APIs, webhooks, HA durability) that could replace the self-hosted runner + queue index. Free path: OSS interrupt() + Postgres checkpointer scales fine.',
  },
  runtime: {
    summary: 'How the workflow behaves at run time: the SimHITL toggle, SLA timers, and the AI provider / model / key.',
    langgraph: 'None. These settings are read by the runner each poll cycle and applied to the LangGraph runs.',
    llm: 'Defines WHICH LLM (provider + model) and the key used. The key is per-user — entered here or via the assistant, never baked into the deployment.',
    lgBuilder: 'Our code: the runner re-reads these each cycle and hot-reloads the LLM-backed agents; the SLA enforcement loop.',
    livesIn: 'SQLite full_config (runtime_json: conversation_policy + ai_runtime) in the admin DB. The key is stored obfuscated (RAW_KEY:…).',
    governedBy: 'You, here (or the assistant). The console is the source of truth — the runner follows it, including the integration mode.',
    paidEnhancements: 'Optional: a managed LLM gateway / enterprise model plan adds higher rate limits, SLAs, and zero-retention guarantees; LangSmith adds hosted prompt + eval management. Free path: per-user BYO keys.',
  },
  observability: {
    summary: 'HITL review metrics and the LLM trace connection (Langfuse / App Insights / LangSmith).',
    langgraph: 'None. Trace spans are emitted as the LangGraph runs execute.',
    llm: "Each LLM call emits a generation span linked to the run's trace id.",
    lgBuilder: 'Our code: the trace sinks emit to the configured provider; the execution log feeds the on-page metrics.',
    livesIn: 'Traces live in the EXTERNAL provider (Langfuse / App Insights) — not our DB. The metrics derive from SQLite workflow_execution_log.',
    governedBy: 'WORKFLOW_OBSERVABILITY_PROVIDER plus the provider keys.',
    paidEnhancements: 'This is the clearest paid-vs-free fork: LangSmith (hosted) or Langfuse Cloud are managed tracing/eval/dashboards. We run Langfuse self-hosted today (free) — keep it; a hosted tier only buys managed HA/retention.',
  },
  agents: {
    summary: 'The single-purpose agents (workers + watchers) the Supervisor routes work to. You author them by describing them to the assistant; this page is where you review and configure them.',
    langgraph: 'None directly — agents are the units the Supervisor invokes inside the LangGraph run.',
    llm: 'Some are LLM-backed (Validator, Gap questioner, Discord intent); others are deterministic (Intake, Jira author, the pollers).',
    lgBuilder: "Our code: the agent registry (metadata) + the actual implementations (agent_services + the watcher loops) + this Agents page. The assistant authors agents (create_agent); the page is verify-only for identity and editable only for the config knobs (model, connectors).",
    livesIn: 'SQLite agent_records (record_json) in the admin DB; the built-ins are re-seeded from code on every cold start.',
    governedBy: 'The registry and the is_builtin flag. The Supervisor routes by each agent’s description. Identity is authored via the assistant; model/connectors are configured here.',
    paidEnhancements: 'Optional: LangGraph Studio (Platform) gives a visual agent debugger; LangSmith adds eval/regression suites for agent quality. Free path: this page + the assistant + tests.',
  },
  playbooks: {
    summary: 'Registered, gated flows the Supervisor runs (today: Playbook #1, the SDLC flow).',
    langgraph: 'LangGraph provides the StateGraph that the Supervisor compiles a flow into.',
    llm: 'None — the Supervisor routes deterministically along the rails, not via an LLM.',
    lgBuilder: 'Our code: the Playbook data model, the Supervisor + SDLC rails, and the graph rendering. The assistant authors new ones — it drafts a flow, the draft auto-opens here, and you review + approve before it is saved.',
    livesIn: "SQLite playbooks table (record_json) in the admin DB. Playbook #1's executable form is supervisor:SDLC_RAILS (code).",
    governedBy: 'The SupervisorRails constants; source = built-in vs generated. Generated playbooks are linear today (a branchy spec gets a linear approximation).',
    paidEnhancements: 'Optional: LangGraph Studio (Platform) offers a visual graph editor/debugger for flows; LangSmith for flow-level evals. Free path: this viewer + assistant authoring.',
  },
  workflowRoutes: {
    summary: 'Route incoming ServiceNow tickets to different pipeline blueprints based on their field values — e.g. send security incidents to a hardened pipeline, feature requests to the standard SDLC.',
    langgraph: 'The runner resolves the matching blueprint at intake time and compiles a dedicated LangGraph StateGraph per blueprint. Each graph is cached by blueprint_id — no recompile per poll cycle.',
    llm: 'None — routing is fully deterministic (field/operator/value string matching). No LLM is involved in evaluating routing rules.',
    lgBuilder: 'Our code: workflow_router.py evaluates routing rules (equals / not_equals / contains / starts_with, dotted-path fields, AND logic, first-match-wins order) and an orchestrator factory hands the right compiled graph to the intake trigger.',
    livesIn: 'SQLite full_config (workflow_blueprints_json) in the admin DB. Each blueprint serialises its routing rules and pipeline step list as JSON.',
    governedBy: 'Named blueprints and their routing rules are defined here. Order matters — evaluation is top-to-bottom, first match wins. The default blueprint (is_default=true) is the fallback for unmatched tickets.',
    paidEnhancements: 'None needed — routing is built-in and deterministic. Enterprise customers could layer an ML-based ticket classifier upstream to populate a "predicted_category" SNow field that these rules then match on.',
  },
  guide: {
    summary: 'The in-app user manual.',
    langgraph: 'None.',
    llm: 'None — but this is the same manual the assistant reads as its source of truth.',
    lgBuilder: 'Our code: a Markdown document rendered in-app, bundled into the backend image so the assistant shares one source.',
    livesIn: 'A Markdown file in the repo/image (admin-console-guide.md). No database.',
    governedBy: 'Edited in the repository.',
    paidEnhancements: 'None.',
  },
};

/** Map the current route to its architecture facts + a human label for the popover header. */
const ROUTE_ARCHITECTURE: { matches: (pathname: string) => boolean; key: ArchitecturePageKey; label: string }[] = [
  { matches: (p) => p === '/', key: 'dashboard', label: 'Dashboard' },
  { matches: (p) => p.startsWith('/pipeline'), key: 'pipeline', label: 'Pipeline' },
  { matches: (p) => p.startsWith('/watchers'), key: 'config', label: 'Config' },
  { matches: (p) => p.startsWith('/routes'), key: 'routes', label: 'Channels' },
  { matches: (p) => p.startsWith('/approvals'), key: 'reviewQueue', label: 'Review Queue' },
  { matches: (p) => p.startsWith('/runtime'), key: 'runtime', label: 'Runtime' },
  { matches: (p) => p.startsWith('/observability'), key: 'observability', label: 'Observability' },
  { matches: (p) => p.startsWith('/agents'), key: 'agents', label: 'Agents' },
  { matches: (p) => p.startsWith('/playbooks'), key: 'playbooks', label: 'Playbooks' },
  { matches: (p) => p.startsWith('/workflow-routes'), key: 'workflowRoutes', label: 'Workflows' },
  { matches: (p) => p.startsWith('/guide'), key: 'guide', label: 'User Guide' },
];

export function resolveArchitectureForPath(pathname: string): { key: ArchitecturePageKey; label: string } | null {
  const match = ROUTE_ARCHITECTURE.find((entry) => entry.matches(pathname));
  return match ? { key: match.key, label: match.label } : null;
}

const ROWS: { key: keyof ArchitectureFacts; label: string; icon: string }[] = [
  { key: 'langgraph', label: 'LangGraph framework', icon: '🧩' },
  { key: 'llm', label: 'LLM responsibility', icon: '🤖' },
  { key: 'lgBuilder', label: 'Admin Console (our code)', icon: '🏗️' },
  { key: 'livesIn', label: 'Where it lives', icon: '🗄️' },
  { key: 'governedBy', label: 'Governed by', icon: '⚖️' },
  { key: 'paidEnhancements', label: 'Paid upgrades (optional)', icon: '💳' },
];

const POPOVER_WIDTH = 352; // px — w-[22rem]
const EDGE_MARGIN = 8;

/** The button + portal popover. Reused by the header button and by the per-key wrapper (tests). */
function ArchitecturePopover({ facts, pageLabel }: { facts: ArchitectureFacts; pageLabel?: string }) {
  const buttonRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number } | null>(null);

  useLayoutEffect(() => {
    if (!open || !buttonRef.current) return;
    const rect = buttonRef.current.getBoundingClientRect();
    const left = Math.min(Math.max(rect.left, EDGE_MARGIN), window.innerWidth - POPOVER_WIDTH - EDGE_MARGIN);
    setCoords({ top: rect.bottom + 6, left });
  }, [open]);

  return (
    <>
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-label="Architecture details"
        title="Architecture: what drives this page (LangGraph / LLM / Admin Console), where the data lives, and who governs it"
        className="inline-flex items-center gap-1 rounded-md border border-violet-500/40 px-2 py-0.5 text-[11px] font-medium text-violet-500 hover:border-violet-400 hover:text-violet-400 dark:text-violet-300 dark:hover:text-violet-200 select-none"
      >
        <span aria-hidden>⌗</span> Architecture
      </button>
      {open &&
        coords &&
        createPortal(
          <>
            {/* Click-away backdrop. */}
            <div className="fixed inset-0 z-[90]" onClick={() => setOpen(false)} />
            <div
              role="dialog"
              aria-label="Architecture details"
              style={{ position: 'fixed', top: coords.top, left: coords.left, width: POPOVER_WIDTH }}
              className="z-[100] max-w-[92vw] rounded-xl border border-violet-500/30 bg-gray-900 p-4 text-left shadow-2xl shadow-black/50"
            >
              <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-violet-300/80">
                Architecture{pageLabel ? ` · ${pageLabel}` : ''}
              </div>
              <p className="mb-3 text-sm text-gray-200">{facts.summary}</p>
              <div className="space-y-2">
                {ROWS.map((row) => (
                  <div key={row.key}>
                    <div className="text-[11px] font-semibold text-gray-400">
                      <span aria-hidden>{row.icon}</span> {row.label}
                    </div>
                    <div className="text-xs leading-relaxed text-gray-300">{facts[row.key]}</div>
                  </div>
                ))}
              </div>
            </div>
          </>,
          document.body,
        )}
    </>
  );
}

/**
 * The header indicator: resolves the current route to its architecture facts and renders the
 * button + popover. Renders nothing on routes with no mapping. Drop this next to the app brand
 * in the header so it sits beside "Admin Console".
 */
export function HeaderArchitectureButton() {
  const { pathname } = useLocation();
  const resolved = resolveArchitectureForPath(pathname);
  if (!resolved) return null;
  return <ArchitecturePopover facts={ARCHITECTURE_FACTS[resolved.key]} pageLabel={resolved.label} />;
}

/** Direct per-key indicator (used in tests / anywhere the route can't be inferred). */
export function ArchitectureInfo({ page }: { page: ArchitecturePageKey }) {
  const facts = ARCHITECTURE_FACTS[page];
  if (!facts) return null;
  return <ArchitecturePopover facts={facts} />;
}
