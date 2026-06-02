// Build Pipeline — lists build workflow runs and surfaces HITL resume actions

import React, { useCallback, useEffect, useState } from 'react';
import { getBuildRuns, startBuildRun, resumeBuildRun, getBuildWorkflowConfig, saveBuildWorkflowConfig } from '../api/client';
import type { BuildRun, StartBuildRunPayload, ResumeBuildRunPayload, BuildWorkflowConfig } from '../types';
import PasswordInput from '../components/PasswordInput';

// ── Constants ──────────────────────────────────────────────────────────────

const POLL_INTERVAL_MS = 5_000;

const STATUS_BADGE: Record<string, string> = {
  ASSIGNED: 'bg-blue-400/10 text-blue-400 border border-blue-400/30',
  IN_PROGRESS: 'bg-indigo-400/10 text-indigo-400 border border-indigo-400/30',
  IMPLEMENTATION_TRACKING: 'bg-amber-400/10 text-amber-400 border border-amber-400/30',
  PR_SUBMITTED: 'bg-purple-400/10 text-purple-400 border border-purple-400/30',
  PR_REVIEW: 'bg-orange-400/10 text-orange-400 border border-orange-400/30',
  DEPLOYING: 'bg-cyan-400/10 text-cyan-400 border border-cyan-400/30',
  PRODUCTION_COMPLETE: 'bg-emerald-400/10 text-emerald-400 border border-emerald-400/30',
  ERROR: 'bg-rose-400/10 text-rose-400 border border-rose-400/30',
};

const STATUS_LABEL: Record<string, string> = {
  ASSIGNED: 'Assigned',
  IN_PROGRESS: 'In Progress',
  IMPLEMENTATION_TRACKING: 'Awaiting PR',
  PR_SUBMITTED: 'PR Submitted',
  PR_REVIEW: 'PR Review',
  DEPLOYING: 'Deploying',
  PRODUCTION_COMPLETE: 'Complete',
  ERROR: 'Error',
};

// HITL checkpoints that accept a human response
const RESUMABLE_STATUSES = new Set(['IMPLEMENTATION_TRACKING', 'PR_REVIEW']);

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
  onSubmit: (payload: StartBuildRunPayload) => Promise<void>;
}

