// AgentBuilder page — the dual-audience view of the agent registry.
//
// One screen serves both audiences: a business **card** view (name, kind, what it does, connectors,
// inputs/outputs) and a **raw** developer toggle (the exact persisted record). Operators can list,
// create, edit, delete (custom agents only), and **test** an agent on a sample input. Agents are the
// single-purpose units the Supervisor routes work to. Generated agent *code* (the eventual "raw
// Python") arrives with the playbook builder; today an agent is a structured record.

import { useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { getAgents, createAgent, updateAgent, deleteAgent, testAgent } from '../api/client';
import type { AgentRecord, AgentRecordInput, AgentTestResult } from '../types';
import { ArchitectureInfo } from '../components/ArchitectureInfo';

const EMPTY_DRAFT: AgentRecordInput = {
  name: '',
  kind: 'worker',
  description: '',
  systemPrompt: '',
  model: '',
  connectors: [],
  ioContract: { inputs: [], outputs: [] },
  rails: {},
};

/** Split a comma/space separated free-text field into a clean string list. */
function parseList(text: string): string[] {
  return text
    .split(',')
    .map((item) => item.trim())
    .filter((item) => item.length > 0);
}

function KindBadge({ kind }: { kind: AgentRecord['kind'] }) {
  const isWatcher = kind === 'watcher';
  return (
    <span
      className={[
        'text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded',
        isWatcher ? 'bg-indigo-500/15 text-indigo-300' : 'bg-cyan-500/15 text-cyan-300',
      ].join(' ')}
    >
      {kind}
    </span>
  );
}

// ── Card (business) view ────────────────────────────────────────────────────

function AgentCardView({ agent }: { agent: AgentRecord }) {
  return (
    <div className="space-y-4 text-sm">
      <p className="text-gray-300">{agent.description}</p>
      <dl className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div>
          <dt className="text-[11px] uppercase tracking-wider text-gray-500">Connectors</dt>
          <dd className="text-gray-300">{agent.connectors.length ? agent.connectors.join(', ') : '—'}</dd>
        </div>
        <div>
          <dt className="text-[11px] uppercase tracking-wider text-gray-500">Model</dt>
          <dd className="text-gray-300">{agent.model || 'inherits runtime model'}</dd>
        </div>
        <div>
          <dt className="text-[11px] uppercase tracking-wider text-gray-500">Inputs</dt>
          <dd className="text-gray-300">{agent.ioContract.inputs.join(', ') || '—'}</dd>
        </div>
        <div>
          <dt className="text-[11px] uppercase tracking-wider text-gray-500">Outputs</dt>
          <dd className="text-gray-300">{agent.ioContract.outputs.join(', ') || '—'}</dd>
        </div>
      </dl>
      {agent.systemPrompt && (
        <div>
          <dt className="text-[11px] uppercase tracking-wider text-gray-500 mb-1">System prompt</dt>
          <p className="text-gray-400 text-xs whitespace-pre-wrap line-clamp-6">{agent.systemPrompt}</p>
        </div>
      )}
    </div>
  );
}

// ── Edit / create form ──────────────────────────────────────────────────────

function AgentForm({
  initial,
  isBusy,
  onSave,
  onCancel,
}: {
  initial: AgentRecordInput;
  isBusy: boolean;
  onSave: (draft: AgentRecordInput) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(initial.name);
  const [kind, setKind] = useState<AgentRecord['kind']>(initial.kind);
  const [description, setDescription] = useState(initial.description);
  const [systemPrompt, setSystemPrompt] = useState(initial.systemPrompt);
  const [model, setModel] = useState(initial.model);
  const [connectors, setConnectors] = useState(initial.connectors.join(', '));
  const [inputs, setInputs] = useState(initial.ioContract.inputs.join(', '));
  const [outputs, setOutputs] = useState(initial.ioContract.outputs.join(', '));

  const inputClass =
    'w-full px-3 py-2 rounded-lg text-sm bg-gray-800 border border-gray-700 text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500';

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    onSave({
      ...initial,
      name: name.trim(),
      kind,
      description: description.trim(),
      systemPrompt,
      model: model.trim(),
      connectors: parseList(connectors),
      ioContract: { inputs: parseList(inputs), outputs: parseList(outputs) },
    });
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-3 text-sm">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <label className="block">
          <span className="text-[11px] uppercase tracking-wider text-gray-500">Name</span>
          <input className={inputClass} value={name} onChange={(e) => setName(e.target.value)} required />
        </label>
        <label className="block">
          <span className="text-[11px] uppercase tracking-wider text-gray-500">Kind</span>
          <select className={inputClass} value={kind} onChange={(e) => setKind(e.target.value as AgentRecord['kind'])}>
            <option value="worker">worker (summoned on demand)</option>
            <option value="watcher">watcher (always-on)</option>
          </select>
        </label>
      </div>
      <label className="block">
        <span className="text-[11px] uppercase tracking-wider text-gray-500">Description (the "use me when…" routing text)</span>
        <textarea className={inputClass} rows={2} value={description} onChange={(e) => setDescription(e.target.value)} required />
      </label>
      <label className="block">
        <span className="text-[11px] uppercase tracking-wider text-gray-500">System prompt (optional)</span>
        <textarea className={inputClass} rows={3} value={systemPrompt} onChange={(e) => setSystemPrompt(e.target.value)} />
      </label>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <label className="block">
          <span className="text-[11px] uppercase tracking-wider text-gray-500">Model</span>
          <input className={inputClass} value={model} onChange={(e) => setModel(e.target.value)} placeholder="inherit runtime" />
        </label>
        <label className="block">
          <span className="text-[11px] uppercase tracking-wider text-gray-500">Connectors (comma-sep)</span>
          <input className={inputClass} value={connectors} onChange={(e) => setConnectors(e.target.value)} placeholder="jira, github" />
        </label>
        <label className="block">
          <span className="text-[11px] uppercase tracking-wider text-gray-500">Inputs (comma-sep)</span>
          <input className={inputClass} value={inputs} onChange={(e) => setInputs(e.target.value)} />
        </label>
      </div>
      <label className="block">
        <span className="text-[11px] uppercase tracking-wider text-gray-500">Outputs (comma-sep)</span>
        <input className={inputClass} value={outputs} onChange={(e) => setOutputs(e.target.value)} />
      </label>
      <div className="flex gap-2 pt-1">
        <button
          type="submit"
          disabled={isBusy}
          className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm disabled:opacity-50"
        >
          {isBusy ? 'Saving…' : 'Save agent'}
        </button>
        <button type="button" onClick={onCancel} className="px-4 py-2 rounded-lg text-sm text-gray-400 hover:text-gray-200">
          Cancel
        </button>
      </div>
    </form>
  );
}

// ── Test panel ──────────────────────────────────────────────────────────────

function AgentTestPanel({ agent }: { agent: AgentRecord }) {
  const [title, setTitle] = useState('Add CSV export to the reports page');
  const [description, setDescription] = useState('As an analyst I want to export reports to CSV so I can share them. Acceptance criteria: a download button returns a valid CSV.');
  const [result, setResult] = useState<AgentTestResult | null>(null);
  const [isRunning, setIsRunning] = useState(false);

  const inputClass =
    'w-full px-3 py-2 rounded-lg text-sm bg-gray-800 border border-gray-700 text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500';

  async function runTest() {
    setIsRunning(true);
    setResult(null);
    try {
      setResult(await testAgent(agent.agentId, { title, description }));
    } catch {
      setResult({ ran: false, summary: '', output: null, reason: 'Test request failed — check server logs.' });
    } finally {
      setIsRunning(false);
    }
  }

  return (
    <div className="space-y-3 text-sm">
      <p className="text-xs text-gray-500">Run this agent on a sample ticket (offline, no credentials needed).</p>
      <input className={inputClass} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Sample title" />
      <textarea className={inputClass} rows={3} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Sample description" />
      <button
        onClick={runTest}
        disabled={isRunning}
        className="bg-emerald-500 hover:bg-emerald-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm disabled:opacity-50"
      >
        {isRunning ? 'Running…' : 'Run test'}
      </button>
      {result && (
        <div
          className={[
            'rounded-lg border px-4 py-3',
            result.ran ? 'border-emerald-400/30 bg-emerald-400/10' : 'border-amber-400/30 bg-amber-400/10',
          ].join(' ')}
        >
          {result.ran ? (
            <>
              <p className="text-emerald-300 font-medium">{result.summary}</p>
              <pre className="mt-2 text-xs text-gray-300 overflow-x-auto">{JSON.stringify(result.output, null, 2)}</pre>
            </>
          ) : (
            <p className="text-amber-300">{result.reason}</p>
          )}
        </div>
      )}
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

type Mode = 'view' | 'edit' | 'create' | 'test';

export default function AgentBuilder() {
  const [agents, setAgents] = useState<AgentRecord[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>('view');
  const [showRaw, setShowRaw] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [isBusy, setIsBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function refresh(selectAgentId?: string) {
    const loaded = await getAgents();
    setAgents(loaded);
    setSelectedId((current) => selectAgentId ?? current ?? loaded[0]?.agentId ?? null);
  }

  useEffect(() => {
    (async () => {
      try {
        await refresh();
      } catch {
        setError('Could not load agents — check the server logs.');
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  const selected = agents.find((agent) => agent.agentId === selectedId) ?? null;

  async function handleSave(draft: AgentRecordInput) {
    setIsBusy(true);
    setError(null);
    try {
      const saved = mode === 'create' ? await createAgent(draft) : await updateAgent(selectedId as string, draft);
      await refresh(saved.agentId);
      setMode('view');
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : 'Save failed.');
    } finally {
      setIsBusy(false);
    }
  }

  async function handleDelete(agent: AgentRecord) {
    if (!window.confirm(`Delete agent "${agent.name}"?`)) return;
    setError(null);
    try {
      await deleteAgent(agent.agentId);
      const remaining = agents.filter((a) => a.agentId !== agent.agentId);
      setAgents(remaining);
      setSelectedId(remaining[0]?.agentId ?? null);
      setMode('view');
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : 'Delete failed.');
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-gray-50">Agent Builder<ArchitectureInfo page="agents" /></h1>
          <p className="text-sm text-gray-400 mt-1">
            The single-purpose agents the Supervisor routes work to. View them as business cards or raw
            records, create and edit your own, and test one on a sample input.
          </p>
        </div>
        <button
          onClick={() => { setMode('create'); }}
          className="shrink-0 bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-4 py-2 rounded-lg text-sm"
        >
          + New agent
        </button>
      </div>

      {error && (
        <div className="bg-rose-400/10 border border-rose-400/30 text-rose-400 px-4 py-3 rounded-xl text-sm">{error}</div>
      )}
      {isLoading && <div className="text-sm text-gray-400">Loading agents…</div>}

      {!isLoading && (
        <div className="flex flex-col lg:flex-row gap-6">
          {/* Library list */}
          <aside className="lg:w-72 shrink-0 space-y-2">
            {agents.map((agent) => {
              const isActive = agent.agentId === selectedId && mode !== 'create';
              return (
                <button
                  key={agent.agentId}
                  onClick={() => { setSelectedId(agent.agentId); setMode('view'); }}
                  className={[
                    'w-full text-left px-4 py-3 rounded-lg border transition-colors',
                    isActive ? 'border-cyan-500/50 bg-cyan-500/10' : 'border-gray-700 bg-gray-800/30 hover:border-gray-600',
                  ].join(' ')}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-gray-200 truncate">{agent.name}</span>
                    <KindBadge kind={agent.kind} />
                  </div>
                  <p className="mt-1 text-xs text-gray-500 line-clamp-2">{agent.description}</p>
                  {agent.isBuiltin && (
                    <span className="mt-1.5 inline-block text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded bg-gray-700 text-gray-400">
                      Built-in
                    </span>
                  )}
                </button>
              );
            })}
          </aside>

          {/* Detail / form / test */}
          <section className="flex-1 min-w-0">
            {mode === 'create' ? (
              <div className="bg-gray-900/40 border border-gray-800 rounded-xl p-5">
                <h2 className="text-sm font-semibold text-gray-200 mb-4">New agent</h2>
                <AgentForm initial={EMPTY_DRAFT} isBusy={isBusy} onSave={handleSave} onCancel={() => setMode('view')} />
              </div>
            ) : selected ? (
              <div className="bg-gray-900/40 border border-gray-800 rounded-xl p-5 space-y-4">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <h2 className="text-lg font-semibold text-gray-100">{selected.name}</h2>
                      <KindBadge kind={selected.kind} />
                    </div>
                    <p className="text-[11px] font-mono text-gray-500 mt-0.5">{selected.agentId}</p>
                  </div>
                  {/* Card / Raw toggle */}
                  <div className="flex items-center rounded-lg border border-gray-700 overflow-hidden text-xs">
                    <button
                      onClick={() => setShowRaw(false)}
                      className={`px-3 py-1.5 ${!showRaw ? 'bg-gray-700 text-gray-100' : 'text-gray-400'}`}
                    >
                      Card
                    </button>
                    <button
                      onClick={() => setShowRaw(true)}
                      className={`px-3 py-1.5 ${showRaw ? 'bg-gray-700 text-gray-100' : 'text-gray-400'}`}
                    >
                      Raw
                    </button>
                  </div>
                </div>

                {mode === 'edit' ? (
                  <AgentForm
                    initial={{ ...selected }}
                    isBusy={isBusy}
                    onSave={handleSave}
                    onCancel={() => setMode('view')}
                  />
                ) : mode === 'test' ? (
                  <AgentTestPanel agent={selected} />
                ) : showRaw ? (
                  <pre className="text-xs text-gray-300 overflow-x-auto bg-gray-950/50 rounded-lg p-4">
                    {JSON.stringify(selected, null, 2)}
                  </pre>
                ) : (
                  <AgentCardView agent={selected} />
                )}

                {mode === 'view' && (
                  <div className="flex flex-wrap gap-2 pt-2 border-t border-gray-800">
                    <button onClick={() => setMode('edit')} className="text-sm px-3 py-1.5 rounded-lg border border-gray-700 text-gray-300 hover:border-gray-600">
                      Edit
                    </button>
                    <button onClick={() => setMode('test')} className="text-sm px-3 py-1.5 rounded-lg border border-emerald-500/40 text-emerald-300 hover:border-emerald-400">
                      Test
                    </button>
                    {!selected.isBuiltin && (
                      <button onClick={() => handleDelete(selected)} className="text-sm px-3 py-1.5 rounded-lg border border-rose-500/40 text-rose-300 hover:border-rose-400">
                        Delete
                      </button>
                    )}
                  </div>
                )}
              </div>
            ) : (
              <div className="text-sm text-gray-400">No agents registered yet.</div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
