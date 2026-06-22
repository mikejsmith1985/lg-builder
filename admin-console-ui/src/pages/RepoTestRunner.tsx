// RepoTestRunner — "point the pipeline at any repo": trigger a test run against a repository you
// have access to, and watch its outcome. The access token is sent only with the trigger request and
// is never stored in the browser; the returned owner_key (a hash of the token) is what links a run
// to "my runs" and is kept in localStorage so the list survives reloads.

import { useCallback, useEffect, useMemo, useState } from 'react';
import { startRepoTestRun, listMyRepoTestRuns } from '../api/client';
import type { RepoTestRun } from '../types';

const OWNER_KEYS_STORAGE_KEY = 'dbai-repo-run-owner-keys';

function loadOwnerKeys(): string[] {
  try {
    const raw = localStorage.getItem(OWNER_KEYS_STORAGE_KEY);
    return raw ? (JSON.parse(raw) as string[]) : [];
  } catch {
    return [];
  }
}

function saveOwnerKey(ownerKey: string): string[] {
  const keys = Array.from(new Set([...loadOwnerKeys(), ownerKey]));
  localStorage.setItem(OWNER_KEYS_STORAGE_KEY, JSON.stringify(keys));
  return keys;
}

/** Colored pill for a run's status: queued/running (no outcome yet) or the terminal outcome. */
function OutcomeBadge({ outcome }: { outcome: string | null }) {
  const styles: Record<string, string> = {
    passed: 'bg-emerald-500/15 text-emerald-300',
    failed: 'bg-rose-500/15 text-rose-300',
    no_tests: 'bg-amber-500/15 text-amber-300',
    aborted: 'bg-gray-600/30 text-gray-300',
    running: 'bg-cyan-500/15 text-cyan-300 animate-pulse',
  };
  const label = outcome ?? 'in progress…';
  const key = outcome ?? 'running';
  return (
    <span className={`text-[11px] uppercase tracking-wider px-2 py-0.5 rounded ${styles[key] ?? styles.running}`}>
      {label.replace('_', ' ')}
    </span>
  );
}

const inputClass =
  'w-full px-3 py-2 rounded-lg text-sm bg-gray-800 border border-gray-700 text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500';

export default function RepoTestRunner() {
  const [repository, setRepository] = useState('');
  const [accessToken, setAccessToken] = useState('');
  const [branch, setBranch] = useState('');
  const [testCommand, setTestCommand] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ownerKeys, setOwnerKeys] = useState<string[]>(loadOwnerKeys);
  const [runs, setRuns] = useState<RepoTestRun[]>([]);

  const refreshRuns = useCallback(async () => {
    if (ownerKeys.length === 0) {
      setRuns([]);
      return;
    }
    const batches = await Promise.all(
      ownerKeys.map((key) => listMyRepoTestRuns(key).catch(() => [] as RepoTestRun[])),
    );
    const byId = new Map<string, RepoTestRun>();
    for (const run of batches.flat()) byId.set(run.buildRunId, run);
    setRuns(
      Array.from(byId.values()).sort((a, b) => b.createdTimestamp.localeCompare(a.createdTimestamp)),
    );
  }, [ownerKeys]);

  // Poll so queued → running → outcome transitions appear without a manual refresh.
  useEffect(() => {
    void refreshRuns();
    const handle = setInterval(() => void refreshRuns(), 3000);
    return () => clearInterval(handle);
  }, [refreshRuns]);

  const anyInProgress = useMemo(() => runs.some((r) => r.testOutcome === null), [runs]);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setIsSubmitting(true);
    try {
      const created = await startRepoTestRun({
        repository: repository.trim(),
        accessToken,
        branch: branch.trim() || undefined,
        testCommand: testCommand.trim() || undefined,
      });
      if (created.ownerKey) setOwnerKeys(saveOwnerKey(created.ownerKey));
      setAccessToken(''); // never keep the token around after the request
      void refreshRuns();
    } catch (caught: unknown) {
      setError(caught instanceof Error ? caught.message : 'Failed to start the run.');
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="max-w-4xl mx-auto p-6 space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-gray-100">Test a Repository</h1>
        <p className="text-sm text-gray-400 mt-1">
          Point the pipeline at any repository you can access and run its tests. Your access token is
          used only to start this run and is never stored.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="bg-gray-900/40 border border-gray-800 rounded-xl p-5 space-y-3">
        {error && (
          <p className="text-sm text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-lg px-3 py-2">{error}</p>
        )}
        <label className="block">
          <span className="text-[11px] uppercase tracking-wider text-gray-500">Repository</span>
          <input
            className={inputClass}
            placeholder="owner/repo or https://github.com/owner/repo"
            value={repository}
            onChange={(e) => setRepository(e.target.value)}
            required
          />
        </label>
        <label className="block">
          <span className="text-[11px] uppercase tracking-wider text-gray-500">Access token</span>
          <input
            type="password"
            className={inputClass}
            placeholder="ghp_… (used once, never stored)"
            value={accessToken}
            onChange={(e) => setAccessToken(e.target.value)}
            required
          />
        </label>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <label className="block">
            <span className="text-[11px] uppercase tracking-wider text-gray-500">Branch (optional)</span>
            <input className={inputClass} placeholder="default branch" value={branch} onChange={(e) => setBranch(e.target.value)} />
          </label>
          <label className="block">
            <span className="text-[11px] uppercase tracking-wider text-gray-500">Test command (optional)</span>
            <input className={inputClass} placeholder="auto-detect (Python / Node)" value={testCommand} onChange={(e) => setTestCommand(e.target.value)} />
          </label>
        </div>
        <button
          type="submit"
          disabled={isSubmitting || !repository.trim() || !accessToken}
          className="text-sm px-4 py-2 rounded-lg border border-cyan-500/50 text-cyan-200 hover:border-cyan-400 disabled:opacity-40"
        >
          {isSubmitting ? 'Starting…' : 'Run tests'}
        </button>
      </form>

      <div className="bg-gray-900/40 border border-gray-800 rounded-xl p-5">
        <div className="flex items-center justify-between mb-3">
          <h2 className="text-sm font-semibold text-gray-200">My runs</h2>
          {anyInProgress && <span className="text-[11px] text-cyan-300/80">auto-refreshing…</span>}
        </div>
        {runs.length === 0 ? (
          <p className="text-sm text-gray-500">No runs yet — start one above.</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-[11px] uppercase tracking-wider text-gray-500 text-left">
                <th className="py-1.5">Repository</th>
                <th className="py-1.5">Status</th>
                <th className="py-1.5">Summary</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr key={run.buildRunId} className="border-t border-gray-800/60">
                  <td className="py-2 text-gray-300 font-mono text-xs">{run.repoRef ?? '—'}</td>
                  <td className="py-2"><OutcomeBadge outcome={run.testOutcome} /></td>
                  <td className="py-2 text-gray-400 text-xs">{run.testSummary ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
