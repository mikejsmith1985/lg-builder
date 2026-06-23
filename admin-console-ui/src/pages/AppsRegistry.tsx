// AppsRegistry — register a repo once, build it, then run it on demand with no 24x7 cost.
// Each app is built into a shared persistent volume and executed in an isolated, scale-to-zero
// container when you hit Run. Apps are updatable (Rebuild) and removable. Read the status live.

import { useCallback, useEffect, useState } from 'react';
import { listApps, registerApp, runApp, rebuildApp, deleteApp } from '../api/client';
import type { RegisteredApp } from '../types';

const STATUS_STYLE: Record<string, string> = {
  registered: 'bg-gray-500/15 text-gray-300',
  building: 'bg-amber-500/15 text-amber-300',
  ready: 'bg-emerald-500/15 text-emerald-300',
  build_failed: 'bg-rose-500/15 text-rose-300',
  running: 'bg-cyan-500/15 text-cyan-300',
};

const BUSY_STATUSES = new Set(['building', 'running']);

export default function AppsRegistry() {
  const [apps, setApps] = useState<RegisteredApp[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [form, setForm] = useState({ name: '', repository: '', runCommand: '', buildCommand: '', accessToken: '' });

  const refresh = useCallback(async () => {
    try {
      setApps(await listApps());
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Failed to load apps.');
    }
  }, []);

  useEffect(() => {
    void refresh();
    const handle = setInterval(() => void refresh(), 3000);
    return () => clearInterval(handle);
  }, [refresh]);

  const onRegister = async (event: React.FormEvent) => {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await registerApp({
        name: form.name.trim(),
        repository: form.repository.trim(),
        runCommand: form.runCommand.trim(),
        buildCommand: form.buildCommand.trim(),
        accessToken: form.accessToken.trim(),
      });
      setForm({ name: '', repository: '', runCommand: '', buildCommand: '', accessToken: '' });
      await refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Failed to register app.');
    } finally {
      setSubmitting(false);
    }
  };

  const act = async (action: () => Promise<unknown>) => {
    setError(null);
    try {
      await action();
      await refresh();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'Action failed.');
    }
  };

  const field = (key: keyof typeof form) => ({
    value: form[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement>) => setForm((f) => ({ ...f, [key]: e.target.value })),
  });
  const inputClass = 'w-full bg-gray-800/60 border border-gray-700 rounded-lg px-3 py-2 text-sm text-gray-100 placeholder-gray-500';

  return (
    <div className="max-w-4xl mx-auto p-6 space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-gray-100">Apps</h1>
        <p className="text-sm text-gray-400 mt-1">
          Register a repo once, build it, then run it on demand — no always-on container, no 24×7 cost.
          Each run executes in its own isolated, scale-to-zero container.
        </p>
      </div>

      {error && (
        <p className="text-sm text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-lg px-3 py-2">{error}</p>
      )}

      <form onSubmit={onRegister} className="bg-gray-900/40 border border-gray-800 rounded-xl p-4 space-y-3">
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-[11px] uppercase tracking-wider text-gray-500 mb-1">App name</label>
            <input {...field('name')} required placeholder="my-service" className={inputClass} />
          </div>
          <div>
            <label className="block text-[11px] uppercase tracking-wider text-gray-500 mb-1">Repository</label>
            <input {...field('repository')} required placeholder="owner/repo or https URL" className={inputClass} />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-[11px] uppercase tracking-wider text-gray-500 mb-1">Run command</label>
            <input {...field('runCommand')} placeholder="python app.py" className={inputClass} />
          </div>
          <div>
            <label className="block text-[11px] uppercase tracking-wider text-gray-500 mb-1">Build command (optional)</label>
            <input {...field('buildCommand')} placeholder="auto-detect (pip install / npm ci)" className={inputClass} />
          </div>
        </div>
        <div>
          <label className="block text-[11px] uppercase tracking-wider text-gray-500 mb-1">Access token (private repos only)</label>
          <input {...field('accessToken')} placeholder="ghp_… (used once to clone, never stored)" className={inputClass} />
        </div>
        <button
          type="submit"
          disabled={submitting}
          className="px-4 py-2 rounded-lg bg-cyan-600/80 hover:bg-cyan-600 text-white text-sm disabled:opacity-50"
        >
          {submitting ? 'Registering…' : 'Register + build'}
        </button>
      </form>

      <div className="bg-gray-900/40 border border-gray-800 rounded-xl divide-y divide-gray-800/60">
        {apps.length === 0 ? (
          <p className="text-sm text-gray-500 p-5">No apps yet — register one above.</p>
        ) : (
          apps.map((app) => {
            const busy = BUSY_STATUSES.has(app.status);
            return (
              <div key={app.appId} className="p-4 space-y-2">
                <div className="flex items-center gap-3">
                  <span className="text-gray-100 font-medium">{app.name}</span>
                  <span className={`text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded ${STATUS_STYLE[app.status] ?? 'bg-gray-500/15 text-gray-300'}`}>
                    {app.status.replace('_', ' ')}
                  </span>
                  <span className="text-xs text-gray-500 font-mono">{app.repoRef}</span>
                  <div className="ml-auto flex gap-2">
                    <button
                      onClick={() => act(() => runApp(app.appId))}
                      disabled={busy || app.status !== 'ready'}
                      className="px-2.5 py-1 rounded text-xs bg-emerald-600/70 hover:bg-emerald-600 text-white disabled:opacity-40"
                    >Run</button>
                    <button
                      onClick={() => act(() => rebuildApp(app.appId))}
                      disabled={busy}
                      className="px-2.5 py-1 rounded text-xs bg-gray-700 hover:bg-gray-600 text-gray-100 disabled:opacity-40"
                    >Rebuild</button>
                    <button
                      onClick={() => act(() => deleteApp(app.appId))}
                      disabled={busy}
                      className="px-2.5 py-1 rounded text-xs bg-rose-700/70 hover:bg-rose-700 text-white disabled:opacity-40"
                    >Remove</button>
                  </div>
                </div>
                <div className="text-xs text-gray-500 font-mono">$ {app.runCommand || '(auto)'}</div>
                {app.status === 'build_failed' && (
                  <div className="text-xs text-rose-400">
                    build failed{app.lastBuildSummary ? ` — ${app.lastBuildSummary}` : ''}
                    {app.lastBuildLogs && (
                      <button
                        onClick={() => setExpanded(expanded === `build-${app.appId}` ? null : `build-${app.appId}`)}
                        className="ml-2 text-cyan-400 hover:underline"
                      >{expanded === `build-${app.appId}` ? 'hide build logs' : 'build logs'}</button>
                    )}
                  </div>
                )}
                {expanded === `build-${app.appId}` && app.lastBuildLogs && (
                  <pre className="text-[11px] text-rose-200/90 bg-black/40 rounded-lg p-3 overflow-x-auto whitespace-pre-wrap">{app.lastBuildLogs}</pre>
                )}
                {app.lastRunOutcome && (
                  <div className="text-xs text-gray-400">
                    last run: <span className={app.lastRunOutcome === 'succeeded' ? 'text-emerald-400' : 'text-rose-400'}>{app.lastRunOutcome}</span>
                    {app.lastRunSummary ? ` — ${app.lastRunSummary}` : ''}
                    {app.lastRunLogs && (
                      <button
                        onClick={() => setExpanded(expanded === `run-${app.appId}` ? null : `run-${app.appId}`)}
                        className="ml-2 text-cyan-400 hover:underline"
                      >{expanded === `run-${app.appId}` ? 'hide logs' : 'logs'}</button>
                    )}
                  </div>
                )}
                {expanded === `run-${app.appId}` && app.lastRunLogs && (
                  <pre className="text-[11px] text-gray-300 bg-black/40 rounded-lg p-3 overflow-x-auto whitespace-pre-wrap">{app.lastRunLogs}</pre>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
