// Pipeline — unified timeline view of every SNow ticket from intake to production

import { useCallback, useEffect, useState } from 'react';
import { getPipelineWorkItems } from '../api/client';
import type { PipelineEvent, PipelineWorkItem, PipelineWorkItemStatus } from '../types';
import { TriggerHealthBar } from '../components/TriggerHealthBar';
import { CloseLoopPanel } from '../components/CloseLoopPanel';

// ── Constants ──────────────────────────────────────────────────────────────

const POLL_INTERVAL_MS = 10_000;

type FilterKey = 'all' | 'pending_hitl' | 'building' | 'in_production' | 'complete';

const FILTERS: { key: FilterKey; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'pending_hitl', label: 'Pending HITL' },
  { key: 'building', label: 'Building' },
  { key: 'in_production', label: 'In Production' },
  { key: 'complete', label: 'Complete' },
];

const OVERALL_STATUS_BADGE: Record<PipelineWorkItemStatus, string> = {
  intake: 'bg-gray-400/10 text-gray-400 border border-gray-400/30',
  pending_hitl: 'bg-amber-400/10 text-amber-400 border border-amber-400/30',
  escalated: 'bg-orange-500/10 text-orange-400 border border-orange-500/40',
  building: 'bg-blue-400/10 text-blue-400 border border-blue-400/30',
  deploying: 'bg-cyan-400/10 text-cyan-400 border border-cyan-400/30',
  in_production: 'bg-indigo-400/10 text-indigo-400 border border-indigo-400/30',
  complete: 'bg-emerald-400/10 text-emerald-400 border border-emerald-400/30',
  error: 'bg-rose-400/10 text-rose-400 border border-rose-400/30',
};

const OVERALL_STATUS_LABEL: Record<PipelineWorkItemStatus, string> = {
  intake: 'Intake',
  pending_hitl: 'Pending HITL',
  escalated: 'Escalated — senior review',
  building: 'Building',
  deploying: 'Deploying',
  in_production: 'In Production',
  complete: 'Complete',
  error: 'Error',
};

const STAGE_ICON: Record<PipelineEvent['stage'], string> = {
  intake: '📋',
  hitl: '💬',
  jira: '🎫',
  build: '🔧',
  production: '🚀',
};

const EVENT_STATUS_CLASS: Record<PipelineEvent['status'], string> = {
  success: 'text-emerald-400',
  error: 'text-rose-400',
  warning: 'text-amber-400',
  pending: 'text-yellow-400',
  info: 'text-gray-400',
};

// ── Helpers ────────────────────────────────────────────────────────────────

