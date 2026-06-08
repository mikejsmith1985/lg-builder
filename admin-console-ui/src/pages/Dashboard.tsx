// Dashboard — landing page showing pending approvals, active channels, and active agents at a glance

import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { getAdminConfig, getStopEvents, getPipelineWorkItems, getAgents } from '../api/client';
import type { AgentRecord, NotificationChannel, PipelineWorkItem, StopEvent } from '../types';
import { InfoTip } from '../components/Tooltip';

// ── Recent Completions ──
// Shows the most recently completed pipeline runs (which otherwise vanish from the
// dashboard once their approvals are resolved). Self-contained: fetches its own data so
// it doesn't disturb the existing dashboard load path.

function RecentCompletions() {
  const navigate = useNavigate();
  const [completedItems, setCompletedItems] = useState<PipelineWorkItem[] | null>(null);

  useEffect(() => {
    let isCancelled = false;
    getPipelineWorkItems('complete')
      .then((items) => {
        if (!isCancelled) setCompletedItems(items.slice(0, 10));
      })
      .catch(() => {
        if (!isCancelled) setCompletedItems([]);
      });
    return () => {
      isCancelled = true;
    };
  }, []);

  // Hide the section entirely until we know there is something to show.
  if (completedItems === null || completedItems.length === 0) return null;

  return (
    <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-lg shadow-black/20">
      <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-800">
        <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider">Recent Completions</h2>
      </div>
      <ul className="divide-y divide-gray-200 dark:divide-gray-800">
        {completedItems.map((item) => (
          <li
            key={item.ticketId}
            onClick={() => navigate('/pipeline')}
            className="px-6 py-3 flex items-center gap-3 cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-800/40 transition-colors"
          >
            <span className="text-sm font-medium text-gray-900 dark:text-gray-100">{item.ticketId}</span>
            {item.jiraIssueId && (
              item.jiraIssueUrl ? (
                <a
                  href={item.jiraIssueUrl}
                  target="_blank"
                  rel="noreferrer"
                  onClick={(e) => e.stopPropagation()}
                  className="text-xs text-cyan-400 hover:underline"
                >
                  {item.jiraIssueId}
                </a>
              ) : (
                <span className="text-xs text-gray-400">{item.jiraIssueId}</span>
              )
            )}
            <span className="flex-1 text-xs text-gray-500 truncate">{item.ticketTitle}</span>
            <span
              className={`text-[10px] uppercase tracking-wide px-2 py-0.5 rounded ${
                item.hasDefect
                  ? 'bg-rose-400/10 text-rose-400'
                  : 'bg-emerald-400/10 text-emerald-400'
              }`}
            >
              {item.hasDefect ? 'Defect found' : 'Clean'}
            </span>
            <span className="text-xs text-gray-500 whitespace-nowrap">{formatDate(item.updatedAt)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ── In Progress ──
// Shows pipeline runs that are currently in flight (not yet complete) so the dashboard reflects
// active work — including ready-path tickets that never pause for HITL and so never appear in the
// "Recent Activity" (HITL) table. Self-contained: fetches its own data, hidden when empty.

const IN_PROGRESS_STATUS_LABELS: Record<string, string> = {
  intake: 'Intake',
  pending_hitl: 'Pending review',
  building: 'Building',
  deploying: 'Deploying',
  in_production: 'In production',
  error: 'Error',
};

function InProgressItems() {
  const navigate = useNavigate();
  const [items, setItems] = useState<PipelineWorkItem[] | null>(null);

  useEffect(() => {
    let isCancelled = false;
    const load = () =>
      getPipelineWorkItems()
        .then((all) => {
          if (!isCancelled) setItems(all.filter((i) => i.overallStatus !== 'complete').slice(0, 10));
        })
        .catch(() => {
          if (!isCancelled) setItems([]);
        });
    void load();
    const timer = window.setInterval(load, DASHBOARD_REFRESH_INTERVAL_MS);
    return () => {
      isCancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  if (items === null || items.length === 0) return null;

  return (
    <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-lg shadow-black/20">
      <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-800">
        <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider">In Progress</h2>
      </div>
      <ul className="divide-y divide-gray-200 dark:divide-gray-800">
        {items.map((item) => (
          <li
            key={item.ticketId}
            onClick={() => navigate('/pipeline')}
            className="px-6 py-3 flex items-center gap-3 cursor-pointer hover:bg-gray-50 dark:hover:bg-gray-800/40 transition-colors"
          >
            <span className="text-sm font-medium text-gray-900 dark:text-gray-100">{item.ticketId}</span>
            {item.jiraIssueId && (
              item.jiraIssueUrl ? (
                <a
                  href={item.jiraIssueUrl}
                  target="_blank"
                  rel="noreferrer"
                  onClick={(e) => e.stopPropagation()}
                  className="text-xs text-cyan-400 hover:underline"
                >
                  {item.jiraIssueId}
                </a>
              ) : (
                <span className="text-xs text-gray-400">{item.jiraIssueId}</span>
              )
            )}
            <span className="flex-1 text-xs text-gray-500 truncate">{item.ticketTitle}</span>
            <span className="text-[10px] uppercase tracking-wide px-2 py-0.5 rounded bg-cyan-400/10 text-cyan-300">
              {IN_PROGRESS_STATUS_LABELS[item.overallStatus] ?? item.overallStatus}
            </span>
            <span className="text-xs text-gray-500 whitespace-nowrap">{formatDate(item.updatedAt)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ── Constants ──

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

const DASHBOARD_REFRESH_INTERVAL_MS = 5_000;

// ── Helper Functions ──

function formatDate(dateString: string): string {
  const date = new Date(dateString);
  return date.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function countPendingApprovals(stopEvents: StopEvent[]): number {
  return stopEvents.filter((event) => event.status === 'pending').length;
}

function countActiveChannels(channels: NotificationChannel[]): number {
  return channels.filter((channel) => channel.isEnabled).length;
}

function countActiveAgents(agents: AgentRecord[]): number {
  return agents.length;
}

function getRecentStopEvents(stopEvents: StopEvent[]): StopEvent[] {
  return [...stopEvents]
    .sort((eventA, eventB) => new Date(eventB.createdAt).getTime() - new Date(eventA.createdAt).getTime())
    .slice(0, 3);
}

// ── Sub-Components ──

interface MetricCardProps {
  title: string;
  value: number;
  isAlert?: boolean;
  tip: string;
  icon: string;
  onClick?: () => void;
}

function MetricCard({ title, value, isAlert = false, tip, icon, onClick }: MetricCardProps) {
  return (
    <div
      className={`bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-6 shadow-lg shadow-black/20 hover:border-gray-300 dark:hover:border-gray-700 transition-all duration-200 ${onClick ? 'cursor-pointer' : ''}`}
      onClick={onClick}
      title={onClick ? `Go to ${title}` : undefined}
    >
      <div className="flex items-start justify-between">
        <div className="flex items-center gap-2">
          <span className="text-2xl">{icon}</span>
          <h3 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
            {title}
            <InfoTip tip={tip} />
          </h3>
        </div>
        {isAlert && value > 0 && (
          <span className="inline-flex items-center justify-center w-6 h-6 text-xs font-bold text-gray-950 bg-amber-400 rounded-full animate-pulse">
            {value}
          </span>
        )}
      </div>
      <p className="mt-3 text-4xl font-bold text-gray-50">{value}</p>
    </div>
  );
}

interface QuickActionButtonProps {
  label: string;
  onClick: () => void;
}

function QuickActionButton({ label, onClick }: QuickActionButtonProps) {
  return (
    <button
      onClick={onClick}
      className="bg-gray-800 hover:bg-gray-700 text-gray-200 border border-gray-300 dark:border-gray-700 px-4 py-2.5 rounded-lg text-sm font-medium transition-all duration-150 hover:border-gray-600 hover:scale-[1.01]"
    >
      {label}
    </button>
  );
}

// ── Loading Skeleton ──

function SkeletonCard() {
  return (
    <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-6 space-y-3 animate-pulse">
      <div className="h-3 bg-gray-800 rounded w-1/2" />
      <div className="h-8 bg-gray-800 rounded w-1/4" />
    </div>
  );
}

// ── Main Component ──

interface DashboardData {
  agents: AgentRecord[];
  channels: NotificationChannel[];
  stopEvents: StopEvent[];
}

export default function Dashboard() {
  const navigate = useNavigate();

  const [dashboardData, setDashboardData] = useState<DashboardData | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function fetchDashboardData(shouldShowLoadingState: boolean = true): Promise<void> {
    if (shouldShowLoadingState) {
      setIsLoading(true);
    }
    setErrorMessage(null);

    try {
      const [agents, adminConfig, stopEvents] = await Promise.all([
        getAgents(),
        getAdminConfig(),
        getStopEvents(),
      ]);

      setDashboardData({ agents, channels: adminConfig.notificationChannels, stopEvents });
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Failed to load dashboard data';
      setErrorMessage(message);
    } finally {
      if (shouldShowLoadingState) {
        setIsLoading(false);
      }
    }
  }

  function renderStatusBadge(status: StopEvent['status']): JSX.Element {
    const badgeClass = STATUS_BADGE_CLASS_MAP[status];
    const badgeLabel = STATUS_LABEL_MAP[status];
    return (
      <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${badgeClass}`}>
        {status === 'pending' && <span className="w-1 h-1 bg-amber-400 rounded-full mr-1.5 animate-pulse" />}
        {badgeLabel}
      </span>
    );
  }

  useEffect(() => {
    fetchDashboardData();

    const refreshTimerId = window.setInterval(() => {
      fetchDashboardData(false);
    }, DASHBOARD_REFRESH_INTERVAL_MS);

    return () => window.clearInterval(refreshTimerId);
  }, []);

  // ── Render Loading State ──
  if (isLoading) {
    return (
      <div className="space-y-8">
        <div>
          <div className="h-8 bg-gray-800 rounded w-40 animate-pulse" />
          <div className="h-4 bg-gray-800 rounded w-72 mt-2 animate-pulse" />
        </div>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          <SkeletonCard />
          <SkeletonCard />
          <SkeletonCard />
        </div>
      </div>
    );
  }

  // ── Render Error State ──
  if (errorMessage) {
    return (
      <div className="p-6">
        <div className="bg-rose-400/10 border border-rose-400/30 rounded-xl p-6">
          <div className="flex items-start gap-3">
            <span className="text-rose-400 text-lg">✕</span>
            <div>
              <h3 className="text-sm font-semibold text-rose-300">Error Loading Dashboard</h3>
              <p className="mt-1 text-sm text-rose-400/80">{errorMessage}</p>
              <button
                onClick={() => fetchDashboardData()}
                className="mt-4 bg-rose-500/10 hover:bg-rose-500/20 text-rose-400 border border-rose-500/30 px-4 py-2 rounded-lg text-sm font-medium transition-colors"
              >
                Retry
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (!dashboardData) {
    return null;
  }

  const pendingApprovalCount = countPendingApprovals(dashboardData.stopEvents);
  const activeChannelCount = countActiveChannels(dashboardData.channels);
  const activeAgentCount = countActiveAgents(dashboardData.agents);
  const recentStopEvents = getRecentStopEvents(dashboardData.stopEvents);

  return (
    <div className="space-y-8">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-semibold text-gray-50">Dashboard</h1>
        <p className="mt-1 text-sm text-gray-400">
          Monitor workflow approvals, active channels, and system activity
        </p>
      </div>

      {/* Metric Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <MetricCard
          title="Pending Approvals"
          value={pendingApprovalCount}
          isAlert={true}
          icon="⏳"
          tip="How many tickets are waiting for a Product Owner to respond. These need human input before the AI can continue."
          onClick={() => navigate('/approvals')}
        />
        <MetricCard
          title="Active Channels"
          value={activeChannelCount}
          icon="📡"
          tip="How many messaging channels (like Discord or Teams) are turned on and will receive alerts from the AI."
        />
        <MetricCard
          title="Active Agents"
          value={activeAgentCount}
          icon="◇"
          tip="How many agents (workers + watchers) are registered and available for the Supervisor to route work to."
        />
      </div>

      {/* Quick Actions */}
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-6 shadow-lg shadow-black/20">
        <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider mb-4">
          Quick Actions
        </h2>
        <div className="flex flex-wrap gap-3">
          <button
            onClick={() => navigate('/approvals')}
            className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-4 py-2.5 rounded-lg text-sm transition-all duration-150 hover:scale-[1.01]"
          >
            Review Approvals
          </button>
          <QuickActionButton label="Configure Channels" onClick={() => navigate('/routes')} />
          <QuickActionButton label="Configure Runtime" onClick={() => navigate('/runtime')} />
          <QuickActionButton label="Configure Sources" onClick={() => navigate('/watchers')} />
        </div>
      </div>

      {/* Recent Activity */}
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-lg shadow-black/20">
        <div className="px-6 py-4 border-b border-gray-200 dark:border-gray-800">
          <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider">
            Recent Activity
          </h2>
        </div>
        {recentStopEvents.length === 0 ? (
          <div className="py-16 text-center">
            <p className="text-2xl mb-2">🎉</p>
            <p className="text-sm font-medium text-gray-300">No tickets waiting for review!</p>
            <p className="text-xs text-gray-500 mt-1">The AI is processing everything automatically.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-200 dark:border-gray-800">
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                    Workflow
                  </th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                    Reason
                  </th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                    Status
                  </th>
                  <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                    Created
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-800/50">
                {recentStopEvents.map((event) => (
                  <tr
                    key={event.id}
                    onClick={() => navigate('/approvals')}
                    className="hover:bg-gray-100 dark:hover:bg-gray-100 dark:hover:bg-gray-800/30 transition-colors cursor-pointer"
                    title="Go to Approvals"
                  >
                    <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-100">
                      {event.workflowName}
                    </td>
                    <td className="px-6 py-4 text-sm text-gray-300 max-w-xs">
                      <div>{event.reason}</div>
                      {event.summary && (
                        <div className="mt-0.5 text-xs text-gray-500 truncate">{event.summary}</div>
                      )}
                    </td>
                    <td className="px-6 py-4 whitespace-nowrap">
                      {renderStatusBadge(event.status)}
                    </td>
                    <td className="px-6 py-4 whitespace-nowrap text-xs text-gray-500">
                      {formatDate(event.createdAt)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <InProgressItems />

      <RecentCompletions />
    </div>
  );
}
