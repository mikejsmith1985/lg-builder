// PlaybookViewer page — a read-only view of the registered playbooks.
//
// A playbook is a registered, gated flow the Supervisor routes work to. This page renders each
// playbook's trigger ("run me when…"), description, and its graph (the fixed spine plus the
// post-validation branches) so an operator can *see* and validate a flow without editing it. Today
// the library holds Playbook #1 — the live SDLC flow. Authoring playbooks arrives in a later phase.

import { useEffect, useState } from 'react';
import { getPlaybooks } from '../api/client';
import type { Playbook, PlaybookNode } from '../types';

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

// ── Page ──────────────────────────────────────────────────────────────────────

export default function PlaybookViewer() {
  const [playbooks, setPlaybooks] = useState<Playbook[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const loaded = await getPlaybooks();
        setPlaybooks(loaded);
        setSelectedId(loaded[0]?.playbookId ?? null);
      } catch {
        setLoadError('Could not load playbooks — check the server logs.');
      } finally {
        setIsLoading(false);
      }
    })();
  }, []);

  const selected = playbooks.find((playbook) => playbook.playbookId === selectedId) ?? null;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-gray-50">Playbooks</h1>
        <p className="text-sm text-gray-400 mt-1">
          The registered, gated flows the Supervisor routes work to — view-only. Authoring arrives with
          the agent &amp; playbook builders.
        </p>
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
                  onClick={() => setSelectedId(playbook.playbookId)}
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

          {/* Selected playbook detail + graph. */}
          <section className="flex-1 min-w-0">
            {selected ? (
              <div className="space-y-5">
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
              </div>
            ) : (
              <div className="text-sm text-gray-400">No playbooks are registered yet.</div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