function formatDate(iso: string): string {
  return new Date(iso).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatStaleDuration(updatedAt: string): string {
  const diffMs = Date.now() - new Date(updatedAt).getTime();
  const diffMins = Math.floor(diffMs / 60_000);
  if (diffMins < 1) return 'just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  const diffHrs = Math.floor(diffMins / 60);
  if (diffHrs < 24) return `${diffHrs}h ago`;
  return `${Math.floor(diffHrs / 24)}d ago`;
}

const STALE_THRESHOLDS_MS: Partial<Record<PipelineWorkItemStatus, number>> = {
  pending_hitl: 60 * 60_000,      // 1 hour
  escalated: 30 * 60_000,         // 30 min
  building: 2 * 60 * 60_000,      // 2 hours
  deploying: 30 * 60_000,         // 30 min
  in_production: 24 * 60 * 60_000, // 24 hours
};

function isStale(item: PipelineWorkItem): boolean {
  const threshold = STALE_THRESHOLDS_MS[item.overallStatus];
  if (!threshold) return false;
  return Date.now() - new Date(item.updatedAt).getTime() > threshold;
}

function matchesFilter(item: PipelineWorkItem, filter: FilterKey): boolean {
  if (filter === 'all') return true;
  if (filter === 'pending_hitl') return item.hasPendingHitl;
  if (filter === 'building') return item.overallStatus === 'building' || item.overallStatus === 'deploying';
  if (filter === 'in_production') return item.overallStatus === 'in_production';
  if (filter === 'complete') return item.overallStatus === 'complete';
  return true;
}

// ── Sub-components ─────────────────────────────────────────────────────────

interface StatusBadgeProps {
  status: PipelineWorkItemStatus;
  pulsing?: boolean;
}

function StatusBadge({ status, pulsing }: StatusBadgeProps) {
  const cls = OVERALL_STATUS_BADGE[status] ?? 'bg-gray-400/10 text-gray-400 border border-gray-400/30';
  return (
    <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-semibold ${cls}`}>
      {pulsing && status === 'pending_hitl' && (
        <span className="w-1.5 h-1.5 rounded-full bg-amber-400 animate-pulse" />
      )}
      {pulsing && status === 'escalated' && (
        <span className="w-1.5 h-1.5 rounded-full bg-orange-400 animate-pulse" />
      )}
      {OVERALL_STATUS_LABEL[status] ?? status}
    </span>
  );
}

interface EventRowProps {
  event: PipelineEvent;
}

function EventRow({ event }: EventRowProps) {
  const statusCls = EVENT_STATUS_CLASS[event.status] ?? 'text-gray-400';
  return (
    <div className="flex items-start gap-3 py-2">
      <span className="text-base leading-none mt-0.5 shrink-0">{STAGE_ICON[event.stage]}</span>
      <span className={`text-xs font-medium shrink-0 w-28 ${statusCls}`}>
        {formatDate(event.timestamp)}
      </span>
      <span className="inline-flex items-center px-1.5 py-0.5 rounded text-xs bg-gray-100 dark:bg-gray-800 text-gray-500 dark:text-gray-400 shrink-0">
        {event.stage}
      </span>
      <span className={`text-xs flex-1 ${statusCls}`}>
        {event.message}
        {event.linkUrl && event.linkLabel && (
          <a
            href={event.linkUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="ml-2 underline text-cyan-400 hover:text-cyan-300"
          >
            {event.linkLabel}
          </a>
        )}
      </span>
    </div>
  );
}

interface WorkItemCardProps {
  item: PipelineWorkItem;
}

function WorkItemCard({ item }: WorkItemCardProps) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-lg shadow-black/20 overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="w-full text-left px-5 py-4 hover:bg-gray-50/50 dark:hover:bg-gray-800/20 transition-colors"
      >
        <div className="flex items-start justify-between gap-4">
          <div className="flex-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2 mb-1">
              <span className="text-sm font-mono font-semibold text-gray-300">
                📋 {item.ticketId}
              </span>
              <StatusBadge status={item.overallStatus} pulsing />
              {item.hasPendingHitl && item.overallStatus !== 'pending_hitl' && item.overallStatus !== 'escalated' && (
                <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-400/10 text-amber-400 border border-amber-400/30">
                  HITL
                </span>
              )}
              {item.hasDefect && (
                <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-rose-400/10 text-rose-400 border border-rose-400/30">
                  ⚠ Defect
                </span>
              )}
              {isStale(item) && (
                <span
                  className="px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-500/10 text-amber-500 border border-amber-500/30"
                  title={`No activity for ${formatStaleDuration(item.updatedAt)} — this work item may need attention.`}
                >
                  ⏱ Stale
                </span>
              )}
            </div>
            <p className="text-sm text-gray-50 font-medium truncate">{item.ticketTitle}</p>
            <div className="flex flex-wrap items-center gap-3 mt-1 text-xs text-gray-400">
              {item.jiraIssueId && (
                <span>
                  Jira:{' '}
                  {item.jiraIssueUrl ? (
                    <a
                      href={item.jiraIssueUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      onClick={(e) => e.stopPropagation()}
                      className="text-cyan-400 hover:text-cyan-300 underline"
                    >
                      {item.jiraIssueId}
                    </a>
                  ) : (
                    <span className="text-gray-300">{item.jiraIssueId}</span>
                  )}
                </span>
              )}
              {item.prUrl && (
                <span>
                  PR:{' '}
                  <a
                    href={item.prUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    onClick={(e) => e.stopPropagation()}
                    className="text-cyan-400 hover:text-cyan-300 underline"
                  >
                    view PR
                  </a>
                </span>
              )}
              {item.langfuseTraceUrl && (
                <span>
                  <a
                    href={item.langfuseTraceUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    onClick={(e) => e.stopPropagation()}
                    className={[
                      'underline',
                      // Make the trace link more prominent on error runs so it's the
                      // first thing the operator reaches for when debugging a failure.
                      item.overallStatus === 'error'
                        ? 'text-rose-400 hover:text-rose-300'
                        : 'text-violet-400 hover:text-violet-300',
                    ].join(' ')}
                    title="Open this run's trace in Langfuse"
                  >
                    {item.overallStatus === 'error' ? '⚡ trace' : 'trace'}
                  </a>
                </span>
              )}
              <span title={formatDate(item.updatedAt)}>Updated: {formatStaleDuration(item.updatedAt)}</span>
            </div>
          </div>
          <svg
            className={`w-4 h-4 text-gray-400 transition-transform shrink-0 mt-1 ${expanded ? 'rotate-180' : ''}`}
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
            strokeWidth={2}
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
          </svg>
        </div>
      </button>

      {expanded && item.events.length > 0 && (
        <div className="border-t border-gray-100 dark:border-gray-800 bg-gray-50 dark:bg-gray-800/30 px-5 py-3 divide-y divide-gray-100 dark:divide-gray-800/50">
          {[...item.events]
            .sort((a, b) => new Date(a.timestamp).getTime() - new Date(b.timestamp).getTime())
            .map((ev) => (
              <EventRow key={ev.eventId} event={ev} />
            ))}
        </div>
      )}

      {expanded && item.events.length === 0 && (
        <div className="border-t border-gray-100 dark:border-gray-800 bg-gray-50 dark:bg-gray-800/30 px-5 py-4 text-xs text-gray-400">
          No events recorded yet.
        </div>
      )}
    </div>
  );
}

interface FilterBarProps {
  active: FilterKey;
  items: PipelineWorkItem[];
  onChange: (key: FilterKey) => void;
}

function FilterBar({ active, items, onChange }: FilterBarProps) {
  const hitlCount = items.filter((i) => i.hasPendingHitl).length;

  return (
    <div className="flex flex-wrap items-center gap-2">
      {FILTERS.map(({ key, label }) => {
        const isActive = active === key;
        const showCount = key === 'pending_hitl' && hitlCount > 0;
        return (
          <button
            key={key}
            type="button"
            onClick={() => onChange(key)}
            className={[
              'px-4 py-1.5 rounded-full text-xs font-semibold border transition-all',
              isActive
                ? 'bg-cyan-500/20 text-cyan-400 border-cyan-400/50'
                : 'bg-transparent text-gray-400 border-gray-700 hover:border-gray-500 hover:text-gray-300',
            ].join(' ')}
          >
            {label}
            {showCount && (
              <span className="ml-1.5 px-1.5 py-0.5 rounded-full bg-amber-400/20 text-amber-400 text-xs">
                {hitlCount}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

// ── Page ───────────────────────────────────────────────────────────────────

export default function Pipeline() {
  const [items, setItems] = useState<PipelineWorkItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [activeFilter, setActiveFilter] = useState<FilterKey>('all');

  const fetchItems = useCallback(async () => {
    try {
      const data = await getPipelineWorkItems();
      setItems(data);
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Failed to load pipeline items.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchItems();
    const id = setInterval(() => void fetchItems(), POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [fetchItems]);

  const filtered = items
    .filter((i) => matchesFilter(i, activeFilter))
    .sort((a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime());

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-gray-900 dark:text-gray-100">Pipeline</h1>
        <p className="text-sm text-gray-500 dark:text-gray-400 mt-0.5">
          End-to-end view of every request from ServiceNow ticket to production
        </p>
      </div>

      <TriggerHealthBar />

      <FilterBar active={activeFilter} items={items} onChange={setActiveFilter} />

      {isLoading && (
        <div className="flex items-center justify-center py-20">
          <span className="w-6 h-6 rounded-full border-2 border-cyan-500 border-t-transparent animate-spin" />
        </div>
      )}

      {!isLoading && loadError && (
        <div className="flex items-center justify-center py-16 text-rose-400 text-sm">
          {loadError}
        </div>
      )}

      {!isLoading && !loadError && filtered.length === 0 && (
        <div className="flex flex-col items-center justify-center py-16 text-gray-400">
          <span className="text-3xl mb-3">◈</span>
          <p className="text-sm">No work items matching this filter.</p>
        </div>
      )}

      {!isLoading && !loadError && filtered.length > 0 && (
        <div className="space-y-3">
          {filtered.map((item) => (
            <WorkItemCard key={item.ticketId} item={item} />
          ))}
        </div>
      )}

      <CloseLoopPanel />
    </div>
  );
}
