// Production Pipeline — lists production workflow runs and surfaces the
// single HITL verification action (verified / issue_found).

import React, { useCallback, useEffect, useState } from 'react';
import { getProductionRuns, startProductionRun, resumeProductionRun } from '../api/client';
import type { ProductionRun, StartProductionRunPayload, ResumeProductionRunPayload } from '../types';

// ── Constants ──────────────────────────────────────────────────────────────

const POLL_INTERVAL_MS = 5_000;

const STATUS_BADGE: Record<string, string> = {
  VERIFYING_PRODUCTION: 'bg-amber-400/10 text-amber-400 border border-amber-400/30',
  MONITORING: 'bg-indigo-400/10 text-indigo-400 border border-indigo-400/30',
  ENHANCEMENT_FLAGGED: 'bg-purple-400/10 text-purple-400 border border-purple-400/30',
  PRODUCTION_COMPLETE: 'bg-emerald-400/10 text-emerald-400 border border-emerald-400/30',
  ERROR: 'bg-rose-400/10 text-rose-400 border border-rose-400/30',
};

const STATUS_LABEL: Record<string, string> = {
  VERIFYING_PRODUCTION: 'Awaiting Verification',
  MONITORING: 'Monitoring',
  ENHANCEMENT_FLAGGED: 'Defects Found',
  PRODUCTION_COMPLETE: 'Complete',
  ERROR: 'Error',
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

function statusBadgeClass(status: string): string {
  return STATUS_BADGE[status] ?? 'bg-gray-400/10 text-gray-400 border border-gray-400/30';
}

function statusLabel(status: string): string {
  return STATUS_LABEL[status] ?? status;
}

// ── Sub-components ─────────────────────────────────────────────────────────

interface StartRunModalProps {
  onClose: () => void;
  onSubmit: (payload: StartProductionRunPayload) => Promise<void>;
}

function StartRunModal({ onClose, onSubmit }: StartRunModalProps) {
  const [buildRunId, setBuildRunId] = useState('');
  const [jiraIssueId, setJiraIssueId] = useState('');
  const [jiraIssueUrl, setJiraIssueUrl] = useState('');
  const [deployedVersion, setDeployedVersion] = useState('');
  const [deployedEnvironment, setDeployedEnvironment] = useState('production');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!buildRunId.trim() || !jiraIssueId.trim()) {
      setError('Build Run ID and Jira Issue ID are required.');
      return;
    }
    setIsSubmitting(true);
    setError(null);
    try {
      await onSubmit({
        buildRunId: buildRunId.trim(),
        jiraIssueId: jiraIssueId.trim(),
        jiraIssueUrl: jiraIssueUrl.trim() || undefined,
        deployedVersion: deployedVersion.trim() || undefined,
        deployedEnvironment: deployedEnvironment.trim() || 'production',
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start production run.');
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-xl w-full max-w-md mx-4 p-6">
        <h2 className="text-base font-semibold text-gray-900 dark:text-gray-100 mb-4">
          Start Production Run
        </h2>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
              Build Run ID *
            </label>
            <input
              type="text"
              value={buildRunId}
              onChange={(e) => setBuildRunId(e.target.value)}
              placeholder="build_run_2024_abc"
              className="w-full px-3 py-2 text-sm bg-gray-50 dark:bg-gray-800 border border-gray-300 dark:border-gray-700 rounded-lg text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
              Jira Issue ID *
            </label>
            <input
              type="text"
              value={jiraIssueId}
              onChange={(e) => setJiraIssueId(e.target.value)}
              placeholder="PROJ-1"
              className="w-full px-3 py-2 text-sm bg-gray-50 dark:bg-gray-800 border border-gray-300 dark:border-gray-700 rounded-lg text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
              Jira Issue URL
            </label>
            <input
              type="url"
              value={jiraIssueUrl}
              onChange={(e) => setJiraIssueUrl(e.target.value)}
              placeholder="https://jira.example.com/PROJ-1"
              className="w-full px-3 py-2 text-sm bg-gray-50 dark:bg-gray-800 border border-gray-300 dark:border-gray-700 rounded-lg text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
            />
          </div>
          <div className="flex gap-3">
            <div className="flex-1">
              <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
                Deployed Version
              </label>
              <input
                type="text"
                value={deployedVersion}
                onChange={(e) => setDeployedVersion(e.target.value)}
                placeholder="v1.2.3"
                className="w-full px-3 py-2 text-sm bg-gray-50 dark:bg-gray-800 border border-gray-300 dark:border-gray-700 rounded-lg text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
              />
            </div>
            <div className="flex-1">
              <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
                Environment
              </label>
              <input
                type="text"
                value={deployedEnvironment}
                onChange={(e) => setDeployedEnvironment(e.target.value)}
                placeholder="production"
                className="w-full px-3 py-2 text-sm bg-gray-50 dark:bg-gray-800 border border-gray-300 dark:border-gray-700 rounded-lg text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
              />
            </div>
          </div>
          {error && <p className="text-xs text-rose-400">{error}</p>}
          <div className="flex justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-sm rounded-lg text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="px-4 py-2 text-sm font-medium rounded-lg bg-cyan-500 hover:bg-cyan-400 text-white disabled:opacity-50 transition-colors"
            >
              {isSubmitting ? 'Starting…' : 'Start Run'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

interface VerifyModalProps {
  run: ProductionRun;
  onClose: () => void;
  onSubmit: (payload: ResumeProductionRunPayload) => Promise<void>;
}

function VerifyModal({ run, onClose, onSubmit }: VerifyModalProps) {
  const [decision, setDecision] = useState<'verified' | 'issue_found'>('verified');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setIsSubmitting(true);
    setError(null);
    try {
      await onSubmit({ responderInput: decision, resumeContext: 'production_verified' });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit verification.');
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-xl w-full max-w-md mx-4 p-6">
        <h2 className="text-base font-semibold text-gray-900 dark:text-gray-100 mb-1">
          Production Verification
        </h2>
        <p className="text-xs text-gray-400 mb-1">Run: {run.productionRunId}</p>
        {run.deployedVersion && (
          <p className="text-xs text-gray-400 mb-4">
            Version: {run.deployedVersion} · {run.deployedEnvironment}
          </p>
        )}
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-3">
            <label className="flex items-start gap-3 p-3 rounded-lg border border-emerald-400/30 bg-emerald-400/5 cursor-pointer hover:bg-emerald-400/10 transition-colors">
              <input
                type="radio"
                name="decision"
                value="verified"
                checked={decision === 'verified'}
                onChange={() => setDecision('verified')}
                className="mt-0.5 accent-emerald-500"
              />
              <div>
                <p className="text-sm font-medium text-gray-900 dark:text-gray-100">Verified</p>
                <p className="text-xs text-gray-400">
                  Deployment looks good — proceed to automated monitoring scan.
                </p>
              </div>
            </label>
            <label className="flex items-start gap-3 p-3 rounded-lg border border-rose-400/30 bg-rose-400/5 cursor-pointer hover:bg-rose-400/10 transition-colors">
              <input
                type="radio"
                name="decision"
                value="issue_found"
                checked={decision === 'issue_found'}
                onChange={() => setDecision('issue_found')}
                className="mt-0.5 accent-rose-500"
              />
              <div>
                <p className="text-sm font-medium text-gray-900 dark:text-gray-100">Issue Found</p>
                <p className="text-xs text-gray-400">
                  Something is wrong — flags for monitoring scan to capture defect signals.
                </p>
              </div>
            </label>
          </div>
          {error && <p className="text-xs text-rose-400">{error}</p>}
          <div className="flex justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-sm rounded-lg text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 transition-colors"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="px-4 py-2 text-sm font-medium rounded-lg bg-cyan-500 hover:bg-cyan-400 text-white disabled:opacity-50 transition-colors"
            >
              {isSubmitting ? 'Submitting…' : 'Submit Verification'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

interface RunRowProps {
  run: ProductionRun;
  onVerify: (run: ProductionRun) => void;
}

function RunRow({ run, onVerify }: RunRowProps) {
  const canVerify =
    run.workflowStatus === 'VERIFYING_PRODUCTION' && run.resumePendingContext === null;
  const isPendingRunner = run.resumePendingContext !== null;

  return (
    <tr className="border-t border-gray-100 dark:border-gray-800 hover:bg-gray-50/50 dark:hover:bg-gray-800/30 transition-colors">
      <td className="px-4 py-3 text-xs font-mono text-gray-500 dark:text-gray-400 max-w-[200px] truncate">
        {run.productionRunId}
      </td>
      <td className="px-4 py-3 text-xs text-gray-700 dark:text-gray-300">
        <div>{run.jiraIssueId}</div>
        {run.deployedVersion && (
          <div className="text-gray-400">{run.deployedVersion}</div>
        )}
      </td>
      <td className="px-4 py-3 text-xs text-gray-400">
        {run.deployedEnvironment}
      </td>
      <td className="px-4 py-3">
        <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${statusBadgeClass(run.workflowStatus)}`}>
          {statusLabel(run.workflowStatus)}
        </span>
        {isPendingRunner && (
          <span className="ml-2 text-xs text-amber-400 animate-pulse">awaiting runner</span>
        )}
      </td>
      <td className="px-4 py-3 text-xs text-gray-500 dark:text-gray-400">
        {run.defectsDetected.length > 0 ? (
          <span className="text-rose-400">{run.defectsDetected.length} defect{run.defectsDetected.length !== 1 ? 's' : ''}</span>
        ) : run.workflowStatus === 'PRODUCTION_COMPLETE' ? (
          <span className="text-emerald-400">none</span>
        ) : (
          <span className="text-gray-300 dark:text-gray-600">—</span>
        )}
      </td>
      <td className="px-4 py-3 text-xs text-gray-400">
        {formatDate(run.updatedTimestamp)}
      </td>
      <td className="px-4 py-3">
        {canVerify ? (
          <button
            onClick={() => onVerify(run)}
            className="px-3 py-1 text-xs font-medium rounded-lg bg-cyan-500/10 text-cyan-400 border border-cyan-400/30 hover:bg-cyan-500/20 transition-colors"
          >
            Verify
          </button>
        ) : run.errorMessage ? (
          <span
            className="text-xs text-rose-400 cursor-help"
            title={run.errorMessage}
          >
            {run.errorPhase ?? 'error'}
          </span>
        ) : null}
      </td>
    </tr>
  );
}

// ── Page ───────────────────────────────────────────────────────────────────

export default function ProductionPipeline() {
  const [runs, setRuns] = useState<ProductionRun[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showStartModal, setShowStartModal] = useState(false);
  const [verifyRun, setVerifyRun] = useState<ProductionRun | null>(null);

  const fetchRuns = useCallback(async () => {
    try {
      const data = await getProductionRuns();
      setRuns(data);
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Failed to load production runs.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchRuns();
    const intervalId = setInterval(() => void fetchRuns(), POLL_INTERVAL_MS);
    return () => clearInterval(intervalId);
  }, [fetchRuns]);

  async function handleStart(payload: StartProductionRunPayload) {
    await startProductionRun(payload);
    void fetchRuns();
  }

  async function handleVerify(payload: ResumeProductionRunPayload) {
    if (!verifyRun) return;
    await resumeProductionRun(verifyRun.productionRunId, payload);
    void fetchRuns();
  }

  const pendingVerifyCount = runs.filter(
    (r) => r.workflowStatus === 'VERIFYING_PRODUCTION' && r.resumePendingContext === null,
  ).length;

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-gray-900 dark:text-gray-100">
            Production Pipeline
          </h1>
          <p className="text-sm text-gray-500 dark:text-gray-400 mt-0.5">
            Post-deployment verification, monitoring scan, and enhancement signal capture
          </p>
        </div>
        <div className="flex items-center gap-3">
          {pendingVerifyCount > 0 && (
            <span className="flex items-center gap-1.5 text-sm text-amber-400">
              <span className="w-2 h-2 rounded-full bg-amber-400 animate-pulse" />
              {pendingVerifyCount} awaiting verification
            </span>
          )}
          <button
            onClick={() => setShowStartModal(true)}
            className="px-4 py-2 text-sm font-medium rounded-lg bg-cyan-500 hover:bg-cyan-400 text-white transition-colors"
          >
            + Start Run
          </button>
        </div>
      </div>

      {/* Content */}
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-lg shadow-black/20 overflow-hidden">
        {isLoading ? (
          <div className="flex items-center justify-center py-16 text-gray-400 text-sm">
            Loading…
          </div>
        ) : loadError ? (
          <div className="flex items-center justify-center py-16 text-rose-400 text-sm">
            {loadError}
          </div>
        ) : runs.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-16 text-gray-400">
            <span className="text-4xl mb-3">◎</span>
            <p className="text-sm">No production runs yet. Start one after a deployment.</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-100 dark:border-gray-800">
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                    Run ID
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                    Jira / Version
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                    Environment
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                    Status
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                    Defects
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                    Updated
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                    Action
                  </th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <RunRow key={run.productionRunId} run={run} onVerify={setVerifyRun} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Modals */}
      {showStartModal && (
        <StartRunModal
          onClose={() => setShowStartModal(false)}
          onSubmit={handleStart}
        />
      )}
      {verifyRun && (
        <VerifyModal
          run={verifyRun}
          onClose={() => setVerifyRun(null)}
          onSubmit={handleVerify}
        />
      )}
    </div>
  );
}
