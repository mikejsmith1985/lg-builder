// Dashboard — landing page showing pending approvals, active watchers, and configured rules at a glance

import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { getAdminConfig, getStopEvents, getWorkflows } from '../api/client';
import type { NotificationChannel, StopEvent, Workflow } from '../types';

// ── Constants ──

const STATUS_BADGE_CLASS_MAP: Record<StopEvent['status'], string> = {
  pending: 'bg-orange-100 text-orange-800',
  approved: 'bg-green-100 text-green-800',
  modified: 'bg-yellow-100 text-yellow-800',
  rejected: 'bg-red-100 text-red-800',
};

const STATUS_LABEL_MAP: Record<StopEvent['status'], string> = {
  pending: 'Pending',
  approved: 'Approved',
  modified: 'Modified',
  rejected: 'Rejected',
};

const DASHBOARD_REFRESH_INTERVAL_MS = 5_000;

// ── Helper Functions ──

/**
 * Formats an ISO date string into a human-readable format
 */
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

/**
 * Counts the number of stop events with 'pending' status
 */
function countPendingApprovals(stopEvents: StopEvent[]): number {
  return stopEvents.filter((event) => event.status === 'pending').length;
}

/**
 * Counts the number of enabled notification channels
 */
function countActiveChannels(channels: NotificationChannel[]): number {
  return channels.filter((channel) => channel.isEnabled).length;
}

/**
 * Counts the total number of validation rules across all workflows
 */
function countConfiguredRules(workflows: Workflow[]): number {
  return workflows.reduce((total, workflow) => total + workflow.validationRules.length, 0);
}

/**
 * Returns the 3 most recent stop events sorted by creation date
 */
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
}

/**
 * MetricCard displays a single metric with an optional alert badge
 */
function MetricCard({ title, value, isAlert = false }: MetricCardProps) {
  return (
    <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-6">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-medium text-gray-600">{title}</h3>
        {isAlert && value > 0 && (
          <span className="inline-flex items-center justify-center w-6 h-6 text-xs font-bold text-white bg-red-600 rounded-full">
            {value}
          </span>
        )}
      </div>
      <p className="mt-2 text-3xl font-bold text-gray-900">{value}</p>
    </div>
  );
}

interface QuickActionButtonProps {
  label: string;
  onClick: () => void;
}

/**
 * QuickActionButton renders a primary action button
 */
function QuickActionButton({ label, onClick }: QuickActionButtonProps) {
  return (
    <button
      onClick={onClick}
      className="bg-blue-600 text-white px-6 py-3 rounded-lg font-medium hover:bg-blue-700 transition-colors"
    >
      {label}
    </button>
  );
}

// ── Main Component ──

interface DashboardData {
  workflows: Workflow[];
  channels: NotificationChannel[];
  stopEvents: StopEvent[];
}

/**
 * Dashboard is the main landing page showing key metrics, quick actions, and recent activity
 */
