// Runtime page — PO-friendly controls for conversation policy and AI runtime behavior.
// Focuses on plain language so business users can configure and verify end-to-end workflow behavior.

import React, { useEffect, useState } from 'react';
import {
  getAdminConfig,
  getRuntimeStatus,
  getStopEvents,
  saveRuntimeConfig,
  testAiConnection,
  getAvailableModels,
} from '../api/client';
import type {
  RuntimeExperienceConfig,
  RuntimeStatus,
  StopEvent,
  LifecycleTimelineEntry,
  NotificationPlatform,
  AiConnectionTestResult,
} from '../types';

const SUPPORTED_PLATFORM_OPTIONS: NotificationPlatform[] = ['discord', 'teams', 'slack', 'webex'];
const AI_PROVIDER_LABEL_BY_KEY: Record<string, string> = {
  anthropic: 'Anthropic',
  openai: 'OpenAI',
  gemini: 'Google Gemini',
};
// Model options are now fetched dynamically from the backend API based on provider and credential.

const DEFAULT_RUNTIME_CONFIG: RuntimeExperienceConfig = {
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
  },
  aiRuntime: {
    integrationMode: 'mcp',
    aiProvider: 'anthropic',
    modelName: 'claude-sonnet-4.5',
    credentialReference: '',
    systemPrompt:
      'Validate readiness, ask clarifying questions, and keep explanations business-friendly.',
    temperature: 0.2,
  },
};

interface TimelineCardProps {
  stopEvent: StopEvent;
}