function StartRunModal({ onClose, onSubmit }: StartRunModalProps) {
  const [intakeTicketId, setIntakeTicketId] = useState('');
  const [jiraIssueId, setJiraIssueId] = useState('');
  const [jiraIssueUrl, setJiraIssueUrl] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!intakeTicketId.trim() || !jiraIssueId.trim()) {
      setError('Intake Ticket ID and Jira Issue ID are required.');
      return;
    }
    setIsSubmitting(true);
    setError(null);
    try {
      await onSubmit({
        intakeTicketId: intakeTicketId.trim(),
        jiraIssueId: jiraIssueId.trim(),
        jiraIssueUrl: jiraIssueUrl.trim() || undefined,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start build run.');
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-xl w-full max-w-md mx-4 p-6">
        <h2 className="text-base font-semibold text-gray-900 dark:text-gray-100 mb-4">
          Start Build Run
        </h2>
        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
              Intake Ticket ID *
            </label>
            <input
              type="text"
              value={intakeTicketId}
              onChange={(e) => setIntakeTicketId(e.target.value)}
              placeholder="SNow-001"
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
          {error && (
            <p className="text-xs text-rose-400">{error}</p>
          )}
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

interface ResumeModalProps {
  run: BuildRun;
  onClose: () => void;
  onSubmit: (payload: ResumeBuildRunPayload) => Promise<void>;
}

function ResumeModal({ run, onClose, onSubmit }: ResumeModalProps) {
  const isDevPr = run.workflowStatus === 'IMPLEMENTATION_TRACKING';
  const isPrReview = run.workflowStatus === 'PR_REVIEW';

  const [responderInput, setResponderInput] = useState('');
  const [prReviewDecision, setPrReviewDecision] = useState<'approve' | 'reject_code' | 'reject_requirements'>('approve');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const finalInput = isPrReview ? prReviewDecision : responderInput.trim();
    if (!finalInput) {
      setError('A response is required.');
      return;
    }
    const resumeContext = isDevPr ? 'dev_submitted_pr' : 'pr_review_decision';
    setIsSubmitting(true);
    setError(null);
    try {
      await onSubmit({ responderInput: finalInput, resumeContext });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit response.');
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-xl w-full max-w-md mx-4 p-6">
        <h2 className="text-base font-semibold text-gray-900 dark:text-gray-100 mb-1">
          {isDevPr ? 'Submit Pull Request' : 'PR Review Decision'}
        </h2>
        <p className="text-xs text-gray-400 mb-4">Run: {run.buildRunId}</p>
        <form onSubmit={handleSubmit} className="space-y-4">
          {isDevPr && (
            <div>
              <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
                Pull Request URL *
              </label>
              <input
                type="url"
                value={responderInput}
                onChange={(e) => setResponderInput(e.target.value)}
                placeholder="https://github.com/org/repo/pull/42"
                className="w-full px-3 py-2 text-sm bg-gray-50 dark:bg-gray-800 border border-gray-300 dark:border-gray-700 rounded-lg text-gray-900 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500/50"
              />
            </div>
          )}
          {isPrReview && (
            <div>
              <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-2">
                Review Decision *
              </label>
              <div className="space-y-2">
                {(['approve', 'reject_code', 'reject_requirements'] as const).map((decision) => (
                  <label key={decision} className="flex items-center gap-3 cursor-pointer">
                    <input
                      type="radio"
                      name="decision"
                      value={decision}
                      checked={prReviewDecision === decision}
                      onChange={() => setPrReviewDecision(decision)}
                      className="accent-cyan-500"
                    />
                    <span className="text-sm text-gray-700 dark:text-gray-300 capitalize">
                      {decision.replace(/_/g, ' ')}
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}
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
              {isSubmitting ? 'Submitting…' : 'Submit'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

interface RunRowProps {
  run: BuildRun;
  onResume: (run: BuildRun) => void;
}

function RunRow({ run, onResume }: RunRowProps) {
  const canResume =
    RESUMABLE_STATUSES.has(run.workflowStatus) && run.resumePendingContext === null;
  const isPendingRunner = run.resumePendingContext !== null;

  return (
    <tr className="border-t border-gray-100 dark:border-gray-800 hover:bg-gray-50/50 dark:hover:bg-gray-800/30 transition-colors">
      <td className="px-4 py-3 text-xs font-mono text-gray-500 dark:text-gray-400 max-w-[180px] truncate">
        {run.buildRunId}
      </td>
      <td className="px-4 py-3 text-xs text-gray-700 dark:text-gray-300">
        <div>{run.jiraIssueId}</div>
        {run.intakeTicketId && (
          <div className="text-gray-400">{run.intakeTicketId}</div>
        )}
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
        {run.assignedDeveloper ?? <span className="text-gray-300 dark:text-gray-600">—</span>}
      </td>
      <td className="px-4 py-3 text-xs text-gray-400">
        {formatDate(run.updatedTimestamp)}
      </td>
      <td className="px-4 py-3">
        {canResume ? (
          <button
            onClick={() => onResume(run)}
            className="px-3 py-1 text-xs font-medium rounded-lg bg-cyan-500/10 text-cyan-400 border border-cyan-400/30 hover:bg-cyan-500/20 transition-colors"
          >
            Respond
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

// ── GitHub Config Section ──────────────────────────────────────────────────

const INPUT_CLS = 'w-full px-3 py-2 rounded-lg text-sm bg-white border border-gray-300 text-gray-900 dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500 disabled:opacity-50';

function GitHubConfigFields({
  config,
  onChange,
}: {
  config: BuildWorkflowConfig;
  onChange: (updated: Partial<BuildWorkflowConfig>) => void;
}) {
  return (
    <div className="space-y-4">
      <div>
        <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
          GitHub Repository
        </label>
        <input
          type="text"
          value={config.githubRepoUrl}
          onChange={(e) => onChange({ githubRepoUrl: e.target.value })}
          placeholder="owner/repo"
          className={INPUT_CLS}
        />
      </div>
      <div>
        <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
          Personal Access Token
        </label>
        <PasswordInput
          id="github-api-token"
          value={config.githubApiToken}
          onChange={(e) => onChange({ githubApiToken: e.target.value })}
          className={INPUT_CLS}
        />
      </div>
      <div>
        <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1">
          Branch Pattern
        </label>
        <input
          type="text"
          value={config.githubBranchPattern}
          onChange={(e) => onChange({ githubBranchPattern: e.target.value })}
          placeholder="{jira_id}"
          className={INPUT_CLS}
        />
        <p className="mt-1 text-xs text-gray-400">
          Use {'{jira_id}'} as a placeholder — e.g. feature/{'{jira_id}'}-my-change
        </p>
      </div>
    </div>
  );
}

function GitHubConfigSection() {
  const [isOpen, setIsOpen] = useState(false);
  const [config, setConfig] = useState<BuildWorkflowConfig | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [saveResult, setSaveResult] = useState<'saved' | string | null>(null);

  useEffect(() => {
    void getBuildWorkflowConfig().then(setConfig).catch(() => null);
  }, []);

  function handleChange(partial: Partial<BuildWorkflowConfig>) {
    setConfig((prev) => (prev ? { ...prev, ...partial } : prev));
  }

  async function handleSave() {
    if (!config) return;
    setIsSaving(true);
    setSaveResult(null);
    try {
      const saved = await saveBuildWorkflowConfig(config);
      setConfig(saved);
      setSaveResult('saved');
      setTimeout(() => setSaveResult(null), 3000);
    } catch (err) {
      setSaveResult(err instanceof Error ? err.message : 'Save failed.');
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <div className="bg-gray-50 dark:bg-gray-800/30 border border-gray-200 dark:border-gray-800 rounded-xl p-5">
      <button
        type="button"
        onClick={() => setIsOpen((v) => !v)}
        className="flex items-center justify-between w-full text-left"
      >
        <div>
          <span className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            GitHub PR Detection
          </span>
          <span className="ml-3 text-xs text-gray-400">
            Auto-detect PRs by branch name — no webhooks needed.
          </span>
        </div>
        <svg
          className={`w-4 h-4 text-gray-400 transition-transform ${isOpen ? 'rotate-180' : ''}`}
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
          strokeWidth={2}
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
        </svg>
      </button>
      {isOpen && config && (
        <div className="mt-5 space-y-5">
          <GitHubConfigFields config={config} onChange={handleChange} />
          <div className="flex items-center gap-4">
            <button
              type="button"
              onClick={() => void handleSave()}
              disabled={isSaving}
              className="px-4 py-2 text-sm font-medium rounded-lg bg-cyan-500 hover:bg-cyan-400 text-white disabled:opacity-50 transition-colors"
            >
              {isSaving ? 'Saving…' : 'Save GitHub Config'}
            </button>
            {saveResult === 'saved' && (
              <span className="text-sm text-emerald-400">Saved</span>
            )}
            {saveResult !== null && saveResult !== 'saved' && (
              <span className="text-sm text-rose-400">{saveResult}</span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

// ── Page ───────────────────────────────────────────────────────────────────

export default function BuildPipeline() {
  const [runs, setRuns] = useState<BuildRun[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showStartModal, setShowStartModal] = useState(false);
  const [resumeRun, setResumeRun] = useState<BuildRun | null>(null);

  const fetchRuns = useCallback(async () => {
    try {
      const data = await getBuildRuns();
      setRuns(data);
      setLoadError(null);
    } catch (err) {
      setLoadError(err instanceof Error ? err.message : 'Failed to load build runs.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchRuns();
    const intervalId = setInterval(() => void fetchRuns(), POLL_INTERVAL_MS);
    return () => clearInterval(intervalId);
  }, [fetchRuns]);

  async function handleStart(payload: StartBuildRunPayload) {
    await startBuildRun(payload);
    void fetchRuns();
  }

  async function handleResume(payload: ResumeBuildRunPayload) {
    if (!resumeRun) return;
    await resumeBuildRun(resumeRun.buildRunId, payload);
    void fetchRuns();
  }

  const pendingCount = runs.filter(
    (r) => RESUMABLE_STATUSES.has(r.workflowStatus) && r.resumePendingContext === null,
  ).length;

  return (
    <div className="max-w-6xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-gray-900 dark:text-gray-100">
            Build Pipeline
          </h1>
          <p className="text-sm text-gray-500 dark:text-gray-400 mt-0.5">
            AI-augmented build workflow — assignment, planning, PR review, and deployment
          </p>
        </div>
        <div className="flex items-center gap-3">
          {pendingCount > 0 && (
            <span className="flex items-center gap-1.5 text-sm text-amber-400">
              <span className="w-2 h-2 rounded-full bg-amber-400 animate-pulse" />
              {pendingCount} awaiting response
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

      <GitHubConfigSection />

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
            <span className="text-4xl mb-3">◈</span>
            <p className="text-sm">No build runs yet. Start one to begin.</p>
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
                    Jira / Ticket
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                    Status
                  </th>
                  <th className="px-4 py-3 text-left text-xs font-medium text-gray-400 uppercase tracking-wider">
                    Developer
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
                  <RunRow
                    key={run.buildRunId}
                    run={run}
                    onResume={setResumeRun}
                  />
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
      {resumeRun && (
        <ResumeModal
          run={resumeRun}
          onClose={() => setResumeRun(null)}
          onSubmit={handleResume}
        />
      )}
    </div>
  );
}
