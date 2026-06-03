// Dashboard — landing page showing pending approvals, active watchers, and configured rules at a glance

import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { getAdminConfig, getStopEvents, getWorkflows, getPipelineWorkItems } from '../api/client';
import type { NotificationChannel, PipelineWorkItem, StopEvent, Workflow } from '../types';
import { InfoTip } from '../components/Tooltip';
import { useOptionalChat } from '../contexts/ChatContext';

function WelcomeBanner() {
  const chat = useOptionalChat();
  const openFlowbot = () => {
    if (chat && chat.dockMode === 'closed') chat.setDockMode('float');
  };
  return (
    <div className="relative overflow-hidden rounded-2xl border border-cyan-500/30 bg-gradient-to-br from-gray-900 via-gray-900 to-cyan-950 p-8 shadow-xl shadow-black/30">
      {/* decorative glow */}
      <div className="pointer-events-none absolute -top-16 -right-16 w-64 h-64 rounded-full bg-cyan-500/10 blur-3xl" />
      <div className="relative">
        <div className="flex items-center gap-3 mb-3">
          <span className="text-4xl">🤖</span>
          <h1 className="text-2xl font-bold text-gray-50">
            Welcome to the DBAI Admin Console
          </h1>
        </div>
        <p className="text-gray-300 text-base max-w-2xl leading-relaxed mb-6">
          This console orchestrates your AI-augmented software delivery pipeline — from intake through
          build, review, and production. <span className="text-cyan-300 font-medium">Flowbot</span> is
          your built-in guide: it can answer questions about any feature, walk you through setup, and
          configure your workflow for you in plain English.
        </p>
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={openFlowbot}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold text-sm transition-all hover:scale-[1.02] shadow-lg shadow-cyan-500/25"
          >
            <span>🤖</span>
            Chat with Flowbot
          </button>
          <span className="text-gray-500 text-sm">← Start here to connect your AI key and get set up</span>
        </div>
      </div>
    </div>
  );
}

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

function countConfiguredRules(workflows: Workflow[]): number {
  return workflows.reduce((total, workflow) => total + workflow.validationRules.length, 0);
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
}

function MetricCard({ title, value, isAlert = false, tip, icon }: MetricCardProps) {
  return (
    <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-6 shadow-lg shadow-black/20 hover:border-gray-300 dark:hover:border-gray-700 transition-all duration-200">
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
  workflows: Workflow[];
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
      const [workflows, adminConfig, stopEvents] = await Promise.all([
        getWorkflows(),
        getAdminConfig(),
        getStopEvents(),
      ]);

      setDashboardData({ workflows, channels: adminConfig.notificationChannels, stopEvents });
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
  const configuredRuleCount = countConfiguredRules(dashboardData.workflows);
  const recentStopEvents = getRecentStopEvents(dashboardData.stopEvents);

  return (
    <div className="space-y-8">
      {/* Welcome Banner */}
      <WelcomeBanner />

      {/* Metric Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <MetricCard
          title="Pending Approvals"
          value={pendingApprovalCount}
          isAlert={true}
          icon="⏳"
          tip="How many tickets are waiting for a Product Owner to respond. These need human input before the AI can continue."
        />
        <MetricCard
          title="Active Channels"
          value={activeChannelCount}
          icon="📡"
          tip="How many messaging channels (like Discord or Teams) are turned on and will receive alerts from the AI."
        />
        <MetricCard
          title="Configured Rules"
          value={configuredRuleCount}
          icon="📋"
          tip="How many validation rules are set up. These are the checks the AI runs to decide if a ticket is ready to work on."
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
          <QuickActionButton label="Configure Rules" onClick={() => navigate('/rules')} />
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
                  <tr key={event.id} className="hover:bg-gray-100 dark:hover:bg-gray-100 dark:hover:bg-gray-800/30 transition-colors">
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

      <RecentCompletions />
    </div>
  );
}
