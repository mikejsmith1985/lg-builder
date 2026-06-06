// Observability page — shows Langfuse connection status, HITL review metrics, and recent decision history
import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { getLangfuseConfig, getStopEvents, getPipelineWorkItems } from '../api/client';
import type { LangfuseConfig, PipelineWorkItem, StopEvent } from '../types';

// Pipeline statuses that count as "in flight" (work actively moving, not finished or errored).
const PIPELINE_ACTIVE_STATUSES = ['intake', 'pending_hitl', 'building', 'deploying'];

// ── Constants ──────────────────────────────────────────────────────────────

const STATUS_BADGE_CLASS_MAP: Record<StopEvent['status'], string> = {
  pending: 'bg-amber-400/10 text-amber-400 border border-amber-400/30',
  approved: 'bg-emerald-400/10 text-emerald-400 border border-emerald-400/30',
  modified: 'bg-indigo-400/10 text-indigo-400 border border-indigo-400/30',
  rejected: 'bg-rose-400/10 text-rose-400 border border-rose-400/30',
};

const STATUS_LABEL_MAP: Record<StopEvent['status'], string> = {
  pending: 'Pending',
  approved: 'Approved',
  modified: 'Modified',
  rejected: 'Rejected',
};

/** Maximum number of resolved decisions shown in the recent history table */
const MAX_RECENT_DECISIONS = 25;

// ── Helper Functions ──────────────────────────────────────────────────────

