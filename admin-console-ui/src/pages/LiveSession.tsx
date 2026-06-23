// LiveSession — a shared, auto-refreshing feed of everything happening across the app, so two
// people in a paired testing session can watch the same automation in real time: every repo-test
// run (any user), workflow execution-log events, and HITL checkpoints, merged into one timestamped
// stream. Read-only; built entirely on existing endpoints, polled every few seconds. The process is
// mostly automation being watched for correctness — the only human action is a HITL approval, which
// is attributed to the operator who took it (the stop event's responder), so a teammate can see who
// acted. There are deliberately no presence indicators or shared controls (observation, not
// user-to-user collaboration).

import { useCallback, useEffect, useMemo, useState } from 'react';
import { listAllRepoTestRuns, getExecutionLog, getStopEvents } from '../api/client';

type FeedKind = 'repo-test' | 'workflow' | 'hitl';

interface FeedItem {
  id: string;
  at: string; // ISO timestamp
  kind: FeedKind;
  primary: string;
  detail: string;
  status?: string;
  /** The operator who took a human action (HITL approval). Absent for automated events. */
  actor?: string;
}

const KIND_STYLE: Record<FeedKind, string> = {
  'repo-test': 'bg-cyan-500/15 text-cyan-300',
  workflow: 'bg-indigo-500/15 text-indigo-300',
  hitl: 'bg-amber-500/15 text-amber-300',
};

const KIND_LABEL: Record<FeedKind, string> = {
  'repo-test': 'repo-test',
  workflow: 'workflow',
  hitl: 'HITL',
};

function timeOnly(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleTimeString();
}

export default function LiveSession() {
  const [items, setItems] = useState<FeedItem[]>([]);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [runs, logs, stops] = await Promise.all([
        listAllRepoTestRuns().catch(() => []),
        getExecutionLog(60).catch(() => []),
        getStopEvents().catch(() => []),
      ]);
      const merged: FeedItem[] = [
        ...runs.map((r) => ({
          id: `run-${r.buildRunId}`,
          at: r.createdTimestamp,
          kind: 'repo-test' as const,
          primary: r.repoRef ?? '—',
          detail: r.testSummary ?? '',
          status: r.testStatus ?? undefined,
        })),
        ...logs.map((l) => ({
          id: `log-${l.logId}`,
          at: l.createdAt,
          kind: 'workflow' as const,
          primary: l.ticketId || l.eventType,
          detail: l.message,
          status: l.level,
        })),
        ...stops.map((s) => ({
          id: `hitl-${s.id}`,
          at: s.createdAt,
          kind: 'hitl' as const,
          primary: s.workflowName,
          detail: s.summary || s.reason,
          status: s.status,
          // The only human action in the flow: surface who responded so a paired teammate can see
          // who approved/rejected. Automated events leave this undefined.
          actor: s.responderEmail ?? undefined,
        })),
      ]
        .filter((item) => item.at)
        .sort((a, b) => b.at.localeCompare(a.at))
        .slice(0, 100);
      setItems(merged);
      setLastUpdated(new Date().toLocaleTimeString());
      setError(null);
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : 'Failed to load activity.');
    }
  }, []);

  useEffect(() => {
    void refresh();
    const handle = setInterval(() => void refresh(), 3000);
    return () => clearInterval(handle);
  }, [refresh]);

  const counts = useMemo(() => {
    const byKind: Record<FeedKind, number> = { 'repo-test': 0, workflow: 0, hitl: 0 };
    for (const item of items) byKind[item.kind] += 1;
    return byKind;
  }, [items]);

  return (
    <div className="max-w-4xl mx-auto p-6 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-gray-100 flex items-center gap-2">
            <span className="inline-block w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            Live Session
          </h1>
          <p className="text-sm text-gray-400 mt-1">
            Everything happening across the app, in real time — share this page during a paired
            testing session.
          </p>
        </div>
        <div className="text-right text-[11px] text-gray-500">
          {lastUpdated && <div>updated {lastUpdated}</div>}
          <div>
            {counts['repo-test']} runs · {counts.workflow} workflow · {counts.hitl} HITL
          </div>
        </div>
      </div>

      {error && (
        <p className="text-sm text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-lg px-3 py-2">{error}</p>
      )}

      <div className="bg-gray-900/40 border border-gray-800 rounded-xl divide-y divide-gray-800/60">
        {items.length === 0 ? (
          <p className="text-sm text-gray-500 p-5">No activity yet — trigger a run or start a workflow and it'll appear here.</p>
        ) : (
          items.map((item) => (
            <div key={item.id} className="flex items-start gap-3 px-4 py-2.5">
              <span className="text-[11px] font-mono text-gray-500 w-20 shrink-0 pt-0.5">{timeOnly(item.at)}</span>
              <span
                className={`text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded shrink-0 ${KIND_STYLE[item.kind]}`}
              >
                {KIND_LABEL[item.kind]}
              </span>
              <div className="min-w-0 flex-1">
                <span className="text-gray-200 text-sm font-mono">{item.primary}</span>
                {item.detail && <span className="text-gray-400 text-xs"> — {item.detail}</span>}
                {item.actor && (
                  <span className="text-amber-300/80 text-xs"> · by {item.actor}</span>
                )}
              </div>
              {item.status && (
                <span className="text-[11px] uppercase tracking-wider text-gray-400 shrink-0">{item.status.replace('_', ' ')}</span>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