/** TimelineCard renders a human-readable lifecycle list for one workflow pause/resume event. */
function TimelineCard({ stopEvent }: TimelineCardProps) {
  const lifecycleTimelineEntries = stopEvent.payload.lifecycleTimeline ?? [];
  if (lifecycleTimelineEntries.length === 0) {
    return (
      <div className="rounded-lg border border-gray-200 bg-white p-4">
        <h3 className="text-sm font-semibold text-gray-900">{stopEvent.workflowName}</h3>
        <p className="mt-2 text-sm text-gray-600">No timeline steps have been captured yet.</p>
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-4">
      <h3 className="text-sm font-semibold text-gray-900">{stopEvent.workflowName}</h3>
      <p className="mt-1 text-xs text-gray-500">{stopEvent.reason}</p>
      <ol className="mt-3 space-y-2">
        {lifecycleTimelineEntries.map((lifecycleTimelineEntry: LifecycleTimelineEntry, timelineIndex: number) => (
          <li
            key={`${lifecycleTimelineEntry.stage}-${lifecycleTimelineEntry.timestamp}-${timelineIndex}`}
            className="rounded-md border border-gray-100 bg-gray-50 px-3 py-2"
          >
            <p className="text-sm font-medium text-gray-900">{lifecycleTimelineEntry.stage}</p>
            <p className="text-xs text-gray-500">{new Date(lifecycleTimelineEntry.timestamp).toLocaleString()}</p>
            {lifecycleTimelineEntry.actorName ? (
              <p className="text-xs text-gray-600">Actor: {lifecycleTimelineEntry.actorName}</p>
            ) : null}
            {lifecycleTimelineEntry.notes ? (
              <p className="text-xs text-gray-600">{lifecycleTimelineEntry.notes}</p>
            ) : null}
          </li>
        ))}
      </ol>
    </div>
  );
}

/** Runtime page keeps runtime policy and health checks understandable for Product Owner UAT. */
export default function Runtime() {
  const [runtimeConfig, setRuntimeConfig] = useState<RuntimeExperienceConfig>(DEFAULT_RUNTIME_CONFIG);
  const [runtimeStatus, setRuntimeStatus] = useState<RuntimeStatus | null>(null);
  const [timelineStopEvents, setTimelineStopEvents] = useState<StopEvent[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(true);
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [isTestingAiConnection, setIsTestingAiConnection] = useState<boolean>(false);
  const [aiConnectionTestResult, setAiConnectionTestResult] = useState<AiConnectionTestResult | null>(null);
  // True when the backend has a stored (obfuscated) key — the input field shows empty
  // so the user can type a replacement, but saving with an empty field preserves the key.
  const [hasStoredApiKey, setHasStoredApiKey] = useState<boolean>(false);
  const configuredProviderKey = runtimeConfig.aiRuntime.aiProvider.trim().toLowerCase();
  const availableProviderKeys = Object.keys(AI_PROVIDER_LABEL_BY_KEY);
  const hasCustomProvider = Boolean(configuredProviderKey) && !availableProviderKeys.includes(configuredProviderKey);
  const providerOptionKeys = !configuredProviderKey || availableProviderKeys.includes(configuredProviderKey)
    ? availableProviderKeys
    : [configuredProviderKey, ...availableProviderKeys];
  const [availableModels, setAvailableModels] = useState<string[]>([]);
  const [isLoadingModels, setIsLoadingModels] = useState<boolean>(false);
  const [modelsErrorMessage, setModelsErrorMessage] = useState<string | null>(null);
  const configuredModelName = runtimeConfig.aiRuntime.modelName.trim();
  const modelOptionNames = configuredModelName && !availableModels.includes(configuredModelName)
    ? [configuredModelName, ...availableModels]
    : availableModels;

  async function loadRuntimePageData(): Promise<void> {
    setErrorMessage(null);
    setIsLoading(true);
    try {
      const [adminConfig, loadedRuntimeStatus, stopEvents] = await Promise.all([
        getAdminConfig(),
        getRuntimeStatus(),
        getStopEvents(),
      ]);
      const loadedRuntime = adminConfig.runtime ?? DEFAULT_RUNTIME_CONFIG;
      // When the backend returns the sentinel, the raw key is stored — show empty field
      // with a "key stored" badge so the user knows they don't need to re-enter it.
      const isKeyAlreadyStored = loadedRuntime.aiRuntime.credentialReference === '__KEY_STORED__';
      setHasStoredApiKey(isKeyAlreadyStored);
      setRuntimeConfig({
        ...loadedRuntime,
        aiRuntime: {
          ...loadedRuntime.aiRuntime,
          credentialReference: isKeyAlreadyStored ? '' : loadedRuntime.aiRuntime.credentialReference,
        },
      });
      setRuntimeStatus(loadedRuntimeStatus);
      setTimelineStopEvents(stopEvents.slice(0, 5));
    } catch (runtimeLoadError) {
      const message = runtimeLoadError instanceof Error ? runtimeLoadError.message : 'Failed to load runtime settings.';
      setErrorMessage(message);
    } finally {
      setIsLoading(false);
    }
  }

  useEffect(() => {
    loadRuntimePageData();
  }, []);

  // Fetch available models whenever the provider or credential changes — including
  // right after a page load, when the key is stored server-side and the input is blank.
  useEffect(() => {
    // When a key is stored and the field is blank, send the sentinel so the backend
    // resolves the stored key. Without this, the dropdown stays empty after a refresh.
    const credentialForModelFetch = (hasStoredApiKey && !runtimeConfig.aiRuntime.credentialReference)
      ? '__KEY_STORED__'
      : runtimeConfig.aiRuntime.credentialReference;

    // Listing models requires a provider plus some credential to authenticate the call —
    // either a freshly typed key or a previously stored one referenced via the sentinel.
    const canFetchModels = Boolean(runtimeConfig.aiRuntime.aiProvider) && Boolean(credentialForModelFetch);
    if (!canFetchModels) {
      setAvailableModels([]);
      setModelsErrorMessage(null);
      return;
    }

    // Guard against a slow earlier request overwriting a newer one after the inputs change.
    let isCurrentRequest = true;
    setIsLoadingModels(true);
    setModelsErrorMessage(null);
    getAvailableModels(runtimeConfig.aiRuntime.aiProvider, credentialForModelFetch)
      .then((result) => {
        if (!isCurrentRequest) {
          return;
        }
        setAvailableModels(result.models);
        setModelsErrorMessage(result.errorMessage);
      })
      .finally(() => {
        if (isCurrentRequest) {
          setIsLoadingModels(false);
        }
      });
    return () => {
      isCurrentRequest = false;
    };
  }, [runtimeConfig.aiRuntime.aiProvider, runtimeConfig.aiRuntime.credentialReference, hasStoredApiKey]);

  const handleRuntimeFieldChange = (
    fieldName: keyof RuntimeExperienceConfig['aiRuntime'],
    fieldValue: string | number,
  ): void => {
    setRuntimeConfig((previousConfig) => ({
      ...previousConfig,
      aiRuntime: {
        ...previousConfig.aiRuntime,
        [fieldName]: fieldValue,
      },
    }));
    setSuccessMessage(null);
  };

  const handleRuntimeProviderChange = (selectedProviderKey: string): void => {
    const normalizedProviderKey = selectedProviderKey.trim().toLowerCase();
    setRuntimeConfig((previousConfig) => ({
      ...previousConfig,
      aiRuntime: {
        ...previousConfig.aiRuntime,
        aiProvider: normalizedProviderKey,
        modelName: '', // Clear model selection when provider changes
      },
    }));
    setAvailableModels([]);
    setModelsErrorMessage(null);
    setSuccessMessage(null);
  };

  const handleConversationFieldChange = (
    fieldName: keyof RuntimeExperienceConfig['conversationPolicy'],
    fieldValue: string | number | boolean,
  ): void => {
    setRuntimeConfig((previousConfig) => ({
      ...previousConfig,
      conversationPolicy: {
        ...previousConfig.conversationPolicy,
        [fieldName]: fieldValue,
      },
    }));
    setSuccessMessage(null);
  };

  /** Tests the AI connection using the current (possibly unsaved) form values. */
  const handleTestAiConnection = async (): Promise<void> => {
    setIsTestingAiConnection(true);
    setAiConnectionTestResult(null);
    // When a key is stored and the field is blank, send the sentinel so the backend
    // loads the stored key rather than failing with "no API key found".
    const credentialForTest = (hasStoredApiKey && !runtimeConfig.aiRuntime.credentialReference)
      ? '__KEY_STORED__'
      : runtimeConfig.aiRuntime.credentialReference;
    try {
      const testResult = await testAiConnection(
        runtimeConfig.aiRuntime.aiProvider,
        runtimeConfig.aiRuntime.modelName,
        credentialForTest,
      );
      setAiConnectionTestResult(testResult);
    } catch (testError) {
      setAiConnectionTestResult({
        isReachable: false,
        isModelMatch: false,
        configuredModel: runtimeConfig.aiRuntime.modelName,
        actualModelUsed: null,
        statusMessage: testError instanceof Error ? testError.message : 'Connection test failed.',
      });
    } finally {
      setIsTestingAiConnection(false);
    }
  };

  const handleSaveRuntimeConfig = async (event: React.FormEvent): Promise<void> => {
    event.preventDefault();
    setIsSaving(true);
    setErrorMessage(null);
    setSuccessMessage(null);
    try {
      // When a key is stored and the user hasn't typed a replacement, send the sentinel
      // so the backend preserves the stored key instead of clearing it.
      const credentialToSave = (hasStoredApiKey && !runtimeConfig.aiRuntime.credentialReference)
        ? '__KEY_STORED__'
        : runtimeConfig.aiRuntime.credentialReference;
      const configToSave: typeof runtimeConfig = {
        ...runtimeConfig,
        aiRuntime: { ...runtimeConfig.aiRuntime, credentialReference: credentialToSave },
      };
      const savedRuntimeConfig = await saveRuntimeConfig(configToSave);
      // After save, re-apply the sentinel detection in case the backend stored a new raw key.
      const isKeyNowStored = savedRuntimeConfig.aiRuntime?.credentialReference === '__KEY_STORED__';
      setHasStoredApiKey(isKeyNowStored);
      setRuntimeConfig({
        ...savedRuntimeConfig,
        aiRuntime: {
          ...savedRuntimeConfig.aiRuntime,
          credentialReference: isKeyNowStored ? '' : (savedRuntimeConfig.aiRuntime?.credentialReference ?? ''),
        },
      });
      const refreshedRuntimeStatus = await getRuntimeStatus();
      setRuntimeStatus(refreshedRuntimeStatus);
      setSuccessMessage('Runtime settings saved successfully.');
    } catch (runtimeSaveError) {
      const message = runtimeSaveError instanceof Error ? runtimeSaveError.message : 'Failed to save runtime settings.';
      setErrorMessage(message);
    } finally {
      setIsSaving(false);
    }
  };

  if (isLoading) {
    return <p className="text-sm text-gray-600">Loading runtime settings...</p>;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Runtime</h1>
        <p className="text-sm text-gray-600">
          Configure how the workflow asks clarifying questions and verifies runtime readiness.
        </p>
      </div>

      {runtimeStatus ? (
        <div className="rounded-lg border border-blue-200 bg-blue-50 p-4">
          <p className="text-sm font-semibold text-blue-900">Runtime Readiness</p>
          <p className="mt-1 text-sm text-blue-800">{runtimeStatus.statusMessage}</p>
          <p className="mt-2 text-xs text-blue-700">
            Integration mode: {runtimeStatus.integrationMode.toUpperCase()} · Primary channel:{' '}
            {runtimeStatus.primaryChannelPlatform}
          </p>
        </div>
      ) : null}

      {errorMessage ? (
        <div className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{errorMessage}</div>
      ) : null}
      {successMessage ? (
        <div className="rounded-md border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-800">
          {successMessage}
        </div>
      ) : null}

      <form onSubmit={handleSaveRuntimeConfig} className="space-y-6 rounded-lg border border-gray-200 bg-white p-5">
        <section className="space-y-4">
          <h2 className="text-base font-semibold text-gray-900">Conversation Policy</h2>
          <p className="text-sm text-gray-600">
            These settings control how long the workflow waits for a Product Owner response and when escalation occurs.
          </p>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="primary-channel-platform">
                Primary channel
              </label>
              <select
                id="primary-channel-platform"
                value={runtimeConfig.conversationPolicy.primaryChannelPlatform}
                onChange={(event) =>
                  handleConversationFieldChange('primaryChannelPlatform', event.target.value as NotificationPlatform)
                }
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving}
              >
                {SUPPORTED_PLATFORM_OPTIONS.map((platformOption) => (
                  <option key={platformOption} value={platformOption}>
                    {platformOption}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="response-sla-minutes">
                Wait for response (minutes)
              </label>
              <input
                id="response-sla-minutes"
                type="number"
                min={1}
                max={10080}
                value={runtimeConfig.conversationPolicy.responseSlaMinutes}
                onChange={(event) => handleConversationFieldChange('responseSlaMinutes', Number(event.target.value))}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving}
              />
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="escalation-sla-minutes">
                Wait after escalation (minutes)
              </label>
              <input
                id="escalation-sla-minutes"
                type="number"
                min={1}
                max={10080}
                value={runtimeConfig.conversationPolicy.escalationSlaMinutes}
                onChange={(event) => handleConversationFieldChange('escalationSlaMinutes', Number(event.target.value))}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving}
              />
            </div>
            <div className="space-y-2 pt-6">
              <label className="flex items-center gap-2 text-sm text-gray-700">
                <input
                  type="checkbox"
                  checked={runtimeConfig.conversationPolicy.isAutoRejectEnabled}
                  onChange={(event) => handleConversationFieldChange('isAutoRejectEnabled', event.target.checked)}
                  disabled={isSaving}
                />
                Auto-reject if still unresolved after escalation
              </label>
              <label className="flex items-center gap-2 text-sm text-gray-700">
                <input
                  type="checkbox"
                  checked={runtimeConfig.conversationPolicy.isReopenAllowed}
                  onChange={(event) => handleConversationFieldChange('isReopenAllowed', event.target.checked)}
                  disabled={isSaving}
                />
                Allow ticket reopen after rejection
              </label>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="multi-response-policy">
                Multi-channel response policy
              </label>
              <select
                id="multi-response-policy"
                value={runtimeConfig.conversationPolicy.multiResponsePolicy}
                onChange={(event) => handleConversationFieldChange('multiResponsePolicy', event.target.value)}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving}
              >
                <option value="first_response_wins">First response wins</option>
                <option value="latest_response_wins">Latest response wins</option>
                <option value="primary_channel_only">Primary channel only</option>
              </select>
            </div>
            <div className="md:col-span-2">
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="plain-language-guidance">
                Plain-language guidance
              </label>
              <textarea
                id="plain-language-guidance"
                rows={3}
                value={runtimeConfig.conversationPolicy.plainLanguageGuidance}
                onChange={(event) => handleConversationFieldChange('plainLanguageGuidance', event.target.value)}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving}
              />
            </div>
          </div>
        </section>

        <section className="space-y-4">
          <h2 className="text-base font-semibold text-gray-900">AI Runtime</h2>
          <p className="text-sm text-gray-600">
            These settings control which runtime mode and model are used when AI processes workflow clarifications.
          </p>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="runtime-integration-mode">
                Integration mode
              </label>
              <select
                id="runtime-integration-mode"
                value={runtimeConfig.aiRuntime.integrationMode}
                onChange={(event) => handleRuntimeFieldChange('integrationMode', event.target.value as 'mcp' | 'rest')}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving}
              >
                <option value="mcp">MCP (recommended)</option>
                <option value="rest">REST</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="runtime-ai-provider">
                AI provider
              </label>
              <select
                id="runtime-ai-provider"
                value={runtimeConfig.aiRuntime.aiProvider}
                onChange={(event) => handleRuntimeProviderChange(event.target.value)}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving}
              >
                {providerOptionKeys.map((providerOptionKey) => (
                  <option key={providerOptionKey} value={providerOptionKey}>
                    {AI_PROVIDER_LABEL_BY_KEY[providerOptionKey] ??
                      (hasCustomProvider ? `Current value (${providerOptionKey})` : providerOptionKey)}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="runtime-model-name">
                Model name
              </label>
              <select
                id="runtime-model-name"
                value={runtimeConfig.aiRuntime.modelName}
                onChange={(event) => handleRuntimeFieldChange('modelName', event.target.value)}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving || isLoadingModels}
              >
                {isLoadingModels ? (
                  <option>Loading models...</option>
                ) : modelOptionNames.length === 0 ? (
                  <option>No models available</option>
                ) : (
                  modelOptionNames.map((modelOptionName) => (
                    <option key={modelOptionName} value={modelOptionName}>
                      {modelOptionName}
                    </option>
                  ))
                )}
              </select>
              {modelsErrorMessage && (
                <p className="mt-1 text-xs text-red-600" role="alert">
                  Could not load models: {modelsErrorMessage}
                </p>
              )}
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="runtime-credential-reference">
                API Token
              </label>
              {hasStoredApiKey && (
                <div className="mb-2 flex items-center gap-2">
                  <span className="inline-flex items-center gap-1 rounded-full bg-green-100 px-2.5 py-0.5 text-xs font-medium text-green-800">
                    🔑 Key stored
                  </span>
                  <button
                    type="button"
                    onClick={() => { setHasStoredApiKey(false); handleRuntimeFieldChange('credentialReference', ''); }}
                    className="text-xs text-red-600 hover:underline"
                    disabled={isSaving}
                  >
                    Remove stored key
                  </button>
                </div>
              )}
              <input
                id="runtime-credential-reference"
                type="password"
                value={runtimeConfig.aiRuntime.credentialReference}
                onChange={(event) => { handleRuntimeFieldChange('credentialReference', event.target.value); }}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving}
                placeholder={hasStoredApiKey ? 'Type a new key to replace the stored one' : 'Paste your API key here'}
                autoComplete="off"
              />
            </div>
            <div>
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="runtime-temperature">
                Temperature
              </label>
              <input
                id="runtime-temperature"
                type="number"
                min={0}
                max={1}
                step={0.1}
                value={runtimeConfig.aiRuntime.temperature}
                onChange={(event) => handleRuntimeFieldChange('temperature', Number(event.target.value))}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving}
              />
            </div>
            <div className="md:col-span-2">
              <label className="mb-1 block text-sm font-medium text-gray-700" htmlFor="runtime-system-prompt">
                System prompt
              </label>
              <textarea
                id="runtime-system-prompt"
                rows={3}
                value={runtimeConfig.aiRuntime.systemPrompt}
                onChange={(event) => handleRuntimeFieldChange('systemPrompt', event.target.value)}
                className="w-full rounded-md border border-gray-300 px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                disabled={isSaving}
              />
            </div>

            {/* AI Connection Test — tests the current form values without requiring a save first */}
            <div className="md:col-span-2">
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={handleTestAiConnection}
                  disabled={isTestingAiConnection || isSaving || (!hasStoredApiKey && !runtimeConfig.aiRuntime.credentialReference)}
                  className="rounded-md border border-blue-300 bg-blue-50 px-4 py-2 text-sm font-medium text-blue-700 hover:bg-blue-100 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {isTestingAiConnection ? 'Testing connection…' : 'Test AI Connection'}
                </button>
                {!hasStoredApiKey && !runtimeConfig.aiRuntime.credentialReference && (
                  <span className="text-xs text-gray-500">Enter or save an API Token above to enable this test.</span>
                )}
              </div>
              {aiConnectionTestResult && (
                <div
                  className={`mt-3 rounded-md border px-4 py-3 text-sm ${
                    aiConnectionTestResult.isReachable && aiConnectionTestResult.isModelMatch
                      ? 'border-green-200 bg-green-50 text-green-800'
                      : aiConnectionTestResult.isReachable && !aiConnectionTestResult.isModelMatch
                        ? 'border-yellow-200 bg-yellow-50 text-yellow-800'
                        : 'border-red-200 bg-red-50 text-red-800'
                  }`}
                >
                  {aiConnectionTestResult.isReachable && aiConnectionTestResult.isModelMatch ? (
                    <p>
                      <span className="font-semibold">✅ Connected</span> — model confirmed:{' '}
                      <span className="font-mono">{aiConnectionTestResult.actualModelUsed}</span>
                    </p>
                  ) : aiConnectionTestResult.isReachable && !aiConnectionTestResult.isModelMatch ? (
                    <>
                      <p className="font-semibold">⚠️ Connected but wrong model</p>
                      <p className="mt-1">
                        Requested: <span className="font-mono">{aiConnectionTestResult.configuredModel}</span>
                        {' · '}
                        Provider used:{' '}
                        <span className="font-mono">
                          {aiConnectionTestResult.actualModelUsed ?? 'unknown'}
                        </span>
                      </p>
                    </>
                  ) : (
                    <p>
                      <span className="font-semibold">❌ Connection failed</span> —{' '}
                      {aiConnectionTestResult.statusMessage}
                    </p>
                  )}
                </div>
              )}
            </div>
          </div>
        </section>

        <div className="flex items-center gap-3">
          <button
            type="submit"
            disabled={isSaving}
            className="rounded-md bg-blue-600 px-5 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {isSaving ? 'Saving...' : 'Save Runtime Settings'}
          </button>
          <button
            type="button"
            disabled={isSaving}
            onClick={() => loadRuntimePageData()}
            className="rounded-md border border-gray-300 bg-white px-5 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 disabled:opacity-50"
          >
            Refresh
          </button>
        </div>
      </form>

      <section className="space-y-3">
        <h2 className="text-base font-semibold text-gray-900">Recent Lifecycle Timeline</h2>
        <p className="text-sm text-gray-600">
          This view helps Product Owners see exactly how clarification conversations progressed.
        </p>
        <div className="space-y-3">
          {timelineStopEvents.length > 0 ? (
            timelineStopEvents.map((timelineStopEvent) => (
              <TimelineCard key={timelineStopEvent.id} stopEvent={timelineStopEvent} />
            ))
          ) : (
            <p className="text-sm text-gray-500">No workflow stop events found yet.</p>
          )}
        </div>
      </section>
    </div>
  );
}