function formatDate(dateString: string): string {
  return new Date(dateString).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/** Returns elapsed milliseconds between two ISO timestamps, or null if either is missing */
function elapsedMs(startIso: string, endIso: string | null): number | null {
  if (!endIso) return null;
  return new Date(endIso).getTime() - new Date(startIso).getTime();
}

/** Formats a millisecond duration as a human-readable string like "3m 22s" */
function formatDuration(ms: number): string {
  const totalSeconds = Math.floor(ms / 1000);
  if (totalSeconds < 60) return `${totalSeconds}s`;
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}m ${seconds}s`;
}

function computeApprovalRate(resolvedEvents: StopEvent[]): number | null {
  if (resolvedEvents.length === 0) return null;
  const approvedCount = resolvedEvents.filter((event) => event.status === 'approved').length;
  return Math.round((approvedCount / resolvedEvents.length) * 100);
}

function computeMedianResponseMs(resolvedEvents: StopEvent[]): number | null {
  const durations = resolvedEvents
    .map((event) => elapsedMs(event.createdAt, event.resolvedAt))
    .filter((duration): duration is number => duration !== null && duration > 0);
  if (durations.length === 0) return null;
  durations.sort((a, b) => a - b);
  const mid = Math.floor(durations.length / 2);
  return durations.length % 2 === 0 ? (durations[mid - 1] + durations[mid]) / 2 : durations[mid];
}

// ── Sub-Components ────────────────────────────────────────────────────────

interface MetricTileProps {
  label: string;
  value: string | number;
  subLabel?: string;
  colorClass?: string;
}

function MetricTile({ label, value, subLabel, colorClass = 'text-gray-900 dark:text-gray-50' }: MetricTileProps) {
  return (
    <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-5 shadow-lg shadow-black/20">
      <p className="text-xs font-medium text-gray-400 uppercase tracking-wider mb-1">{label}</p>
      <p className={`text-2xl font-bold ${colorClass}`}>{value}</p>
      {subLabel && <p className="text-xs text-gray-500 dark:text-gray-600 mt-1">{subLabel}</p>}
    </div>
  );
}

interface LangfuseStatusCardProps {
  config: LangfuseConfig | null;
  isLoading: boolean;
}

function LangfuseStatusCard({ config, isLoading }: LangfuseStatusCardProps) {
  if (isLoading) {
    return (
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-5 shadow-lg shadow-black/20 animate-pulse">
        <div className="h-4 bg-gray-200 dark:bg-gray-800 rounded w-1/3 mb-2" />
        <div className="h-3 bg-gray-200 dark:bg-gray-800 rounded w-2/3" />
      </div>
    );
  }

  const isConfigured = Boolean(config?.publicKey);
  const isActive = config?.isEnabled && isConfigured;

  return (
    <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-5 shadow-lg shadow-black/20">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <span className="text-base">⬡</span>
          <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider">Langfuse</h3>
          <span
            className={[
              'inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium',
              isActive
                ? 'bg-emerald-400/10 text-emerald-400 border border-emerald-400/30'
                : 'bg-gray-400/10 text-gray-400 border border-gray-400/30',
            ].join(' ')}
          >
            {isActive ? 'Active' : isConfigured ? 'Disabled' : 'Not configured'}
          </span>
        </div>
        <Link
          to="/runtime"
          className="text-xs text-cyan-500 hover:text-cyan-400 transition-colors"
        >
          Configure →
        </Link>
      </div>

      {isActive ? (
        <div className="space-y-2">
          <p className="text-xs text-gray-500 dark:text-gray-400">
            LLM traces are being sent to{' '}
            <span className="font-mono text-gray-700 dark:text-gray-300">{config?.host}</span>
          </p>
          {config?.dashboardUrl && (
            <a
              href={config.dashboardUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 bg-cyan-500/10 hover:bg-cyan-500/20 text-cyan-400 text-xs font-medium rounded-lg border border-cyan-500/20 transition-colors"
            >
              Open Langfuse Dashboard ↗
            </a>
          )}
        </div>
      ) : (
        <p className="text-xs text-gray-500 dark:text-gray-400">
          {isConfigured
            ? 'Langfuse is configured but currently disabled. Enable it on the Runtime page.'
            : 'Configure Langfuse on the Runtime page to capture LLM traces, token costs, and latency.'}
        </p>
      )}
    </div>
  );
}

// ── Main Page ─────────────────────────────────────────────────────────────

export default function Observability() {
  const [allStopEvents, setAllStopEvents] = useState<StopEvent[]>([]);
  const [langfuseConfig, setLangfuseConfig] = useState<LangfuseConfig | null>(null);
  const [pipelineItems, setPipelineItems] = useState<PipelineWorkItem[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    async function loadData() {
      try {
        const [stopEvents, lfConfig, items] = await Promise.all([
          getStopEvents(),
          getLangfuseConfig().catch(() => null),
          getPipelineWorkItems().catch(() => []),
        ]);
        setAllStopEvents(stopEvents);
        setLangfuseConfig(lfConfig);
        setPipelineItems(items);
      } catch (error) {
        setErrorMessage(error instanceof Error ? error.message : 'Failed to load observability data');
      } finally {
        setIsLoading(false);
      }
    }
    void loadData();
  }, []);

  const resolvedEvents = allStopEvents.filter((event) => event.status !== 'pending');
  const recentDecisions = [...resolvedEvents]
    .sort((a, b) => new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime())
    .slice(0, MAX_RECENT_DECISIONS);

  const approvalRate = computeApprovalRate(resolvedEvents);
  const medianResponseMs = computeMedianResponseMs(resolvedEvents);

  const approvedCount = resolvedEvents.filter((e) => e.status === 'approved').length;
  const rejectedCount = resolvedEvents.filter((e) => e.status === 'rejected').length;
  const modifiedCount = resolvedEvents.filter((e) => e.status === 'modified').length;

  // Pipeline health — a quick read on where work currently sits across the runner phases.
  const inFlightCount = pipelineItems.filter((item) => PIPELINE_ACTIVE_STATUSES.includes(item.overallStatus)).length;
  const inProductionCount = pipelineItems.filter((item) => item.overallStatus === 'in_production').length;
  const completeCount = pipelineItems.filter((item) => item.overallStatus === 'complete').length;
  const errorCount = pipelineItems.filter((item) => item.overallStatus === 'error').length;
  const defectCount = pipelineItems.filter((item) => item.hasDefect).length;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-gray-900 dark:text-gray-50">Observability</h1>
        <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">
          Pipeline health, HITL review metrics, and Langfuse LLM trace connection status.
        </p>
      </div>

      {errorMessage && (
        <div className="bg-rose-500/10 border border-rose-500/20 rounded-xl p-4 text-sm text-rose-400">
          {errorMessage}
        </div>
      )}

      <LangfuseStatusCard config={langfuseConfig} isLoading={isLoading} />

      <section>
        <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider mb-3">
          Pipeline Health
        </h2>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
          <MetricTile label="In Flight" value={isLoading ? '—' : inFlightCount} subLabel="intake → deploy" />
          <MetricTile label="In Production" value={isLoading ? '—' : inProductionCount} colorClass="text-cyan-400" />
          <MetricTile label="Completed" value={isLoading ? '—' : completeCount} colorClass="text-emerald-400" />
          <MetricTile
            label="Defects"
            value={isLoading ? '—' : defectCount}
            colorClass={defectCount > 0 ? 'text-rose-400' : undefined}
          />
          <MetricTile
            label="Errors"
            value={isLoading ? '—' : errorCount}
            colorClass={errorCount > 0 ? 'text-rose-400' : undefined}
          />
        </div>
      </section>

      <section>
        <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider mb-3">
          HITL Review Summary
        </h2>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
          <MetricTile
            label="Total Decisions"
            value={isLoading ? '—' : resolvedEvents.length}
            subLabel="all-time resolved"
          />
          <MetricTile
            label="Approved"
            value={isLoading ? '—' : approvedCount}
            colorClass="text-emerald-400"
          />
          <MetricTile
            label="Rejected"
            value={isLoading ? '—' : rejectedCount}
            colorClass="text-rose-400"
          />
          <MetricTile
            label="Modified"
            value={isLoading ? '—' : modifiedCount}
            colorClass="text-indigo-400"
          />
          <MetricTile
            label="Approval Rate"
            value={isLoading || approvalRate === null ? '—' : `${approvalRate}%`}
            subLabel={
              medianResponseMs !== null
                ? `median response ${formatDuration(medianResponseMs)}`
                : undefined
            }
            colorClass={
              approvalRate !== null && approvalRate >= 80
                ? 'text-emerald-400'
                : approvalRate !== null && approvalRate >= 50
                  ? 'text-amber-400'
                  : 'text-rose-400'
            }
          />
        </div>
      </section>

      <section>
        <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider mb-3">
          Recent Decisions
          {!isLoading && recentDecisions.length > 0 && (
            <span className="ml-2 text-gray-500 normal-case">
              (last {recentDecisions.length})
            </span>
          )}
        </h2>
        <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl shadow-lg shadow-black/20 overflow-hidden">
          {isLoading ? (
            <div className="p-8 text-center text-sm text-gray-400">Loading...</div>
          ) : recentDecisions.length === 0 ? (
            <div className="p-8 text-center">
              <p className="text-sm text-gray-400">No decisions yet</p>
              <p className="text-xs text-gray-500 mt-1">
                Approved, rejected, and modified items will appear here.
              </p>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-gray-100 dark:border-gray-800">
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                      Ticket / Event
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                      Decision
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider hidden sm:table-cell">
                      Reviewer
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider hidden md:table-cell">
                      Response Time
                    </th>
                    <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider hidden lg:table-cell">
                      Created
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-gray-100 dark:divide-gray-800">
                  {recentDecisions.map((event) => {
                    const responseDurationMs = elapsedMs(event.createdAt, event.resolvedAt);
                    return (
                      <tr
                        key={event.id}
                        className="hover:bg-gray-50 dark:hover:bg-gray-800/50 transition-colors"
                      >
                        <td className="px-4 py-3">
                          <p className="font-medium text-gray-900 dark:text-gray-100 truncate max-w-[200px]">
                            {event.workflowId || event.workflowName || event.id}
                          </p>
                          {event.reason && (
                            <p className="text-xs text-gray-500 truncate max-w-[200px]">{event.reason}</p>
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <span
                            className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${STATUS_BADGE_CLASS_MAP[event.status]}`}
                          >
                            {STATUS_LABEL_MAP[event.status]}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-xs text-gray-500 hidden sm:table-cell">
                          {event.responderEmail ?? '—'}
                        </td>
                        <td className="px-4 py-3 text-xs text-gray-500 hidden md:table-cell">
                          {responseDurationMs !== null ? formatDuration(responseDurationMs) : '—'}
                        </td>
                        <td className="px-4 py-3 text-xs text-gray-500 hidden lg:table-cell">
                          {formatDate(event.createdAt)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
