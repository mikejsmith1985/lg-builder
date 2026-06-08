// CloseLoopPanel — monitors Jira↔ServiceNow link records for close-the-loop status.
// Shows open links pending SNow close and a collapsible recently-closed section.

import React, { useEffect, useState } from 'react';
import { getCloseLoopLinks } from '../api/client';
import type { CloseLoopLinkItem, CloseLoopLinksData } from '../types';
import { InfoTip } from './Tooltip';

const POLL_INTERVAL_MS = 30_000;

function formatAge(isoTimestamp: string | null): string {
  if (!isoTimestamp) return '—';
  const diffMs = Date.now() - new Date(isoTimestamp).getTime();
  const diffMins = Math.floor(diffMs / 60_000);
  if (diffMins < 1) return 'just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  const diffHrs = Math.floor(diffMins / 60);
  if (diffHrs < 24) return `${diffHrs}h ago`;
  return `${Math.floor(diffHrs / 24)}d ago`;
}

interface LinkRowProps {
  link: CloseLoopLinkItem;
  isClosed?: boolean;
}

function LinkRow({ link, isClosed = false }: LinkRowProps) {
  return (
    <tr className="border-b border-gray-800 last:border-0 hover:bg-gray-800/30 transition-colors">
      <td className="py-2 px-3 text-xs font-mono text-cyan-400">{link.jiraIssueKey}</td>
      <td className="py-2 px-3 text-xs font-mono text-gray-300">{link.snowTicketIdentifier}</td>
      <td className="py-2 px-3 text-xs text-gray-400">{link.lastJiraStatus || '—'}</td>
      <td className="py-2 px-3 text-xs text-gray-500">{formatAge(isClosed ? link.closedAt : link.createdAt)}</td>
      <td className="py-2 px-3 text-xs">
        {link.dodBlockReason ? (
          <span className="text-amber-400" title={link.dodBlockReason}>
            ⚠ DoD blocked
          </span>
        ) : isClosed ? (
          <span className="text-emerald-400">Closed</span>
        ) : (
          <span className="text-sky-400">Pending close</span>
        )}
      </td>
    </tr>
  );
}

export function CloseLoopPanel() {
  const [data, setData] = useState<CloseLoopLinksData>({ openLinks: [], recentlyClosed: [] });
  const [showClosed, setShowClosed] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);

  const refresh = async () => {
    const result = await getCloseLoopLinks();
    setData(result);
    setLastUpdated(new Date());
  };

  useEffect(() => {
    refresh();
    const interval = setInterval(refresh, POLL_INTERVAL_MS);
    return () => clearInterval(interval);
  }, []);

  const hasAnyData = data.openLinks.length > 0 || data.recentlyClosed.length > 0;

  return (
    <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl shadow-lg shadow-black/20 overflow-hidden">
      <div className="px-4 py-3 border-b border-gray-800 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <h3 className="text-sm font-semibold text-gray-100">Close-Loop Status</h3>
          <InfoTip tip="Tracks Jira↔ServiceNow ticket links. When a Jira issue reaches Done and the Definition of Done gate passes, the originating ServiceNow ticket is automatically closed. DoD blocked links are held open with the reason shown here." />
        </div>
        {lastUpdated && (
          <span className="text-xs text-gray-600">
            Updated {formatAge(lastUpdated.toISOString())}
          </span>
        )}
      </div>

      {!hasAnyData ? (
        <div className="px-4 py-6 text-center text-xs text-gray-600">
          No Jira↔ServiceNow links recorded yet. Links appear here after the first intake run that creates a Jira issue.
        </div>
      ) : (
        <>
          {/* Open links table */}
          {data.openLinks.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead>
                  <tr className="border-b border-gray-800">
                    <th className="py-2 px-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                      Jira Issue
                      <InfoTip tip="The Jira issue created from this ServiceNow ticket." />
                    </th>
                    <th className="py-2 px-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                      SNow Ticket
                      <InfoTip tip="The originating ServiceNow ticket that will be closed when the Jira issue reaches Done." />
                    </th>
                    <th className="py-2 px-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Last Status</th>
                    <th className="py-2 px-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Open For</th>
                    <th className="py-2 px-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">
                      DoD Block Reason
                      <InfoTip tip="When shown, the close-the-loop trigger checked and found the Definition of Done gate not yet satisfied. The reason is posted as a Jira comment and shown here." />
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.openLinks.map((link) => (
                    <LinkRow key={link.jiraIssueKey} link={link} isClosed={false} />
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {data.openLinks.length === 0 && (
            <div className="px-4 py-4 text-xs text-gray-600">
              No open links — all tracked tickets have been closed.
            </div>
          )}

          {/* Recently closed collapsible */}
          {data.recentlyClosed.length > 0 && (
            <div className="border-t border-gray-800">
              <button
                type="button"
                onClick={() => setShowClosed((v) => !v)}
                className="w-full px-4 py-2 flex items-center gap-2 text-xs text-gray-500 hover:text-gray-300 transition-colors"
              >
                <span>{showClosed ? '▾' : '▸'}</span>
                Recently Closed ({data.recentlyClosed.length})
              </button>
              {showClosed && (
                <div className="overflow-x-auto border-t border-gray-800">
                  <table className="w-full">
                    <thead>
                      <tr className="border-b border-gray-800">
                        <th className="py-2 px-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Jira Issue</th>
                        <th className="py-2 px-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">SNow Ticket</th>
                        <th className="py-2 px-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Last Status</th>
                        <th className="py-2 px-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">Closed</th>
                        <th className="py-2 px-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider">State</th>
                      </tr>
                    </thead>
                    <tbody>
                      {data.recentlyClosed.map((link) => (
                        <LinkRow key={link.jiraIssueKey} link={link} isClosed={true} />
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