export default function Dashboard() {
  const navigate = useNavigate();

  const [dashboardData, setDashboardData] = useState<DashboardData | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  /**
   * Fetches all dashboard data in parallel on component mount
   */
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

  /**
   * Renders a status badge for a stop event
   */
  function renderStatusBadge(status: StopEvent['status']): JSX.Element {
    const badgeClass = STATUS_BADGE_CLASS_MAP[status];
    const badgeLabel = STATUS_LABEL_MAP[status];

    return (
      <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${badgeClass}`}>
        {badgeLabel}
      </span>
    );
  }

  /**
   * Navigates to the approvals page
   */
  function navigateToApprovals(): void {
    navigate('/approvals');
  }

  /**
   * Navigates to the rules page
   */
  function navigateToRules(): void {
    navigate('/rules');
  }

  /**
   * Navigates to the watchers page
   */
  function navigateToWatchers(): void {
    navigate('/watchers');
  }

  /**
   * Navigates to the runtime page
   */
  function navigateToRuntime(): void {
    navigate('/runtime');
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
      <div className="flex items-center justify-center min-h-screen">
        <div className="flex flex-col items-center space-y-4">
          <div className="w-12 h-12 border-4 border-blue-600 border-t-transparent rounded-full animate-spin"></div>
          <p className="text-gray-600 font-medium">Loading dashboard...</p>
        </div>
      </div>
    );
  }

  // ── Render Error State ──
  if (errorMessage) {
    return (
      <div className="p-6">
        <div className="bg-red-50 border border-red-200 rounded-lg p-6">
          <div className="flex items-start">
            <div className="flex-shrink-0">
              <svg className="h-6 w-6 text-red-600" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M12 8v4m0 4h.01M21 12a9 9 0 11-18 0 9 9 0 0118 0z"
                />
              </svg>
            </div>
            <div className="ml-3">
              <h3 className="text-sm font-medium text-red-800">Error Loading Dashboard</h3>
              <p className="mt-2 text-sm text-red-700">{errorMessage}</p>
              <button
                onClick={() => fetchDashboardData()}
                className="mt-4 bg-red-600 text-white px-4 py-2 rounded-lg text-sm font-medium hover:bg-red-700 transition-colors"
              >
                Retry
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  // ── Render Dashboard Content ──
  if (!dashboardData) {
    return null;
  }

  const pendingApprovalCount = countPendingApprovals(dashboardData.stopEvents);
  const activeChannelCount = countActiveChannels(dashboardData.channels);
  const configuredRuleCount = countConfiguredRules(dashboardData.workflows);
  const recentStopEvents = getRecentStopEvents(dashboardData.stopEvents);
  const hasPendingApprovals = pendingApprovalCount > 0;

  return (
    <div className="p-6 space-y-8">
      {/* Header */}
      <div>
        <h1 className="text-3xl font-bold text-gray-900">Dashboard</h1>
        <p className="mt-2 text-gray-600">
          Monitor workflow approvals, active watchers, and system activity
        </p>
      </div>

      {/* Metric Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <MetricCard title="Pending Approvals" value={pendingApprovalCount} isAlert={true} />
        <MetricCard title="Active Channels" value={activeChannelCount} />
        <MetricCard title="Configured Rules" value={configuredRuleCount} />
      </div>

      {/* Quick Actions */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-6">
        <h2 className="text-lg font-semibold text-gray-900 mb-4">Quick Actions</h2>
        <div className="flex flex-wrap gap-4">
          <QuickActionButton label="Review Approvals" onClick={navigateToApprovals} />
          <QuickActionButton label="Configure Rules" onClick={navigateToRules} />
          <QuickActionButton label="Configure Channels" onClick={() => navigate('/routes')} />
          <QuickActionButton label="Configure Runtime" onClick={navigateToRuntime} />
          <QuickActionButton label="Configure Sources" onClick={navigateToWatchers} />
        </div>
      </div>

      {/* Recent Activity */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-200 p-6">
        <h2 className="text-lg font-semibold text-gray-900 mb-4">Recent Activity</h2>
        {recentStopEvents.length === 0 ? (
          <p className="text-gray-500 text-center py-8">No recent stop events</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full divide-y divide-gray-200">
              <thead className="bg-gray-50">
                <tr>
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
              <tbody className="bg-white divide-y divide-gray-200">
                {recentStopEvents.map((event) => (
                  <tr key={event.id} className="hover:bg-gray-50">
                    <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-900">
                      {event.workflowName}
                    </td>
                    <td className="px-6 py-4 text-sm text-gray-700">
                      <div>{event.reason}</div>
                      {event.summary && (
                        <div className="mt-1 text-xs text-gray-500">{event.summary}</div>
                      )}
                    </td>
                    <td className="px-6 py-4 whitespace-nowrap">
                      {renderStatusBadge(event.status)}
                    </td>
                    <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                      {formatDate(event.createdAt)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
