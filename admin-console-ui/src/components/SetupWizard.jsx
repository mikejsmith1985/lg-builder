// SetupWizard — shown on first load when GET /api/setup/status returns setup_required: true.
// Once the user configures an LLM key and the connection test passes, onComplete() is called
// and the full admin console renders normally. Existing users with a key already configured
// never see this component.

import React, { useState } from 'react';

// ── Provider defaults ──────────────────────────────────────────────────────

const PROVIDERS = [
  { id: 'anthropic', label: 'Anthropic', defaultModel: 'claude-sonnet-4-5' },
  { id: 'openai',    label: 'OpenAI',    defaultModel: 'gpt-4o' },
  { id: 'gemini',    label: 'Gemini',    defaultModel: 'gemini-1.5-pro' },
];

// ── SetupWizard ────────────────────────────────────────────────────────────

/**
 * SetupWizard — full-screen card that collects provider, model, and API key,
 * then posts to /api/setup/configure-llm and runs a connection test before
 * handing control back to the caller via onComplete().
 *
 * @param {{ onComplete: () => void }} props
 */
export default function SetupWizard({ onComplete }) {
  const [providerId, setProviderId]   = useState('anthropic');
  const [model, setModel]             = useState(PROVIDERS[0].defaultModel);
  const [apiKey, setApiKey]           = useState('');
  const [isRevealed, setIsRevealed]   = useState(false);
  const [status, setStatus]           = useState('idle'); // 'idle' | 'loading' | 'error' | 'success'
  const [errorMessage, setErrorMessage] = useState('');

  // When the user changes provider, reset the model to its default
  function handleProviderChange(newProviderId) {
    setProviderId(newProviderId);
    const provider = PROVIDERS.find((p) => p.id === newProviderId);
    if (provider) setModel(provider.defaultModel);
  }

  async function handleSubmit(e) {
    e.preventDefault();
    if (!apiKey.trim()) {
      setErrorMessage('API key is required.');
      setStatus('error');
      return;
    }

    setStatus('loading');
    setErrorMessage('');

    try {
      // Step 1 — save configuration
      const configRes = await fetch('/api/setup/configure-llm', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider: providerId, model: model.trim(), api_key: apiKey.trim() }),
      });

      if (!configRes.ok) {
        const body = await configRes.json().catch(() => ({}));
        const detail = body?.detail ?? `Server responded with ${configRes.status}`;
        throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
      }

      // Step 2 — test the connection
      const testRes = await fetch('/api/setup/test-connection', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider: providerId, model: model.trim(), api_key: apiKey.trim() }),
      });

      if (!testRes.ok) {
        const body = await testRes.json().catch(() => ({}));
        const detail = body?.detail ?? `Connection test failed (${testRes.status})`;
        throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail));
      }

      const testData = await testRes.json().catch(() => ({}));
      if (testData.success === false) {
        throw new Error(testData.message ?? 'Connection test did not succeed.');
      }

      setStatus('success');
      // Short delay so the user sees the success state before the wizard dismisses
      setTimeout(onComplete, 800);
    } catch (err) {
      setErrorMessage(err.message ?? 'An unexpected error occurred.');
      setStatus('error');
    }
  }

  const isLoading = status === 'loading';
  const isSuccess = status === 'success';

  return (
    // Full-screen backdrop
    <div className="min-h-screen bg-gray-50 dark:bg-gray-950 flex items-center justify-center p-4">
      <div className="w-full max-w-md bg-white dark:bg-gray-900 rounded-2xl border border-gray-200 dark:border-gray-800 shadow-xl shadow-gray-200/60 dark:shadow-black/40 p-8">

        {/* Header */}
        <div className="flex items-center gap-3 mb-6">
          <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-cyan-500 to-indigo-600 flex items-center justify-center shadow-lg shadow-cyan-500/20 flex-shrink-0">
            <span className="text-white text-sm font-bold">W</span>
          </div>
          <div>
            <h1 className="text-base font-semibold bg-gradient-to-r from-cyan-600 to-indigo-500 dark:from-cyan-400 dark:to-indigo-400 bg-clip-text text-transparent leading-tight">
              Workflow Admin Console
            </h1>
            <p className="text-xs text-gray-500 dark:text-gray-400">First-run setup</p>
          </div>
        </div>

        <p className="text-sm text-gray-600 dark:text-gray-400 mb-6">
          Configure your LLM provider to get started. You can change this later in Settings.
        </p>

        <form onSubmit={handleSubmit} className="space-y-4">

          {/* Provider selector */}
          <div>
            <label className="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1.5">
              Provider
            </label>
            <div className="flex gap-2">
              {PROVIDERS.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => handleProviderChange(p.id)}
                  disabled={isLoading || isSuccess}
                  className={[
                    'flex-1 py-2 px-3 rounded-lg text-xs font-medium border transition-all duration-150',
                    'disabled:opacity-50 disabled:cursor-not-allowed',
                    providerId === p.id
                      ? 'bg-cyan-500/10 border-cyan-500 text-cyan-600 dark:text-cyan-400 dark:border-cyan-500'
                      : 'bg-white dark:bg-gray-800 border-gray-300 dark:border-gray-700 text-gray-600 dark:text-gray-400 hover:border-gray-400 dark:hover:border-gray-600',
                  ].join(' ')}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>

          {/* Model name */}
          <div>
            <label
              htmlFor="sw-model"
              className="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1.5"
            >
              Model
            </label>
            <input
              id="sw-model"
              type="text"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              disabled={isLoading || isSuccess}
              className="w-full px-3 py-2 rounded-lg text-sm
                bg-white border border-gray-300 text-gray-900 placeholder-gray-400
                dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500
                focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
                disabled:opacity-50 disabled:cursor-not-allowed"
            />
          </div>

          {/* API key */}
          <div>
            <label
              htmlFor="sw-apikey"
              className="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1.5"
            >
              API Key
            </label>
            <div className="relative">
              <input
                id="sw-apikey"
                type={isRevealed ? 'text' : 'password'}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder="Paste your API key here"
                disabled={isLoading || isSuccess}
                autoComplete="off"
                className="w-full px-3 py-2 pr-10 rounded-lg text-sm
                  bg-white border border-gray-300 text-gray-900 placeholder-gray-400
                  dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500
                  focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
                  disabled:opacity-50 disabled:cursor-not-allowed"
              />
              <button
                type="button"
                onClick={() => setIsRevealed((v) => !v)}
                disabled={isLoading || isSuccess}
                aria-label="Toggle API key visibility"
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 dark:hover:text-gray-200 disabled:opacity-50"
              >
                {isRevealed ? (
                  // Eye-slash (hide)
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
                    <path fillRule="evenodd" d="M3.28 2.22a.75.75 0 00-1.06 1.06l14.5 14.5a.75.75 0 101.06-1.06l-1.745-1.745a10.029 10.029 0 003.3-4.38 1.651 1.651 0 000-1.185A10.004 10.004 0 009.999 3a9.956 9.956 0 00-4.744 1.194L3.28 2.22zM7.752 6.69l1.092 1.092a2.5 2.5 0 013.374 3.373l1.091 1.092a4 4 0 00-5.557-5.557z" clipRule="evenodd" />
                    <path d="M10.748 13.93l2.523 2.523a9.987 9.987 0 01-3.27.547c-4.258 0-7.894-2.66-9.337-6.41a1.651 1.651 0 010-1.186A10.007 10.007 0 012.839 6.02L6.07 9.252a4 4 0 004.678 4.678z" />
                  </svg>
                ) : (
                  // Eye (show)
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4" viewBox="0 0 20 20" fill="currentColor">
                    <path d="M10 12a2 2 0 100-4 2 2 0 000 4z" />
                    <path fillRule="evenodd" d="M.458 10C1.732 5.943 5.522 3 10 3s8.268 2.943 9.542 7c-1.274 4.057-5.064 7-9.542 7S1.732 14.057.458 10zM14 10a4 4 0 11-8 0 4 4 0 018 0z" clipRule="evenodd" />
                  </svg>
                )}
              </button>
            </div>
          </div>

          {/* Error message */}
          {status === 'error' && (
            <div className="flex items-start gap-2 px-3 py-2.5 rounded-lg bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800">
              <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4 text-red-500 flex-shrink-0 mt-0.5" viewBox="0 0 20 20" fill="currentColor">
                <path fillRule="evenodd" d="M18 10a8 8 0 11-16 0 8 8 0 0116 0zm-7 4a1 1 0 11-2 0 1 1 0 012 0zm-1-9a1 1 0 00-1 1v4a1 1 0 102 0V6a1 1 0 00-1-1z" clipRule="evenodd" />
              </svg>
              <p className="text-xs text-red-700 dark:text-red-400">{errorMessage}</p>
            </div>
          )}

          {/* Success message */}
          {isSuccess && (
            <div className="flex items-center gap-2 px-3 py-2.5 rounded-lg bg-emerald-50 dark:bg-emerald-900/20 border border-emerald-200 dark:border-emerald-800">
              <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4 text-emerald-500 flex-shrink-0" viewBox="0 0 20 20" fill="currentColor">
                <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clipRule="evenodd" />
              </svg>
              <p className="text-xs text-emerald-700 dark:text-emerald-400">Connection verified — loading console...</p>
            </div>
          )}

          {/* Submit button */}
          <button
            type="submit"
            disabled={isLoading || isSuccess}
            className="w-full py-2.5 px-4 rounded-lg text-sm font-medium transition-all duration-150
              bg-gradient-to-r from-cyan-500 to-indigo-600 text-white shadow-md shadow-cyan-500/20
              hover:from-cyan-400 hover:to-indigo-500 hover:shadow-lg hover:shadow-cyan-500/30
              focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:ring-offset-2 dark:focus:ring-offset-gray-900
              disabled:opacity-60 disabled:cursor-not-allowed"
          >
            {isLoading ? (
              <span className="flex items-center justify-center gap-2">
                <svg className="animate-spin h-4 w-4 text-white" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4z" />
                </svg>
                Testing connection...
              </span>
            ) : (
              'Get started'
            )}
          </button>
        </form>
      </div>
    </div>
  );
}
