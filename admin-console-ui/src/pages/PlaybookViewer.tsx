// PlaybookViewer page — a read-only view of the registered playbooks.
//
// A playbook is a registered, gated flow the Supervisor routes work to. This page renders each
// playbook's trigger ("run me when…"), description, and its graph (the fixed spine plus the
// post-validation branches) so an operator can *see* and validate a flow without editing it. Today
// the library holds Playbook #1 — the live SDLC flow. Authoring playbooks arrives in a later phase.

import { useEffect, useState } from 'react';
import { getPlaybooks, getAgents, draftPlaybook, createPlaybook, deletePlaybook, runPlaybook, runPlaybookLive } from '../api/client';
import type { Playbook, PlaybookNode, AgentRecord, PlaybookDraftInput, PlaybookRun } from '../types';
import { useOptionalChat, type DraftSignal } from '../contexts/ChatContext';
import ChatPanel from '../components/chat/ChatPanel';
import { ArchitectureInfo } from '../components/ArchitectureInfo';

// ── Run trace (monitoring view) ─────────────────────────────────────────────

const STEP_STATUS_STYLES: Record<string, string> = {
  ran: 'border-emerald-400/30 bg-emerald-400/10 text-emerald-300',
  skipped: 'border-amber-400/30 bg-amber-400/10 text-amber-300',
  error: 'border-rose-400/30 bg-rose-400/10 text-rose-300',
};

/** Renders a playbook run as an ordered, per-step trace — the console's monitoring view of a run. */
function RunTrace({ run }: { run: PlaybookRun }) {
  return (
    <div className="space-y-2">
      <div className="text-xs font-semibold uppercase tracking-wider text-gray-500">
        Run trace {run.completed ? '— all steps ran' : '— some steps need a live connector'}
      </div>
      {run.steps.map((step, index) => (
        <div key={`${step.agentId}-${index}`} className={`rounded-lg border px-3 py-2 text-sm ${STEP_STATUS_STYLES[step.status] ?? ''}`}>
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium">{index + 1}. {step.name}</span>
            <span className="text-[10px] uppercase tracking-wider">{step.status}</span>
          </div>
          {step.summary && <p className="mt-0.5 text-xs opacity-90">{step.summary}</p>}
          {step.output && (
            <pre className="mt-1 text-[11px] text-gray-300 overflow-x-auto">{JSON.stringify(step.output, null, 2)}</pre>
          )}
        </div>
      ))}
    </div>
  );
}

// ── Node rendering ────────────────────────────────────────────────────────────

const LANE_LABELS: Record<PlaybookNode['lane'], string> = {
  spine: 'Spine',
  ready: 'Ready ✓',
  not_ready: 'Not ready — clarify',
};

/** A single playbook node, styled by kind (agent step / decision gate / terminal). */
function PlaybookNodeCard({ node }: { node: PlaybookNode }) {
  if (node.kind === 'gate') {
    return (
      <div className="inline-flex items-center gap-2 px-4 py-2 rounded-full border border-amber-400/40 bg-amber-400/10 text-amber-300 text-sm font-medium">
        <span aria-hidden>◆</span>
        {node.label}
      </div>
    );
  }
  if (node.kind === 'terminal') {
    return (
      <div className="inline-flex items-center gap-2 px-4 py-2 rounded-lg border border-gray-600 bg-gray-700/40 text-gray-300 text-sm">
        <span aria-hidden>■</span>
        {node.label}
      </div>
    );
  }
  // agent
  return (
    <div className="inline-flex flex-col px-4 py-2.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 text-cyan-200 min-w-[12rem]">
      <span className="text-sm font-semibold">{node.label}</span>
      {node.agentId && <span className="mt-0.5 text-[11px] text-cyan-400/70 font-mono">{node.agentId}</span>}
    </div>
  );
}

/** A vertical connector arrow with an optional edge label. */
function Connector({ label }: { label?: string }) {
  return (
    <div className="flex flex-col items-center text-gray-500 my-1">
      {label && <span className="text-[11px] uppercase tracking-wider text-gray-400 mb-0.5">{label}</span>}
      <span aria-hidden className="leading-none">↓</span>
    </div>
  );
}

// ── Graph layout ──────────────────────────────────────────────────────────────

