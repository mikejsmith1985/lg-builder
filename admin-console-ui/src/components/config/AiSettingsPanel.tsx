// AiSettingsPanel — the LLM/AI runtime settings, extracted as a self-contained panel so the
// same control surface can appear on BOTH the Config page and the Runtime page.
//
// The panel is the single editor for `config.runtime.ai_runtime` (provider, model, API key,
// integration mode, system prompt, temperature). It loads and saves itself: on save it does a
// read-modify-write against the live config (fetch current runtime, replace ONLY ai_runtime,
// preserve conversationPolicy) so the two surfaces can never clobber each other's section.
//
// The hard-won API-key entry flow is preserved verbatim: the server returns the sentinel
// `__KEY_STORED__` when a key is already saved, the field stays blank until the operator types a
// replacement, and the raw key is never displayed back.

import React, { useEffect, useState } from 'react';
import {
  getAdminConfig,
  saveRuntimeConfig,
  testAiConnection,
  getAvailableModels,
} from '../../api/client';
import type {
  RuntimeExperienceConfig,
  AIRuntimeConfig,
  AiConnectionTestResult,
} from '../../types';
import { InfoTip } from '../Tooltip';

// The sentinel the server echoes back in place of a stored credential so the raw key is never
// returned to the browser. Sending it (or an empty field) on save means "keep the existing key".
const STORED_KEY_SENTINEL = '__KEY_STORED__';

const AI_PROVIDER_LABEL_BY_KEY: Record<string, string> = {
  anthropic: 'Anthropic',
  openai: 'OpenAI',
  gemini: 'Google Gemini',
};

const DEFAULT_AI_RUNTIME: AIRuntimeConfig = {
  integrationMode: 'mcp',
  aiProvider: 'anthropic',
  modelName: 'claude-sonnet-4.5',
  credentialReference: '',
  systemPrompt:
    'Validate readiness, ask clarifying questions, and keep explanations business-friendly.',
  temperature: 0.2,
};

// Fallback used only when the server has no runtime stored yet (fresh install). The conversation
// policy here is preserved as-is on the read-modify-write save; the AI section is always replaced.
const DEFAULT_RUNTIME_FALLBACK: RuntimeExperienceConfig = {
  isEnabled: true,
  conversationPolicy: {
    primaryChannelPlatform: 'discord',
    responseSlaMinutes: 60,
    escalationSlaMinutes: 240,
    isAutoRejectEnabled: true,
    isReopenAllowed: true,
    multiResponsePolicy: 'first_response_wins',
    plainLanguageGuidance:
      'Ask one clear question at a time in plain language and wait for the Product Owner response.',
    simHitlEnabled: false,
    simHitlWebhookUrl: '',
    simHitlTestbotResponds: true,
    simHitlBossbotResponds: false,
    escalationChannelWebhookUrl: '',
  },
  aiRuntime: DEFAULT_AI_RUNTIME,
  devModeEnabled: false,
};

// ── Local dark-styled form controls (kept local to match the existing per-page pattern) ───────

interface DarkInputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  id: string;
}

function DarkInput({ className, ...props }: DarkInputProps) {
  return (
    <input
      {...props}
      className={`w-full px-3 py-2 rounded-lg text-sm
        bg-white border border-gray-300 text-gray-900 placeholder-gray-400
        dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500
        focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
        disabled:opacity-50 ${className ?? ''}`}
    />
  );
}

interface DarkSelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {}

function DarkSelect({ className, children, ...props }: DarkSelectProps) {
  return (
    <select
      {...props}
      className={`w-full px-3 py-2 rounded-lg text-sm appearance-none
        bg-white border border-gray-300 text-gray-900
        dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100
        focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
        disabled:opacity-50 ${className ?? ''}`}
    >
      {children}
    </select>
  );
}

interface DarkTextareaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {}

