// GitHubWriteConnectorSection — configure the GitHub App that powers Create/Writeback/Close → GitHub.
//
// Distinct from the read-only PR-detection GitHub settings: this is the *write* connector, authed as
// a GitHub App (App ID + PEM private key + installation id). The private key is write-only from the
// UI's perspective — it comes back masked ("***"), and re-saving the sentinel keeps the stored key.

import React, { useEffect, useState } from 'react';
import { getGitHubConfig, saveGitHubConfig, testGitHubConnection } from '../api/client';
import type { GitHubConfig } from '../types';
import { DarkInput } from './form/DarkInput';

const MASKED_SECRET_SENTINEL = '***';

const EMPTY_GITHUB_CONFIG: GitHubConfig = {
  repo: '',
  appId: '',
  privateKey: '',
  installationId: '',
  defaultLabels: [],
  isConfigured: false,
};

export default function GitHubWriteConnectorSection() {
  const [config, setConfig] = useState<GitHubConfig>(EMPTY_GITHUB_CONFIG);
  const [isOpen, setIsOpen] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState('');
  const [testMessage, setTestMessage] = useState('');
  const [isTesting, setIsTesting] = useState(false);

  useEffect(() => {
    (async () => {
      try {
        setConfig(await getGitHubConfig());
      } catch {
        // Leave defaults; the section still renders so the operator can configure from scratch.
      }
    })();
  }, []);

  const handleSave = async () => {
    setIsSaving(true);
    setSaveMessage('');
    try {
      const saved = await saveGitHubConfig(config);
      setConfig(saved);
      setSaveMessage('✓ Saved');
      setTimeout(() => setSaveMessage(''), 3000);
    } catch (error) {
      setSaveMessage(error instanceof Error ? error.message : 'Save failed');
    } finally {
      setIsSaving(false);
    }
  };

  const handleTest = async () => {
    setIsTesting(true);
    setTestMessage('');
    try {
      const result = await testGitHubConnection();
      setTestMessage((result.success ? '✓ ' : '✗ ') + result.message);
    } catch (error) {
      setTestMessage(error instanceof Error ? error.message : 'Connection test failed');
    } finally {
      setIsTesting(false);
    }
  };

  return (
    <div className="bg-gray-800/40 border border-gray-700 rounded-xl overflow-hidden">
      <button
        type="button"
        onClick={() => setIsOpen((open) => !open)}
        className="w-full flex items-center justify-between px-4 py-3 text-left"
      >
        <span className="text-sm font-semibold text-gray-100 flex items-center gap-2">
          <span aria-hidden className="w-2 h-2 rounded-full inline-block bg-purple-400" />
          GitHub connection (write)
          {config.isConfigured && <span className="text-[10px] text-emerald-400">● connected</span>}
        </span>
        <svg
          className={`w-4 h-4 text-gray-400 transform transition-transform ${isOpen ? 'rotate-180' : ''}`}
          fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={2}
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
        </svg>
      </button>

      {isOpen && (
        <div className="border-t border-gray-700 px-4 py-4 space-y-3">
          <p className="text-xs text-gray-400">
            Authenticated as a GitHub App so Create/Writeback/Close → GitHub actions can manage issues.
          </p>
          <label className="block">
            <span className="text-xs text-gray-400">Repository (owner/name)</span>
            <DarkInput
              value={config.repo} disabled={isSaving} placeholder="acme/widgets"
              onChange={(event) => setConfig({ ...config, repo: event.target.value })}
            />
          </label>
          <label className="block">
            <span className="text-xs text-gray-400">App ID</span>
            <DarkInput
              value={config.appId} disabled={isSaving} placeholder="123456"
              onChange={(event) => setConfig({ ...config, appId: event.target.value })}
            />
          </label>
          <label className="block">
            <span className="text-xs text-gray-400">Installation ID</span>
            <DarkInput
              value={config.installationId} disabled={isSaving} placeholder="789"
              onChange={(event) => setConfig({ ...config, installationId: event.target.value })}
            />
          </label>
          <label className="block">
            <span className="text-xs text-gray-400">Private key (PEM)</span>
            <textarea
              value={config.privateKey === MASKED_SECRET_SENTINEL ? '' : config.privateKey}
              disabled={isSaving}
              placeholder={config.privateKey === MASKED_SECRET_SENTINEL ? 'A key is stored — leave blank to keep it.' : '-----BEGIN PRIVATE KEY-----'}
              rows={3}
              onChange={(event) => setConfig({ ...config, privateKey: event.target.value })}
              className="w-full px-3 py-2 rounded-lg text-sm bg-gray-800 border border-gray-700 text-gray-100 placeholder-gray-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 disabled:opacity-50 font-mono"
            />
          </label>
          <label className="block">
            <span className="text-xs text-gray-400">Default issue labels (comma-separated)</span>
            <DarkInput
              value={config.defaultLabels.join(', ')} disabled={isSaving} placeholder="intake"
              onChange={(event) =>
                setConfig({
                  ...config,
                  defaultLabels: event.target.value.split(',').map((label) => label.trim()).filter(Boolean),
                })
              }
            />
          </label>

          <div className="flex items-center gap-3 pt-1">
            <button
              type="button" onClick={() => void handleSave()} disabled={isSaving}
              className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-cyan-500 hover:bg-cyan-400 text-gray-950 disabled:opacity-50 transition-colors"
            >
              {isSaving ? 'Saving…' : 'Save GitHub settings'}
            </button>
            <button
              type="button" onClick={() => void handleTest()} disabled={isTesting || isSaving}
              className="px-4 py-1.5 rounded-lg text-xs font-semibold border border-gray-600 text-gray-300 hover:border-cyan-500/50 hover:text-cyan-300 disabled:opacity-50 transition-colors"
            >
              {isTesting ? 'Testing…' : 'Test connection'}
            </button>
            {saveMessage && <span className="text-xs text-emerald-400">{saveMessage}</span>}
          </div>
          {testMessage && <p className="text-xs text-gray-300">{testMessage}</p>}
        </div>
      )}
    </div>
  );
}