/** Render a playbook's graph: the spine in order, then the post-validation branches side by side. */
function PlaybookGraph({ playbook }: { playbook: Playbook }) {
  const { nodes, edges } = playbook.graphSpec;
  const labelForEdge = (sourceId: string, targetId: string): string =>
    edges.find((edge) => edge.source === sourceId && edge.target === targetId)?.label ?? '';

  const spine = nodes.filter((node) => node.lane === 'spine');
  const readyLane = nodes.filter((node) => node.lane === 'ready');
  const notReadyLane = nodes.filter((node) => node.lane === 'not_ready');
  // The gate is the last spine node — the two branches fan out from it.
  const gate = [...spine].reverse().find((node) => node.kind === 'gate') ?? spine[spine.length - 1];

  function Lane({ title, laneNodes, accent }: { title: string; laneNodes: PlaybookNode[]; accent: string }) {
    if (laneNodes.length === 0) return null;
    return (
      <div className="flex-1 min-w-[14rem]">
        <div className={`text-xs font-semibold uppercase tracking-wider mb-3 ${accent}`}>{title}</div>
        <div className="flex flex-col items-center">
          {/* Labeled edge from the gate into the first node of this branch. */}
          {gate && <Connector label={labelForEdge(gate.nodeId, laneNodes[0].nodeId)} />}
          {laneNodes.map((node, index) => (
            <div key={node.nodeId} className="flex flex-col items-center">
              <PlaybookNodeCard node={node} />
              {index < laneNodes.length - 1 && (
                <Connector label={labelForEdge(node.nodeId, laneNodes[index + 1].nodeId)} />
              )}
            </div>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col items-center">
      {/* Spine — intake → validation → gate, in order. */}
      <div className="flex flex-col items-center">
        {spine.map((node, index) => (
          <div key={node.nodeId} className="flex flex-col items-center">
            <PlaybookNodeCard node={node} />
            {index < spine.length - 1 && (
              <Connector label={labelForEdge(node.nodeId, spine[index + 1].nodeId)} />
            )}
          </div>
        ))}
      </div>

      {/* Branches — ready and not-ready fan out from the gate. */}
      {(readyLane.length > 0 || notReadyLane.length > 0) && (
        <div className="mt-2 w-full flex flex-col sm:flex-row gap-8 justify-center">
          <Lane title={LANE_LABELS.ready} laneNodes={readyLane} accent="text-emerald-400" />
          <Lane title={LANE_LABELS.not_ready} laneNodes={notReadyLane} accent="text-amber-400" />
        </div>
      )}
    </div>
  );
}

// ── Composer (generate → preview → approve) ─────────────────────────────────

/** Compose a new playbook from ordered worker agents, preview the generated graph, then save it. */
function PlaybookComposer({
  initial,
  draftSignal,
  onSaved,
  onCancel,
}: {
  initial?: PlaybookDraftInput;
  /** A draft Flowbot produced in the side chat — applied to the form so the operator sees it live. */
  draftSignal?: DraftSignal | null;
  onSaved: (saved: Playbook) => void;
  onCancel: () => void;
}) {
  const [workers, setWorkers] = useState<AgentRecord[]>([]);
  const [name, setName] = useState(initial?.name ?? '');
  const [trigger, setTrigger] = useState(initial?.trigger ?? '');
  const [description, setDescription] = useState(initial?.description ?? '');
  const [steps, setSteps] = useState<string[]>(initial?.workerAgentIds ?? []);
  const [draft, setDraft] = useState<Playbook | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isBusy, setIsBusy] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        const agents = await getAgents();
        setWorkers(agents.filter((agent) => agent.kind === 'worker'));
      } catch {
        setError('Could not load worker agents.');
      }
    })();
  }, []);

  // When Flowbot drafts a playbook in the side chat, pull it into the form (the "describe →
  // see it → approve" loop). Keyed on the signal nonce so each draft is applied exactly once.
  useEffect(() => {
    if (!draftSignal || draftSignal.kind !== 'playbook') return;
    const data = draftSignal.data;
    if (typeof data.name === 'string') setName(data.name);
    if (typeof data.trigger === 'string') setTrigger(data.trigger);
    if (typeof data.description === 'string') setDescription(data.description);
    if (Array.isArray(data.steps)) setSteps(data.steps.filter((step): step is string => typeof step === 'string'));
    // A fresh draft invalidates any previously generated preview below.
    setDraft(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draftSignal?.nonce]);

  const inputClass =
    'w-full px-3 py-2 rounded-lg text-sm bg-gray-800 border border-gray-700 text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500';
  const draftInput = (): PlaybookDraftInput => ({ name: name.trim(), trigger: trigger.trim(), description, workerAgentIds: steps });
  const workerName = (agentId: string) => workers.find((w) => w.agentId === agentId)?.name ?? agentId;

  async function handlePreview() {
    setIsBusy(true);
    setError(null);
    setDraft(null);
    try {
      setDraft(await draftPlaybook(draftInput()));
    } catch (previewError) {
      setError(previewError instanceof Error ? previewError.message : 'Preview failed.');
    } finally {
      setIsBusy(false);
    }
  }

  async function handleApprove() {
    setIsBusy(true);
    setError(null);
    try {
      onSaved(await createPlaybook(draftInput()));
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : 'Save failed.');
    } finally {
      setIsBusy(false);
    }
  }

  // Editing the spec invalidates a stale preview so an operator never approves something they didn't see.
  function changeSpec(apply: () => void) {
    apply();
    setDraft(null);
  }

  return (
    <div className="bg-gray-900/40 border border-gray-800 rounded-xl p-5 space-y-4">
      <h2 className="text-sm font-semibold text-gray-200">New playbook</h2>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <label className="block">
          <span className="text-[11px] uppercase tracking-wider text-gray-500">Name</span>
          <input className={inputClass} value={name} onChange={(e) => changeSpec(() => setName(e.target.value))} />
        </label>
        <label className="block">
          <span className="text-[11px] uppercase tracking-wider text-gray-500">Trigger (run me when…)</span>
          <input className={inputClass} value={trigger} onChange={(e) => changeSpec(() => setTrigger(e.target.value))} />
        </label>
      </div>
      <label className="block">
        <span className="text-[11px] uppercase tracking-wider text-gray-500">Description</span>
        <textarea className={inputClass} rows={2} value={description} onChange={(e) => changeSpec(() => setDescription(e.target.value))} />
      </label>

      {/* Ordered worker steps */}
      <div>
        <span className="text-[11px] uppercase tracking-wider text-gray-500">Steps (worker agents, in order)</span>
        <div className="mt-1 space-y-1.5">
          {steps.map((agentId, index) => (
            <div key={`${agentId}-${index}`} className="flex items-center gap-2 text-sm">
              <span className="text-gray-500 w-5">{index + 1}.</span>
              <span className="flex-1 text-gray-200">{workerName(agentId)}</span>
              <button
                onClick={() => changeSpec(() => setSteps((prev) => prev.filter((_, i) => i !== index)))}
                className="text-xs text-rose-300 hover:text-rose-200"
              >
                remove
              </button>
            </div>
          ))}
          {steps.length === 0 && <p className="text-xs text-gray-500">No steps yet — add a worker below.</p>}
        </div>
        <select
          className={`${inputClass} mt-2`}
          value=""
          onChange={(e) => {
            const agentId = e.target.value;
            if (agentId) changeSpec(() => setSteps((prev) => [...prev, agentId]));
          }}
        >
          <option value="">+ Add a worker step…</option>
          {workers.map((worker) => (
            <option key={worker.agentId} value={worker.agentId}>{worker.name}</option>
          ))}
        </select>
      </div>

      {error && <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-3 py-2 rounded-lg text-sm">{error}</div>}

      <div className="flex gap-2">
        <button
          onClick={handlePreview}
          disabled={isBusy || !name.trim() || !trigger.trim() || steps.length === 0}
          className="bg-gray-700 hover:bg-gray-600 text-gray-100 font-medium px-4 py-2 rounded-lg text-sm disabled:opacity-50"
        >
          {isBusy && !draft ? 'Generating…' : 'Preview'}
        </button>
        <button type="button" onClick={onCancel} className="px-4 py-2 rounded-lg text-sm text-gray-400 hover:text-gray-200">
          Cancel
        </button>
      </div>

      {/* Generated draft preview + the approval gate. */}
      {draft && (
        <div className="space-y-4 border-t border-gray-800 pt-4">
          <div className="text-xs font-semibold uppercase tracking-wider text-emerald-400">Generated draft — review before saving</div>
          <div className="bg-gray-950/50 border border-gray-800 rounded-xl p-6 overflow-x-auto">
            <PlaybookGraph playbook={draft} />
          </div>
          <button
            onClick={handleApprove}
            disabled={isBusy}
            className="bg-emerald-500 hover:bg-emerald-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm disabled:opacity-50"
          >
            {isBusy ? 'Saving…' : 'Approve & save to library'}
          </button>
        </div>
      )}
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function PlaybookViewer() {
  const [playbooks, setPlaybooks] = useState<Playbook[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [isComposing, setIsComposing] = useState(false);
  // When set, the composer opens pre-filled (a blank "New playbook" leaves this undefined; a
  // "Duplicate" fills it from an existing playbook so it becomes an editable jump-off point).
  const [composerInitial, setComposerInitial] = useState<PlaybookDraftInput | undefined>(undefined);
  // Flowbot becomes a primary authoring tool here: opening the composer docks Flowbot beside it
  // (a split view) and any playbook it drafts flows into the form via draftSignal. Optional so the
  // page still renders (composer inline) when mounted without a ChatProvider, e.g. in unit tests.
  const chat = useOptionalChat();
  const draftSignal: DraftSignal | null = chat?.draftSignal ?? null;

  function openComposer(initial?: PlaybookDraftInput) {
    setComposerInitial(initial);
    setIsComposing(true);
    chat?.openAuthoring('playbook');
  }

  function closeComposer() {
    setIsComposing(false);
    chat?.closeAuthoring();
  }

  /** Pre-fill the composer from an existing playbook's steps — "use as a template" / replicate it. */
  function duplicatePlaybook(playbook: Playbook) {
    const workerSteps = playbook.graphSpec.nodes
      .filter((node) => node.kind === 'agent' && node.agentId)
      .map((node) => node.agentId as string);
    openComposer({
      name: `Copy of ${playbook.name}`,
      trigger: playbook.trigger,
      description: playbook.description,
      workerAgentIds: workerSteps,
    });
  }

  async function loadPlaybooks(selectId?: string) {
    const loaded = await getPlaybooks();
    setPlaybooks(loaded);
    setSelectedId((current) => selectId ?? current ?? loaded[0]?.playbookId ?? null);
  }

  useEffect(() => {
    (async () => {
      try {
        await loadPlaybooks();
      } catch {
        setLoadError('Could not load playbooks — check the server logs.');
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  const selected = playbooks.find((playbook) => playbook.playbookId === selectedId) ?? null;

  const [run, setRun] = useState<PlaybookRun | null>(null);
  const [isRunning, setIsRunning] = useState(false);

  async function handleRun(playbook: Playbook) {
    setIsRunning(true);
    setRun(null);
    setLoadError(null);
    try {
      setRun(await runPlaybook(playbook.playbookId, {
        title: 'Add CSV export to the reports page',
        description: 'As an analyst I want to export reports to CSV so I can share them.',
      }));
    } catch (runError) {
      setLoadError(runError instanceof Error ? runError.message : 'Run failed.');
    } finally {
      setIsRunning(false);
    }
  }

  async function handleRunLive(playbook: Playbook) {
    const ticketId = window.prompt('ServiceNow ticket id to drive LIVE (e.g. INC0010088):', '')?.trim();
    if (!ticketId) return;
    if (
      !window.confirm(
        `Run "${playbook.name}" LIVE on ${ticketId}?\n\nThis reads the real ServiceNow ticket and ` +
          `may create a real Jira issue / write back. This is not a simulation.`,
      )
    ) {
      return;
    }
    setIsRunning(true);
    setRun(null);
    setLoadError(null);
    try {
      setRun(await runPlaybookLive(playbook.playbookId, { ticket_id: ticketId }));
    } catch (runError) {
      setLoadError(runError instanceof Error ? runError.message : 'Live run failed.');
    } finally {
      setIsRunning(false);
    }
  }

  async function handleDelete(playbook: Playbook) {
    if (!window.confirm(`Delete playbook "${playbook.name}"?`)) return;
    setLoadError(null);
    try {
      await deletePlaybook(playbook.playbookId);
      const remaining = playbooks.filter((p) => p.playbookId !== playbook.playbookId);
      setPlaybooks(remaining);
      setSelectedId(remaining[0]?.playbookId ?? null);
    } catch (deleteError) {
      setLoadError(deleteError instanceof Error ? deleteError.message : 'Delete failed.');
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-gray-50">Playbooks<ArchitectureInfo page="playbooks" /></h1>
          <p className="text-sm text-gray-400 mt-1">
            The registered, gated flows the Supervisor routes work to. Compose a new one from worker
            agents, preview the generated graph, then approve it into the library.
          </p>
        </div>
        <button
          onClick={() => openComposer()}
          className="shrink-0 bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm"
        >
          + New playbook
        </button>
      </div>

      {isLoading && <div className="text-sm text-gray-400">Loading playbooks…</div>}
      {loadError && (
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-3 rounded-xl text-sm">
          {loadError}
        </div>
      )}

      {!isLoading && !loadError && (
        <div className="flex flex-col lg:flex-row gap-6">
          {/* Library list (selectable when there is more than one). */}
          <aside className="lg:w-64 shrink-0 space-y-2">
            {playbooks.map((playbook) => {
              const isActive = playbook.playbookId === selectedId;
              return (
                <button
                  key={playbook.playbookId}
                  onClick={() => { setSelectedId(playbook.playbookId); setRun(null); }}
                  className={[
                    'w-full text-left px-4 py-3 rounded-lg border transition-colors',
                    isActive
                      ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-200'
                      : 'border-gray-700 bg-gray-800/30 text-gray-300 hover:border-gray-600',
                  ].join(' ')}
                >
                  <div className="text-sm font-semibold">{playbook.name}</div>
                  <div className="mt-1 flex gap-1.5">
                    {playbook.isBuiltin && (
                      <span className="text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-gray-700 text-gray-400">
                        Built-in
                      </span>
                    )}
                    <span className="text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-gray-700 text-gray-400">
                      {playbook.source}
                    </span>
                  </div>
                </button>
              );
            })}
          </aside>

          {/* Composer, or the selected playbook detail + graph. */}
          <section className="flex-1 min-w-0">
            {isComposing && !chat ? (
              // No ChatProvider (e.g. unit tests) — render the composer inline, no split.
              <PlaybookComposer
                initial={composerInitial}
                draftSignal={draftSignal}
                onCancel={closeComposer}
                onSaved={async (saved) => {
                  closeComposer();
                  await loadPlaybooks(saved.playbookId);
                }}
              />
            ) : selected ? (
              <div className="space-y-5">
                <div className="flex items-start justify-between gap-3">
                  <h2 className="text-lg font-semibold text-gray-100">{selected.name}</h2>
                  <div className="flex gap-2 shrink-0">
                    <button
                      onClick={() => handleRun(selected)}
                      disabled={isRunning}
                      className="text-sm px-3 py-1.5 rounded-lg border border-emerald-500/40 text-emerald-300 hover:border-emerald-400 disabled:opacity-50"
                    >
                      {isRunning ? 'Running…' : 'Run (offline)'}
                    </button>
                    <button
                      onClick={() => handleRunLive(selected)}
                      disabled={isRunning}
                      title="Runs against the real connectors — reads the real ServiceNow ticket and may create a real Jira issue."
                      className="text-sm px-3 py-1.5 rounded-lg border border-amber-500/50 text-amber-300 hover:border-amber-400 disabled:opacity-50"
                    >
                      Run live ⚡
                    </button>
                    <button
                      onClick={() => duplicatePlaybook(selected)}
                      title="Open the composer pre-filled with this playbook's steps — use it as a template."
                      className="text-sm px-3 py-1.5 rounded-lg border border-gray-600 text-gray-300 hover:border-gray-500"
                    >
                      Duplicate
                    </button>
                    {!selected.isBuiltin && (
                      <button
                        onClick={() => handleDelete(selected)}
                        className="text-sm px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-300 hover:border-rose-400"
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </div>
                <div className="bg-cyan-400/5 border border-cyan-400/20 rounded-xl px-4 py-3">
                  <div className="text-xs font-semibold uppercase tracking-wider text-cyan-400 mb-1">
                    Runs when
                  </div>
                  <p className="text-sm text-gray-200">{selected.trigger}</p>
                </div>
                <p className="text-sm text-gray-400">{selected.description}</p>
                <div className="bg-gray-900/40 border border-gray-800 rounded-xl p-6 overflow-x-auto">
                  <PlaybookGraph playbook={selected} />
                </div>
                {run && run.playbookId === selected.playbookId && <RunTrace run={run} />}
              </div>
            ) : (
              <div className="text-sm text-gray-400">No playbooks are registered yet.</div>
            )}
          </section>
        </div>
      )}

      {/* Split authoring view: Flowbot on the left composes the playbook; the form/preview on the
          right fills in live as it drafts. Only when a ChatProvider is present (the real app). */}
      {isComposing && chat && (
        <div className="fixed inset-0 z-50 bg-gray-950 flex">
          <div className="hidden md:block w-[400px] shrink-0 h-full border-r border-gray-800">
            <ChatPanel />
          </div>
          <div className="flex-1 h-full overflow-y-auto">
            <div className="max-w-3xl mx-auto p-6 space-y-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h1 className="text-lg font-semibold text-gray-50">Author a playbook with Flowbot</h1>
                  <p className="text-sm text-gray-400 mt-0.5">
                    Describe the flow to Flowbot on the left — what it drafts appears here. Tweak the
                    steps, preview the graph, then approve it into the library.
                  </p>
                </div>
                <button
                  onClick={closeComposer}
                  className="shrink-0 text-sm px-3 py-1.5 rounded-lg border border-gray-700 text-gray-300 hover:border-gray-500"
                >
                  Close
                </button>
              </div>
              <PlaybookComposer
                initial={composerInitial}
                draftSignal={draftSignal}
                onCancel={closeComposer}
                onSaved={async (saved) => {
                  closeComposer();
                  await loadPlaybooks(saved.playbookId);
                }}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
