// GitHubConfigSection — GitHub PR auto-detection settings (repo, token, branch pattern).
//
// Lives alongside the other source/connection settings (ServiceNow, Jira) on the Config
// page rather than buried in the Build Pipeline view, since it is a connection credential.

import { useEffect, useState } from 'react';
import { getBuildWorkflowConfig, saveBuildWorkflowConfig, testGitHubPrConnection } from '../../api/client';
import type { BuildWorkflowConfig } from '../../types';
import PasswordInput from '../PasswordInput';

const INPUT_CLS =
  'w-full px-3 py-2 rounded-lg text-sm bg-white border border-gray-300 text-gray-900 dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500 disabled:opacity-50';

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

export default function GitHubConfigSection() {
  const [config, setConfig] = useState<BuildWorkflowConfig | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [saveResult, setSaveResult] = useState<'saved' | string | null>(null);
  const [isTesting, setIsTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);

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
    setTestResult(null);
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

  async function handleTest() {
    setIsTesting(true);
    setTestResult(null);
    try {
      // Tests the SAVED repo + token via an authenticated GitHub repo read — save first to test edits.
      setTestResult(await testGitHubPrConnection());
    } catch (err) {
      setTestResult({ success: false, message: err instanceof Error ? err.message : 'Test failed.' });
    } finally {
      setIsTesting(false);
    }
  }

  return (
    <div className="bg-gray-50 dark:bg-gray-800/30 border border-gray-200 dark:border-gray-800 rounded-xl p-5">
      <div className="mb-4">
        <span className="text-sm font-semibold text-gray-900 dark:text-gray-100">GitHub PR Detection</span>
        <span className="ml-3 text-xs text-gray-400">Auto-detect PRs by branch name — no webhooks needed.</span>
      </div>
      {config && (
        <div className="space-y-5">
          <GitHubConfigFields config={config} onChange={handleChange} />
          <div className="flex items-center gap-4 flex-wrap">
            <button
              type="button"
              onClick={() => void handleSave()}
              disabled={isSaving}
              className="px-4 py-2 text-sm font-medium rounded-lg bg-cyan-500 hover:bg-cyan-400 text-white disabled:opacity-50 transition-colors"
            >
              {isSaving ? 'Saving…' : 'Save GitHub Config'}
            </button>
            <button
              type="button"
              onClick={() => void handleTest()}
              disabled={isTesting || isSaving}
              className="px-4 py-2 text-sm font-medium rounded-lg border border-gray-300 dark:border-gray-700 text-gray-700 dark:text-gray-200 hover:bg-gray-100 dark:hover:bg-gray-800 disabled:opacity-50 transition-colors"
            >
              {isTesting ? 'Testing…' : 'Test Connection'}
            </button>
            {saveResult === 'saved' && <span className="text-sm text-emerald-400">Saved</span>}
            {saveResult !== null && saveResult !== 'saved' && (
              <span className="text-sm text-rose-400">{saveResult}</span>
            )}
            {testResult !== null && (
              <span className={`text-sm ${testResult.success ? 'text-emerald-400' : 'text-rose-400'}`}>
                {testResult.success ? '✓ ' : '✗ '}{testResult.message}
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