function DarkTextarea({ className, ...props }: DarkTextareaProps) {
  return (
    <textarea
      {...props}
      className={`w-full px-3 py-2 rounded-lg text-sm
        bg-white border border-gray-300 text-gray-900 placeholder-gray-400
        dark:bg-gray-800 dark:border-gray-700 dark:text-gray-100 dark:placeholder-gray-500
        focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-cyan-500
        disabled:opacity-50 ${className ?? ''}`}
    />
  );
}

// ── Panel ─────────────────────────────────────────────────────────────────────────────────────

interface AiSettingsPanelProps {
  /** Optional callback fired after a successful save (e.g. so a parent can refresh its view). */
  onSaved?: (savedConfig: RuntimeExperienceConfig) => void;
}

/**
 * The shared AI/LLM settings editor. Self-loading and self-saving so it can be dropped onto any
 * page without prop plumbing; saves are read-modify-write so they never overwrite the conversation
 * policy that lives in the same `runtime` record.
 */
export default function AiSettingsPanel({ onSaved }: AiSettingsPanelProps) {
  const [aiRuntime, setAiRuntime] = useState<AIRuntimeConfig>(DEFAULT_AI_RUNTIME);
  const [hasStoredApiKey, setHasStoredApiKey] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [isTestingAiConnection, setIsTestingAiConnection] = useState<boolean>(false);
  const [aiConnectionTestResult, setAiConnectionTestResult] = useState<AiConnectionTestResult | null>(null);

  const [availableModels, setAvailableModels] = useState<string[]>([]);
  const [isLoadingModels, setIsLoadingModels] = useState<boolean>(false);
  const [modelsErrorMessage, setModelsErrorMessage] = useState<string | null>(null);

  const configuredProviderKey = aiRuntime.aiProvider.trim().toLowerCase();
  const availableProviderKeys = Object.keys(AI_PROVIDER_LABEL_BY_KEY);
  const hasCustomProvider = Boolean(configuredProviderKey) && !availableProviderKeys.includes(configuredProviderKey);
  const providerOptionKeys = !configuredProviderKey || availableProviderKeys.includes(configuredProviderKey)
    ? availableProviderKeys
    : [configuredProviderKey, ...availableProviderKeys];

  const configuredModelName = aiRuntime.modelName.trim();
  const modelOptionNames = configuredModelName && !availableModels.includes(configuredModelName)
    ? [configuredModelName, ...availableModels]
    : availableModels;

  async function loadAiSettings(): Promise<void> {
    setErrorMessage(null);
    setIsLoading(true);
    try {
      const adminConfig = await getAdminConfig();
      const loadedRuntime = adminConfig.runtime ?? DEFAULT_RUNTIME_FALLBACK;
      const isKeyAlreadyStored = loadedRuntime.aiRuntime.credentialReference === STORED_KEY_SENTINEL;
      setHasStoredApiKey(isKeyAlreadyStored);
      setAiRuntime({
        ...loadedRuntime.aiRuntime,
        // Blank the field when a key is stored: the operator only types here to REPLACE it.
        credentialReference: isKeyAlreadyStored ? '' : loadedRuntime.aiRuntime.credentialReference,
      });
    } catch (loadError) {
      const message = loadError instanceof Error ? loadError.message : 'Failed to load AI settings.';
      setErrorMessage(message);
    } finally {
      setIsLoading(false);
    }
  }

  useEffect(() => {
    loadAiSettings();
  }, []);

  // Populate the model dropdown live from the provider whenever the provider or credential changes.
  // A stored key (blank field) is represented to the API by the sentinel so models still load.
  useEffect(() => {
    const credentialForModelFetch = (hasStoredApiKey && !aiRuntime.credentialReference)
      ? STORED_KEY_SENTINEL
      : aiRuntime.credentialReference;

    const canFetchModels = Boolean(aiRuntime.aiProvider) && Boolean(credentialForModelFetch);
    if (!canFetchModels) {
      setAvailableModels([]);
      setModelsErrorMessage(null);
      return;
    }

    let isCurrentRequest = true;
    setIsLoadingModels(true);
    setModelsErrorMessage(null);
    getAvailableModels(aiRuntime.aiProvider, credentialForModelFetch)
      .then((result) => {
        if (!isCurrentRequest) return;
        setAvailableModels(result.models);
        setModelsErrorMessage(result.errorMessage);
      })
      .finally(() => {
        if (isCurrentRequest) setIsLoadingModels(false);
      });
    return () => { isCurrentRequest = false; };
  }, [aiRuntime.aiProvider, aiRuntime.credentialReference, hasStoredApiKey]);

  const handleFieldChange = (
    fieldName: keyof AIRuntimeConfig,
    fieldValue: string | number,
  ): void => {
    setAiRuntime((prev) => ({ ...prev, [fieldName]: fieldValue }));
    setSuccessMessage(null);
  };

  const handleProviderChange = (selectedProviderKey: string): void => {
    const normalizedProviderKey = selectedProviderKey.trim().toLowerCase();
    setAiRuntime((prev) => ({ ...prev, aiProvider: normalizedProviderKey, modelName: '' }));
    setAvailableModels([]);
    setModelsErrorMessage(null);
    setSuccessMessage(null);
  };

  const handleTestAiConnection = async (): Promise<void> => {
    setIsTestingAiConnection(true);
    setAiConnectionTestResult(null);
    const credentialForTest = (hasStoredApiKey && !aiRuntime.credentialReference)
      ? STORED_KEY_SENTINEL
      : aiRuntime.credentialReference;
    try {
      const testResult = await testAiConnection(
        aiRuntime.aiProvider,
        aiRuntime.modelName,
        credentialForTest,
      );
      setAiConnectionTestResult(testResult);
    } catch (testError) {
      setAiConnectionTestResult({
        isReachable: false,
        isModelMatch: false,
        configuredModel: aiRuntime.modelName,
        actualModelUsed: null,
        statusMessage: testError instanceof Error ? testError.message : 'Connection test failed.',
      });
    } finally {
      setIsTestingAiConnection(false);
    }
  };

  const handleSaveAiSettings = async (event: React.FormEvent): Promise<void> => {
    event.preventDefault();
    setIsSaving(true);
    setErrorMessage(null);
    setSuccessMessage(null);
    try {
      const credentialToSave = (hasStoredApiKey && !aiRuntime.credentialReference)
        ? STORED_KEY_SENTINEL
        : aiRuntime.credentialReference;
      // Read-modify-write: pull the CURRENT runtime so the conversation policy (owned by the
      // Runtime page) is preserved exactly, and replace only the AI section.
      const currentConfig = await getAdminConfig();
      const baseRuntime = currentConfig.runtime ?? DEFAULT_RUNTIME_FALLBACK;
      const configToSave: RuntimeExperienceConfig = {
        ...baseRuntime,
        aiRuntime: { ...aiRuntime, credentialReference: credentialToSave },
      };
      const savedRuntimeConfig = await saveRuntimeConfig(configToSave);
      const isKeyNowStored = savedRuntimeConfig.aiRuntime?.credentialReference === STORED_KEY_SENTINEL;
      setHasStoredApiKey(isKeyNowStored);
      setAiRuntime({
        ...savedRuntimeConfig.aiRuntime,
        credentialReference: isKeyNowStored ? '' : (savedRuntimeConfig.aiRuntime?.credentialReference ?? ''),
      });
      setSuccessMessage('AI settings saved successfully.');
      onSaved?.(savedRuntimeConfig);
    } catch (saveError) {
      const message = saveError instanceof Error ? saveError.message : 'Failed to save AI settings.';
      setErrorMessage(message);
    } finally {
      setIsSaving(false);
    }
  };

  if (isLoading) {
    return (
      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-5 shadow-lg shadow-black/20">
        <div className="h-5 w-40 bg-gray-200 dark:bg-gray-800 rounded animate-pulse" />
        <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="h-10 bg-gray-100 dark:bg-gray-800 rounded-lg animate-pulse" />
          ))}
        </div>
      </div>
    );
  }

  return (
    <form onSubmit={handleSaveAiSettings} className="space-y-4">
      {errorMessage && (
        <div className="rounded-xl border border-rose-400/30 bg-rose-400/5 px-4 py-3 text-sm text-rose-400">
          {errorMessage}
        </div>
      )}
      {successMessage && (
        <div className="rounded-xl border border-emerald-400/30 bg-emerald-400/5 px-4 py-3 text-sm text-emerald-400">
          {successMessage}
        </div>
      )}

      <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-5 shadow-lg shadow-black/20">
        <div className="mb-4">
          <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
            AI Runtime
            <InfoTip tip="This section controls which AI brain the system uses and how to talk to it. Think of it like choosing a calculator and its settings." />
          </h2>
          <p className="text-xs text-gray-500 mt-1">
            Controls which runtime mode and model are used when AI processes workflow clarifications.
            These settings are shared across the Config and Runtime pages.
          </p>
        </div>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div>
            <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="runtime-integration-mode">
              Integration mode
              <InfoTip tip="MCP is the newer, recommended way to connect. REST is the older but still reliable method. Unless you have a reason, use MCP." />
            </label>
            <DarkSelect
              id="runtime-integration-mode"
              value={aiRuntime.integrationMode}
              onChange={(e) => handleFieldChange('integrationMode', e.target.value as 'mcp' | 'rest')}
              disabled={isSaving}
            >
              <option value="mcp">MCP (recommended)</option>
              <option value="rest">REST</option>
            </DarkSelect>
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="runtime-ai-provider">
              AI provider
              <InfoTip tip="Which company makes the AI brain. Anthropic makes Claude, OpenAI makes ChatGPT, Google makes Gemini." />
            </label>
            <DarkSelect
              id="runtime-ai-provider"
              aria-label="AI provider"
              value={aiRuntime.aiProvider}
              onChange={(e) => handleProviderChange(e.target.value)}
              disabled={isSaving}
            >
              {providerOptionKeys.map((key) => (
                <option key={key} value={key}>
                  {AI_PROVIDER_LABEL_BY_KEY[key] ??
                    (hasCustomProvider ? `Current value (${key})` : key)}
                </option>
              ))}
            </DarkSelect>
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="runtime-model-name">
              Model name
              <InfoTip tip="Which specific AI version to use. More powerful models cost more but give better answers. When in doubt, use the default." />
            </label>
            <DarkSelect
              id="runtime-model-name"
              value={aiRuntime.modelName}
              onChange={(e) => handleFieldChange('modelName', e.target.value)}
              disabled={isSaving || isLoadingModels}
            >
              {isLoadingModels ? (
                <option>Loading models...</option>
              ) : modelOptionNames.length === 0 ? (
                <option>No models available</option>
              ) : (
                modelOptionNames.map((name) => (
                  <option key={name} value={name}>{name}</option>
                ))
              )}
            </DarkSelect>
            {modelsErrorMessage && (
              <p className="mt-1 text-xs text-rose-400" role="alert">
                Could not load models: {modelsErrorMessage}
              </p>
            )}
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="runtime-credential-reference">
              API Token
              <InfoTip tip="A secret password that lets our system talk to the AI provider. Keep it safe — never share it publicly." />
            </label>
            {hasStoredApiKey && (
              <div className="mb-2 flex items-center gap-2">
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-400/10 border border-emerald-400/30 px-2.5 py-0.5 text-xs font-medium text-emerald-400">
                  Key stored
                </span>
                <button
                  type="button"
                  onClick={() => { setHasStoredApiKey(false); handleFieldChange('credentialReference', ''); }}
                  className="text-xs text-rose-400 hover:underline"
                  disabled={isSaving}
                >
                  Remove stored key
                </button>
              </div>
            )}
            <DarkInput
              id="runtime-credential-reference"
              aria-label="API Token"
              type="password"
              value={aiRuntime.credentialReference}
              onChange={(e) => { handleFieldChange('credentialReference', e.target.value); }}
              disabled={isSaving}
              placeholder={hasStoredApiKey ? 'Type a new key to replace the stored one' : 'Paste your API key here'}
              autoComplete="off"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="runtime-temperature">
              Temperature
              <InfoTip tip="How creative the AI is allowed to be. 0 = very precise and predictable. 1 = more creative but less consistent. Use 0.2 for business tasks." />
            </label>
            <DarkInput
              id="runtime-temperature"
              type="number"
              min={0}
              max={1}
              step={0.1}
              value={aiRuntime.temperature}
              onChange={(e) => handleFieldChange('temperature', Number(e.target.value))}
              disabled={isSaving}
            />
          </div>
          <div className="md:col-span-2">
            <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="runtime-system-prompt">
              System prompt
              <InfoTip tip="Hidden instructions you give to the AI before every conversation. This shapes its personality and how it talks to users." />
            </label>
            <DarkTextarea
              id="runtime-system-prompt"
              rows={3}
              value={aiRuntime.systemPrompt}
              onChange={(e) => handleFieldChange('systemPrompt', e.target.value)}
              disabled={isSaving}
            />
          </div>

          {/* AI Connection Test */}
          <div className="md:col-span-2">
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                onClick={handleTestAiConnection}
                disabled={isTestingAiConnection || isSaving || (!hasStoredApiKey && !aiRuntime.credentialReference)}
                className="bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-200 px-4 py-2 rounded-lg text-sm font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {isTestingAiConnection ? 'Testing connection...' : 'Test AI Connection'}
              </button>
              {!hasStoredApiKey && !aiRuntime.credentialReference && (
                <span className="text-xs text-gray-500">Enter or save an API Token above to enable this test.</span>
              )}
            </div>
            {aiConnectionTestResult && (
              <div
                className={`mt-3 rounded-xl border px-4 py-3 text-sm ${
                  aiConnectionTestResult.isReachable && aiConnectionTestResult.isModelMatch
                    ? 'border-emerald-400/30 bg-emerald-400/5 text-emerald-300'
                    : aiConnectionTestResult.isReachable && !aiConnectionTestResult.isModelMatch
                      ? 'border-amber-400/30 bg-amber-400/5 text-amber-300'
                      : 'border-rose-400/30 bg-rose-400/5 text-rose-300'
                }`}
              >
                {aiConnectionTestResult.isReachable && aiConnectionTestResult.isModelMatch ? (
                  <p>
                    <span className="font-semibold">Connected</span> — model confirmed:{' '}
                    <span className="font-mono text-xs">{aiConnectionTestResult.actualModelUsed}</span>
                  </p>
                ) : aiConnectionTestResult.isReachable && !aiConnectionTestResult.isModelMatch ? (
                  <>
                    <p className="font-semibold">Connected but wrong model</p>
                    <p className="mt-1 text-xs">
                      Requested: <span className="font-mono">{aiConnectionTestResult.configuredModel}</span>
                      {' · '}
                      Provider used: <span className="font-mono">{aiConnectionTestResult.actualModelUsed ?? 'unknown'}</span>
                    </p>
                  </>
                ) : (
                  <p>
                    <span className="font-semibold">Connection failed</span> —{' '}
                    {aiConnectionTestResult.statusMessage}
                  </p>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <button
          type="submit"
          disabled={isSaving}
          className="bg-cyan-500 hover:bg-cyan-400 text-gray-950 font-semibold px-5 py-2 rounded-lg text-sm transition-all duration-150 disabled:opacity-50"
        >
          {isSaving ? 'Saving...' : 'Save AI Settings'}
        </button>
        <button
          type="button"
          disabled={isSaving}
          onClick={() => loadAiSettings()}
          className="bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-200 px-5 py-2 rounded-lg text-sm font-medium transition-colors disabled:opacity-50"
        >
          Refresh
        </button>
      </div>
    </form>
  );
}
