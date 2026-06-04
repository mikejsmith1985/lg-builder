// ArchitectureInfo — an architect-facing companion to the plain-language InfoTip.
//
// The InfoTip explains a feature "like a child" (what it's for). This indicator answers the
// next questions a developer/architect asks about a page: what does the LangGraph framework
// actually drive here, what is the LLM's responsibility, what does LG-Builder (our own code)
// own, where does the data physically live (SQLite table? external system? in-memory graph
// state? UI-only?), and who governs it. Content is centralized in ARCHITECTURE_FACTS so it
// stays accurate and reviewable in one place.
import { useState } from 'react';

export interface ArchitectureFacts {
  /** One-line, slightly-technical "what this page is" for an architect. */
  summary: string;
  /** What the LangGraph framework itself drives on this page (vs. our code). */
  langgraph: string;
  /** The LLM's responsibility here, or "None". */
  llm: string;
  /** What LG-Builder (our own application code) owns. */
  lgBuilder: string;
  /** Where the data/behavior physically lives (table, external system, in-memory, UI-only). */
  livesIn: string;
  /** Who/what governs or controls it (config, toggle, rules, code). */
  governedBy: string;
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
  | 'guide';

export const ARCHITECTURE_FACTS: Record<ArchitecturePageKey, ArchitectureFacts> = {
  dashboard: {
    summary: 'A read-only rollup of live workflow health — counts and recent activity.',
    langgraph: 'None directly. The numbers are aggregated from what the LangGraph runs have already written.',
    llm: 'None.',
    lgBuilder: 'Our code: the API aggregates the counts (pending approvals, active channels, configured rules) and this React page renders them.',
    livesIn: 'Derived live from the admin-console SQLite DB (full_config + workflow_stop_events). It has no table of its own.',
    governedBy: 'Nothing to configure here — it reflects whatever the other pages have set.',
  },
  pipeline: {
    summary: 'Per-ticket, end-to-end status from a ServiceNow ticket through to production.',
    langgraph: "LangGraph's StateGraph runs each ticket's intake flow (nodes + conditional edges, async ainvoke); the live graph state is checkpointed as it runs.",
    llm: 'During a run the Validator and Gap agents call an LLM. The view itself just reads the results.',
    lgBuilder: 'Our code: the three phase runners (intake / build / production), the execution-log writer, and this read-only timeline UI.',
    livesIn: 'SQLite: workflow_execution_log, build_workflow_runs, production_workflow_runs (admin DB); live intake state in workflow_state.sqlite3 via our SQLiteStateCheckpointer.',
    governedBy: 'The three phase runners plus the workflow blueprint and runtime config.',
  },
  config: {
    summary: 'Connections to external systems, the Definition-of-Ready rules, watchers, and live test scenarios.',
    langgraph: 'None. These are the inputs the LangGraph runs consume (credentials, rules) — not part of the graph itself.',
    llm: 'None directly — this is configuration. The DoR rules set here shape what the LLM validator/gap agents are asked to check.',
    lgBuilder: 'Our code: the connector adapters (ServiceNow / Jira / GitHub), the watcher definitions, the DoR rule set, and the live-test harness.',
    livesIn: 'SQLite full_config (servicenow_json / jira_json / github_json / validation_json) and agent_records for watchers, in the admin DB.',
    governedBy: 'You, here. Saved credentials are preserved across partial saves.',
  },
  routes: {
    summary: 'Where the system posts alerts (Discord / Teams / Slack / Webex) when a workflow stops, completes, or errors.',
    langgraph: 'None. Notifications are fired by our HITL coordinator when a run reaches a checkpoint.',
    llm: 'None.',
    lgBuilder: 'Our code: a MultiChannelNotifier fans each event out to every enabled channel, with a webhook adapter per platform.',
    livesIn: 'SQLite full_config (notification_channels) in the admin DB. Discord webhooks are plain outbound URLs bound to one channel.',
    governedBy: 'Per-channel toggles (notify on stop / complete / error). The escalation channel is escalation-only (SLA-breach), separate from the HITL post.',
  },
  reviewQueue: {
    summary: 'The human-in-the-loop queue: workflows paused, waiting for a person to approve or answer.',
    langgraph: 'LangGraph routes a not-ready ticket to a pause node — but the interrupt/resume itself is our code, not a LangGraph built-in.',
    llm: 'None for the queue mechanics. The clarification questions shown come from the Gap agent (LLM).',
    lgBuilder: 'Our code: the HITL coordinator creates the checkpoint, persists it, lists it here, and resumes the graph on your decision.',
    livesIn: 'SQLite workflow_stop_events (+ workflow_stop_responses) in the admin DB; a disk-backed checkpoint JSON for recovery; the paused graph state in workflow_state.sqlite3.',
    governedBy: 'is_not_ready_path_enabled gates whether pauses happen; conversation_policy sets the SLA, auto-reject, and SimHITL behavior.',
  },
  runtime: {
    summary: 'How the workflow behaves at run time: the SimHITL toggle, SLA timers, and the AI provider / model / key.',
    langgraph: 'None. These settings are read by the runner each poll cycle and applied to the LangGraph runs.',
    llm: 'Defines WHICH LLM (provider + model) and the key used. The key is per-user — entered here or via Flowbot, never baked into the deployment.',
    lgBuilder: 'Our code: the runner re-reads these each cycle and hot-reloads the LLM-backed agents; the SLA enforcement loop.',
    livesIn: 'SQLite full_config (runtime_json: conversation_policy + ai_runtime) in the admin DB. The key is stored obfuscated (RAW_KEY:…).',
    governedBy: 'You, here (or Flowbot). The console is the source of truth — the runner follows it, including the integration mode.',
  },
  observability: {
    summary: 'HITL review metrics and the LLM trace connection (Langfuse / App Insights / LangSmith).',
    langgraph: 'None. Trace spans are emitted as the LangGraph runs execute.',
    llm: "Each LLM call emits a generation span linked to the run's trace id.",
    lgBuilder: 'Our code: the trace sinks emit to the configured provider; the execution log feeds the on-page metrics.',
    livesIn: 'Traces live in the EXTERNAL provider (Langfuse / App Insights) — not our DB. The metrics derive from SQLite workflow_execution_log.',
    governedBy: 'WORKFLOW_OBSERVABILITY_PROVIDER plus the provider keys.',
  },
  agents: {
    summary: 'The single-purpose agents (workers + watchers) the Supervisor routes work to.',
    langgraph: 'None directly — agents are the units the Supervisor invokes inside the LangGraph run.',
    llm: 'Some are LLM-backed (Validator, Gap questioner, Discord intent); others are deterministic (Intake, Jira author, the pollers).',
    lgBuilder: 'Our code: the agent registry (metadata) + the actual implementations (agent_services + the watcher loops) + this builder UI.',
    livesIn: 'SQLite agent_records (record_json) in the admin DB; the built-ins are re-seeded from code on every cold start.',
    governedBy: 'The registry and the is_builtin flag. The Supervisor routes by each agent’s description.',
  },
  playbooks: {
    summary: 'Registered, gated flows the Supervisor runs (today: Playbook #1, the SDLC flow).',
    langgraph: 'LangGraph provides the StateGraph that the Supervisor compiles a flow into.',
    llm: 'None — the Supervisor routes deterministically along the rails, not via an LLM.',
    lgBuilder: 'Our code: the Playbook data model, the Supervisor + SDLC rails, and the graph rendering. Flowbot can author new ones.',
    livesIn: "SQLite playbooks table (record_json) in the admin DB. Playbook #1's executable form is supervisor:SDLC_RAILS (code).",
    governedBy: 'The SupervisorRails constants; source = built-in vs generated.',
  },
  guide: {
    summary: 'The in-app user manual.',
    langgraph: 'None.',
    llm: 'None — but this is the same manual Flowbot reads as its source of truth.',
    lgBuilder: 'Our code: a Markdown document rendered in-app, bundled into the backend image so Flowbot shares one source.',
    livesIn: 'A Markdown file in the repo/image (admin-console-guide.md). No database.',
    governedBy: 'Edited in the repository.',
  },
};

const ROWS: { key: keyof ArchitectureFacts; label: string; icon: string }[] = [
  { key: 'langgraph', label: 'LangGraph framework', icon: '🧩' },
  { key: 'llm', label: 'LLM responsibility', icon: '🤖' },
  { key: 'lgBuilder', label: 'LG-Builder (our code)', icon: '🏗️' },
  { key: 'livesIn', label: 'Where it lives', icon: '🗄️' },
  { key: 'governedBy', label: 'Governed by', icon: '⚖️' },
];

/**
 * Architect-facing indicator placed beside a page title. Click to reveal a structured
 * breakdown of LangGraph vs. LLM vs. LG-Builder responsibility, where the data lives, and
 * who governs it. Rendered with phrasing-content (<span>/<button>) only, so it is valid to
 * drop directly inside an <h1>.
 */
export function ArchitectureInfo({ page }: { page: ArchitecturePageKey }) {
  const [open, setOpen] = useState(false);
  const facts = ARCHITECTURE_FACTS[page];
  if (!facts) return null;

  return (
    <span className="relative inline-flex align-middle">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-label="Architecture details"
        title="Architecture: what drives this page (LangGraph / LLM / LG-Builder), where the data lives, and who governs it"
        className="ml-2 inline-flex items-center gap-1 rounded-md border border-violet-500/40 px-2 py-0.5 text-[11px] font-medium text-violet-300 hover:border-violet-400 hover:text-violet-200 select-none"
      >
        <span aria-hidden>⌗</span> Architecture
      </button>
      {open && (
        <>
          {/* Click-away backdrop. */}
          <span className="fixed inset-0 z-40 cursor-default" onClick={() => setOpen(false)} />
          <span
            role="dialog"
            aria-label="Architecture details"
            className="absolute left-0 top-full z-50 mt-2 block w-[22rem] max-w-[90vw] rounded-xl border border-violet-500/30 bg-gray-900 p-4 text-left shadow-2xl shadow-black/50"
          >
            <span className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-violet-300/80">
              Architecture
            </span>
            <span className="mb-3 block text-sm text-gray-200">{facts.summary}</span>
            <span className="block space-y-2">
              {ROWS.map((row) => (
                <span key={row.key} className="block">
                  <span className="block text-[11px] font-semibold text-gray-400">
                    <span aria-hidden>{row.icon}</span> {row.label}
                  </span>
                  <span className="block text-xs leading-relaxed text-gray-300">{facts[row.key]}</span>
                </span>
              ))}
            </span>
          </span>
        </>
      )}
    </span>
  );
}
