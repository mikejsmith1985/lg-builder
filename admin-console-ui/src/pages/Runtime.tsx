// Runtime page — PO-friendly controls for conversation policy and AI runtime behavior.
// Focuses on plain language so business users can configure and verify end-to-end workflow behavior.

import React, { useEffect, useState } from 'react';
import { ArchitectureInfo } from '../components/ArchitectureInfo';
import {
  getAdminConfig,
  getRuntimeStatus,
  getStopEvents,
  saveRuntimeConfig,
  testAiConnection,
  getAvailableModels,
  getLangfuseConfig,
  saveLangfuseConfig,
  testLangfuseConnection,
} from '../api/client';
import type {
  RuntimeExperienceConfig,
  RuntimeStatus,
  StopEvent,
  LifecycleTimelineEntry,
  NotificationPlatform,
  AiConnectionTestResult,
  LangfuseConfig,
} from '../types';
import { InfoTip } from '../components/Tooltip';

const SUPPORTED_PLATFORM_OPTIONS: NotificationPlatform[] = ['discord', 'teams', 'slack', 'webex'];
const AI_PROVIDER_LABEL_BY_KEY: Record<string, string> = {
  anthropic: 'Anthropic',
  openai: 'OpenAI',
  gemini: 'Google Gemini',
};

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
    simHitlEnabled: false,
    simHitlWebhookUrl: '',
    escalationChannelWebhookUrl:
      'https://discord.com/api/webhooks/1510780635143213097/_Z3G4cY_PDHiFDdUy2O6cY1RZlfWxojgOxfmoOE-nQxxo1lJVz8x9gXJFgZPOT0V1Db3',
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

// ── Shared form field components ─────────────────────────────────────────────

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

/** CSS-only Tailwind toggle switch */
interface ToggleSwitchProps {
  id: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  disabled?: boolean;
  label: string;
  tip?: string;
}

function ToggleSwitch({ id, checked, onChange, disabled, label, tip }: ToggleSwitchProps) {
  return (
    <label htmlFor={id} className="flex items-center gap-3 cursor-pointer group">
      <div className="relative">
        <input
          id={id}
          type="checkbox"
          className="sr-only"
          checked={checked}
          onChange={(e) => onChange(e.target.checked)}
          disabled={disabled}
        />
        <div
          className={`w-10 h-5 rounded-full transition-colors duration-200 ${
            checked ? 'bg-cyan-500' : 'bg-gray-700'
          } ${disabled ? 'opacity-50' : ''}`}
        />
        <div
          className={`absolute top-0.5 left-0.5 w-4 h-4 bg-white rounded-full shadow transition-transform duration-200 ${
            checked ? 'translate-x-5' : 'translate-x-0'
          }`}
        />
      </div>
      <span className="text-sm text-gray-300 group-hover:text-gray-100 transition-colors">
        {label}
        {tip && <InfoTip tip={tip} />}
      </span>
    </label>
  );
}

// ── Timeline card ────────────────────────────────────────────────────────────

interface TimelineCardProps {
  stopEvent: StopEvent;
}

function TimelineCard({ stopEvent }: TimelineCardProps) {
  const lifecycleTimelineEntries = stopEvent.payload.lifecycleTimeline ?? [];
  if (lifecycleTimelineEntries.length === 0) {
    return (
      <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-900 p-4">
        <h3 className="text-sm font-semibold text-gray-200">{stopEvent.workflowName}</h3>
        <p className="mt-2 text-sm text-gray-500">No timeline steps have been captured yet.</p>
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-gray-200 dark:border-gray-800 bg-gray-900 p-4">
      <h3 className="text-sm font-semibold text-gray-200">{stopEvent.workflowName}</h3>
      <p className="mt-1 text-xs text-gray-500">{stopEvent.reason}</p>
      <ol className="mt-3 space-y-2">
        {lifecycleTimelineEntries.map((entry: LifecycleTimelineEntry, idx: number) => (
          <li
            key={`${entry.stage}-${entry.timestamp}-${idx}`}
            className="rounded-lg border border-gray-200 dark:border-gray-800 bg-gray-800/50 px-3 py-2"
          >
            <p className="text-sm font-medium text-gray-200">{entry.stage}</p>
            <p className="text-xs text-gray-500">{new Date(entry.timestamp).toLocaleString()}</p>
            {entry.actorName && <p className="text-xs text-gray-400">Actor: {entry.actorName}</p>}
            {entry.notes && <p className="text-xs text-gray-400">{entry.notes}</p>}
          </li>
        ))}
      </ol>
    </div>
  );
}

// ── Main Page ────────────────────────────────────────────────────────────────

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

  const DEFAULT_LANGFUSE: LangfuseConfig = { isEnabled: true, publicKey: '', secretKey: '', host: 'https://cloud.langfuse.com', dashboardUrl: 'https://cloud.langfuse.com' };
  const [langfuseConfig, setLangfuseConfig] = useState<LangfuseConfig>(DEFAULT_LANGFUSE);
  const [isSavingLangfuse, setIsSavingLangfuse] = useState(false);
  const [langfuseSaveStatus, setLangfuseSaveStatus] = useState<'idle' | 'saved' | 'testing' | 'connected' | 'bad_keys' | 'error'>('idle');
  const [langfuseTestMessage, setLangfuseTestMessage] = useState('');

  const configuredModelName = runtimeConfig.aiRuntime.modelName.trim();
  const modelOptionNames = configuredModelName && !availableModels.includes(configuredModelName)
    ? [configuredModelName, ...availableModels]
    : availableModels;

  async function loadRuntimePageData(): Promise<void> {
    setErrorMessage(null);
    setIsLoading(true);
    try {
      const [adminConfig, loadedRuntimeStatus, stopEvents, loadedLangfuse] = await Promise.all([
        getAdminConfig(),
        getRuntimeStatus(),
        getStopEvents(),
        getLangfuseConfig(),
      ]);
      const loadedRuntime = adminConfig.runtime ?? DEFAULT_RUNTIME_CONFIG;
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
      // If no keys are stored yet in the DB the server returns is_enabled=false as its default;
      // that would silently disable Langfuse the first time an operator enters keys and saves.
      // Keep enabled=true when there is nothing stored so new entries default to on.
      setLangfuseConfig({
        ...loadedLangfuse,
        isEnabled: loadedLangfuse.publicKey ? loadedLangfuse.isEnabled : true,
      });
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

  useEffect(() => {
    const credentialForModelFetch = (hasStoredApiKey && !runtimeConfig.aiRuntime.credentialReference)
      ? '__KEY_STORED__'
      : runtimeConfig.aiRuntime.credentialReference;

    const canFetchModels = Boolean(runtimeConfig.aiRuntime.aiProvider) && Boolean(credentialForModelFetch);
    if (!canFetchModels) {
      setAvailableModels([]);
      setModelsErrorMessage(null);
      return;
    }

    let isCurrentRequest = true;
    setIsLoadingModels(true);
    setModelsErrorMessage(null);
    getAvailableModels(runtimeConfig.aiRuntime.aiProvider, credentialForModelFetch)
      .then((result) => {
        if (!isCurrentRequest) return;
        setAvailableModels(result.models);
        setModelsErrorMessage(result.errorMessage);
      })
      .finally(() => {
        if (isCurrentRequest) setIsLoadingModels(false);
      });
    return () => { isCurrentRequest = false; };
  }, [runtimeConfig.aiRuntime.aiProvider, runtimeConfig.aiRuntime.credentialReference, hasStoredApiKey]);

  const handleRuntimeFieldChange = (
    fieldName: keyof RuntimeExperienceConfig['aiRuntime'],
    fieldValue: string | number,
  ): void => {
    setRuntimeConfig((prev) => ({
      ...prev,
      aiRuntime: { ...prev.aiRuntime, [fieldName]: fieldValue },
    }));
    setSuccessMessage(null);
  };

  const handleRuntimeProviderChange = (selectedProviderKey: string): void => {
    const normalizedProviderKey = selectedProviderKey.trim().toLowerCase();
    setRuntimeConfig((prev) => ({
      ...prev,
      aiRuntime: { ...prev.aiRuntime, aiProvider: normalizedProviderKey, modelName: '' },
    }));
    setAvailableModels([]);
    setModelsErrorMessage(null);
    setSuccessMessage(null);
  };

  const handleConversationFieldChange = (
    fieldName: keyof RuntimeExperienceConfig['conversationPolicy'],
    fieldValue: string | number | boolean,
  ): void => {
    setRuntimeConfig((prev) => ({
      ...prev,
      conversationPolicy: { ...prev.conversationPolicy, [fieldName]: fieldValue },
    }));
    setSuccessMessage(null);
  };

  const handleTestAiConnection = async (): Promise<void> => {
    setIsTestingAiConnection(true);
    setAiConnectionTestResult(null);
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

  const handleSaveLangfuse = async () => {
    setIsSavingLangfuse(true);
    setLangfuseSaveStatus('idle');
    setLangfuseTestMessage('');
    try {
      // Auto-enable when keys are present — prevents the common mistake of saving keys
      // with the toggle accidentally left off.
      const configToSave = {
        ...langfuseConfig,
        isEnabled: (langfuseConfig.publicKey && langfuseConfig.secretKey)
          ? true
          : langfuseConfig.isEnabled,
      };
      setLangfuseConfig(configToSave);
      const saved = await saveLangfuseConfig(configToSave);
      setLangfuseConfig(saved);
      // Auto-test connectivity after saving so the operator gets immediate feedback.
      if (langfuseConfig.publicKey && langfuseConfig.secretKey) {
        setLangfuseSaveStatus('testing');
        try {
          const result = await testLangfuseConnection();
          setLangfuseTestMessage(result.message);
          setLangfuseSaveStatus(result.success ? 'connected' : 'bad_keys');
        } catch {
          setLangfuseSaveStatus('saved');
        }
      } else {
        setLangfuseSaveStatus('saved');
        setTimeout(() => setLangfuseSaveStatus('idle'), 3000);
      }
    } catch {
      setLangfuseSaveStatus('error');
    } finally {
      setIsSavingLangfuse(false);
    }
  };

  const handleSaveRuntimeConfig = async (event: React.FormEvent): Promise<void> => {
    event.preventDefault();
    setIsSaving(true);
    setErrorMessage(null);
    setSuccessMessage(null);
    try {
      const credentialToSave = (hasStoredApiKey && !runtimeConfig.aiRuntime.credentialReference)
        ? '__KEY_STORED__'
        : runtimeConfig.aiRuntime.credentialReference;
      const configToSave: typeof runtimeConfig = {
        ...runtimeConfig,
        aiRuntime: { ...runtimeConfig.aiRuntime, credentialReference: credentialToSave },
      };
      const savedRuntimeConfig = await saveRuntimeConfig(configToSave);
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
    return (
      <div className="space-y-4">
        {[1, 2, 3].map((i) => (
          <div key={i} className="h-16 bg-white dark:bg-gray-200 dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl animate-pulse" />
        ))}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-gray-50">Runtime<ArchitectureInfo page="runtime" /></h1>
        <p className="text-sm text-gray-400 mt-1">
          Configure how the workflow asks clarifying questions and verifies runtime readiness.
        </p>
      </div>

      {/* Runtime Readiness Banner */}
      {runtimeStatus && (
        <div className={`rounded-xl border p-4 ${
          runtimeStatus.isRuntimeConfigured
            ? 'border-emerald-400/30 bg-emerald-400/5'
            : 'border-amber-400/30 bg-amber-400/5'
        }`}>
          <div className="flex items-center gap-2 mb-1">
            <span className={`text-sm font-semibold ${runtimeStatus.isRuntimeConfigured ? 'text-emerald-300' : 'text-amber-300'}`}>
              {runtimeStatus.isRuntimeConfigured ? 'Runtime Ready' : 'Runtime Not Configured'}
            </span>
          </div>
          <p className={`text-sm ${runtimeStatus.isRuntimeConfigured ? 'text-emerald-200/80' : 'text-amber-200/80'}`}>
            {runtimeStatus.statusMessage}
          </p>
          <p className="text-xs text-gray-500 mt-1">
            Integration mode: {runtimeStatus.integrationMode.toUpperCase()} · Primary channel: {runtimeStatus.primaryChannelPlatform}
          </p>
        </div>
      )}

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

      <form onSubmit={handleSaveRuntimeConfig} className="space-y-6">
        {/* Conversation Policy Section */}
        <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-5 shadow-lg shadow-black/20">
          <div className="mb-4">
            <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
              Conversation Policy
              <InfoTip tip="These settings control how long the AI waits for someone to reply before it escalates or gives up." />
            </h2>
            <p className="text-xs text-gray-500 mt-1">
              Controls how long the workflow waits for Product Owner responses and when escalation occurs.
            </p>
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div>
              <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="primary-channel-platform">
                Primary channel
                <InfoTip tip="The main messaging app (like Discord or Teams) where the AI will send questions to Product Owners." />
              </label>
              <DarkSelect
                id="primary-channel-platform"
                value={runtimeConfig.conversationPolicy.primaryChannelPlatform}
                onChange={(e) => handleConversationFieldChange('primaryChannelPlatform', e.target.value as NotificationPlatform)}
                disabled={isSaving}
              >
                {SUPPORTED_PLATFORM_OPTIONS.map((p) => (
                  <option key={p} value={p}>{p}</option>
                ))}
              </DarkSelect>
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="response-sla-minutes">
                Wait for response (minutes)
                <InfoTip tip="How many minutes the AI waits for a Product Owner to reply before it escalates to someone else." />
              </label>
              <DarkInput
                id="response-sla-minutes"
                type="number"
                min={1}
                max={10080}
                value={runtimeConfig.conversationPolicy.responseSlaMinutes}
                onChange={(e) => handleConversationFieldChange('responseSlaMinutes', Number(e.target.value))}
                disabled={isSaving}
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="escalation-sla-minutes">
                Wait after escalation (minutes)
                <InfoTip tip="How many minutes the AI waits after it has escalated before it auto-rejects the ticket (if auto-reject is enabled)." />
              </label>
              <DarkInput
                id="escalation-sla-minutes"
                type="number"
                min={1}
                max={10080}
                value={runtimeConfig.conversationPolicy.escalationSlaMinutes}
                onChange={(e) => handleConversationFieldChange('escalationSlaMinutes', Number(e.target.value))}
                disabled={isSaving}
              />
            </div>
            <div className="space-y-3 pt-4">
              <ToggleSwitch
                id="auto-reject-enabled"
                checked={runtimeConfig.conversationPolicy.isAutoRejectEnabled}
                onChange={(checked) => handleConversationFieldChange('isAutoRejectEnabled', checked)}
                disabled={isSaving}
                label="Auto-reject if still unresolved after escalation"
                tip="If turned on, the AI will automatically say 'no' to a ticket if nobody replies even after escalation. This keeps things moving."
              />
              <ToggleSwitch
                id="reopen-allowed"
                checked={runtimeConfig.conversationPolicy.isReopenAllowed}
                onChange={(checked) => handleConversationFieldChange('isReopenAllowed', checked)}
                disabled={isSaving}
                label="Allow ticket reopen after rejection"
                tip="If turned on, a rejected ticket can be sent back for another review. Useful if someone missed the notification."
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="multi-response-policy">
                Multi-channel response policy
                <InfoTip tip="What to do if the Product Owner replies on more than one messaging app at the same time." />
              </label>
              <DarkSelect
                id="multi-response-policy"
                value={runtimeConfig.conversationPolicy.multiResponsePolicy}
                onChange={(e) => handleConversationFieldChange('multiResponsePolicy', e.target.value)}
                disabled={isSaving}
              >
                <option value="first_response_wins">First response wins</option>
                <option value="latest_response_wins">Latest response wins</option>
                <option value="primary_channel_only">Primary channel only</option>
              </DarkSelect>
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="plain-language-guidance">
                Plain-language guidance
                <InfoTip tip="Instructions for how the AI should talk to the Product Owner. Think of it like coaching the AI to be friendly and clear." />
              </label>
              <DarkTextarea
                id="plain-language-guidance"
                rows={3}
                value={runtimeConfig.conversationPolicy.plainLanguageGuidance}
                onChange={(e) => handleConversationFieldChange('plainLanguageGuidance', e.target.value)}
                disabled={isSaving}
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="escalation-channel-webhook">
                Escalation channel webhook URL
                <InfoTip tip="Discord incoming webhook for poc-escalation-chat. Escalation alerts post here when response SLA is breached, so the team can monitor and test escalation paths." />
              </label>
              <DarkInput
                id="escalation-channel-webhook"
                type="url"
                placeholder="https://discord.com/api/webhooks/..."
                value={runtimeConfig.conversationPolicy.escalationChannelWebhookUrl}
                onChange={(e) => handleConversationFieldChange('escalationChannelWebhookUrl', e.target.value)}
                disabled={isSaving}
              />
              <p className="text-xs text-gray-500 mt-1">
                Posts when SLA breached. Default points to #poc-escalation-chat for team testing.
              </p>
            </div>
          </div>
        </div>

        {/* SimHITL Section */}
        <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-5 shadow-lg shadow-black/20">
          <div className="mb-4">
            <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
              Simulated HITL (SimHITL)
              <InfoTip tip="SimHITL Bot automatically approves HITL checkpoints each poll cycle so you can validate the full idea-to-production flow without a human in the loop. Posts a notification to a Discord channel after each auto-approval." />
            </h2>
            <p className="text-xs text-gray-500 mt-1">
              Enable for POC demos and E2E validation. Disable in production — a human should review every checkpoint.
            </p>
          </div>
          <div className="grid grid-cols-1 gap-4">
            <div className="p-3 rounded-lg border border-gray-200 dark:border-gray-700 bg-amber-50 dark:bg-amber-950/20">
              <ToggleSwitch
                id="sim-hitl-enabled"
                checked={runtimeConfig.conversationPolicy.simHitlEnabled}
                onChange={(checked) => handleConversationFieldChange('simHitlEnabled', checked)}
                disabled={isSaving}
                label="Simulate HITL responses"
                tip="When on, SimHITL Bot auto-approves every checkpoint so the full flow runs without a human. Safe for demos — turn off in production."
              />
              {runtimeConfig.conversationPolicy.simHitlEnabled && (
                <p className="text-xs text-amber-700 dark:text-amber-400 mt-2 ml-12">
                  ⚠ Active — runners will auto-approve all HITL checkpoints without human review.
                </p>
              )}
            </div>
            <div>
              <label className="block text-xs font-medium text-gray-400 mb-1.5 flex items-center" htmlFor="sim-hitl-webhook-url">
                Escalation channel webhook URL
                <InfoTip tip="Discord incoming webhook for your escalation channel (e.g. #poc-escalation-chat). SimHITL Bot posts a message here every time it auto-approves a checkpoint so you can observe the flow." />
              </label>
              <DarkInput
                id="sim-hitl-webhook-url"
                type="url"
                placeholder="https://discord.com/api/webhooks/..."
                value={runtimeConfig.conversationPolicy.simHitlWebhookUrl}
                onChange={(e) => handleConversationFieldChange('simHitlWebhookUrl', e.target.value)}
                disabled={isSaving}
              />
              <p className="text-xs text-gray-500 mt-1">
                Leave blank to suppress Discord notifications (SimHITL still runs; only the notification is skipped).
              </p>
            </div>
          </div>
        </div>

        {/* AI Runtime Section */}
        <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-5 shadow-lg shadow-black/20">
          <div className="mb-4">
            <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
              AI Runtime
              <InfoTip tip="This section controls which AI brain the system uses and how to talk to it. Think of it like choosing a calculator and its settings." />
            </h2>
            <p className="text-xs text-gray-500 mt-1">
              Controls which runtime mode and model are used when AI processes workflow clarifications.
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
                value={runtimeConfig.aiRuntime.integrationMode}
                onChange={(e) => handleRuntimeFieldChange('integrationMode', e.target.value as 'mcp' | 'rest')}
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
                value={runtimeConfig.aiRuntime.aiProvider}
                onChange={(e) => handleRuntimeProviderChange(e.target.value)}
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
                value={runtimeConfig.aiRuntime.modelName}
                onChange={(e) => handleRuntimeFieldChange('modelName', e.target.value)}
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
                    onClick={() => { setHasStoredApiKey(false); handleRuntimeFieldChange('credentialReference', ''); }}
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
                value={runtimeConfig.aiRuntime.credentialReference}
                onChange={(e) => { handleRuntimeFieldChange('credentialReference', e.target.value); }}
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
                value={runtimeConfig.aiRuntime.temperature}
                onChange={(e) => handleRuntimeFieldChange('temperature', Number(e.target.value))}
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
                value={runtimeConfig.aiRuntime.systemPrompt}
                onChange={(e) => handleRuntimeFieldChange('systemPrompt', e.target.value)}
                disabled={isSaving}
              />
            </div>

            {/* AI Connection Test */}
            <div className="md:col-span-2">
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  onClick={handleTestAiConnection}
                  disabled={isTestingAiConnection || isSaving || (!hasStoredApiKey && !runtimeConfig.aiRuntime.credentialReference)}
                  className="bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-200 px-4 py-2 rounded-lg text-sm font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {isTestingAiConnection ? 'Testing connection...' : 'Test AI Connection'}
                </button>
                {!hasStoredApiKey && !runtimeConfig.aiRuntime.credentialReference && (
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
            {isSaving ? 'Saving...' : 'Save Runtime Settings'}
          </button>
          <button
            type="button"
            disabled={isSaving}
            onClick={() => loadRuntimePageData()}
            className="bg-gray-800 hover:bg-gray-700 border border-gray-300 dark:border-gray-700 text-gray-200 px-5 py-2 rounded-lg text-sm font-medium transition-colors disabled:opacity-50"
          >
            Refresh
          </button>
        </div>
      </form>

      {/* ── Langfuse Observability ── */}
      <div className="bg-gray-50 dark:bg-gray-800/30 border border-gray-200 dark:border-gray-800 rounded-xl p-5 space-y-5">
        <div>
          <h2 className="text-xs font-semibold text-gray-500 dark:text-gray-400 uppercase tracking-wider flex items-center gap-1.5">
            Langfuse Observability
            <InfoTip tip="Langfuse records every AI call made by this workflow — prompts sent, responses received, latency, and token cost — in a searchable dashboard. Use it to understand what the AI is doing, spot mistakes, and tune your prompts over time." />
          </h2>
          <p className="text-xs text-gray-500 dark:text-gray-500 mt-1">
            Connect Langfuse to get a live dashboard showing every LLM call, token usage, and cost per ticket.
          </p>
        </div>

        {/* Enable toggle */}
        <label className="flex items-center gap-3 cursor-pointer w-fit">
          <div
            className={`relative w-10 h-5 rounded-full transition-colors ${langfuseConfig.isEnabled ? 'bg-cyan-500' : 'bg-gray-300 dark:bg-gray-600'}`}
            onClick={() => setLangfuseConfig(prev => ({ ...prev, isEnabled: !prev.isEnabled }))}
          >
            <div className={`absolute top-0.5 left-0.5 w-4 h-4 bg-white rounded-full shadow transition-transform ${langfuseConfig.isEnabled ? 'translate-x-5' : ''}`} />
          </div>
          <span className="text-sm font-medium text-gray-700 dark:text-gray-200">
            {langfuseConfig.isEnabled ? 'Enabled — traces are being sent' : 'Disabled'}
          </span>
        </label>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1.5 flex items-center gap-1">
              Public Key
              <InfoTip tip="Starts with 'pk-lf-'. Found in your Langfuse project settings under API Keys. This key is safe to share — it only identifies your project." />
            </label>
            <DarkInput
              id="langfuse-public-key"
              type="text"
              value={langfuseConfig.publicKey}
              onChange={e => setLangfuseConfig(prev => ({ ...prev, publicKey: e.target.value }))}
              placeholder="pk-lf-..."
              disabled={isSavingLangfuse}
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1.5 flex items-center gap-1">
              Secret Key
              <InfoTip tip="Starts with 'sk-lf-'. Keep this private — it lets anyone write traces to your project. Found in Langfuse project settings under API Keys." />
            </label>
            <DarkInput
              id="langfuse-secret-key"
              type="password"
              value={langfuseConfig.secretKey}
              onChange={e => setLangfuseConfig(prev => ({ ...prev, secretKey: e.target.value }))}
              placeholder={langfuseConfig.secretKey ? '(stored — enter new value to replace)' : 'sk-lf-...'}
              disabled={isSavingLangfuse}
            />
          </div>
          <div className="md:col-span-2">
            <label className="block text-xs font-medium text-gray-500 dark:text-gray-400 mb-1.5 flex items-center gap-1">
              Host URL
              <InfoTip tip="Leave as-is to use Langfuse Cloud (free tier available). If you're running Langfuse yourself on your own server, enter its URL here instead." />
            </label>
            <DarkInput
              id="langfuse-host"
              type="text"
              value={langfuseConfig.host}
              onChange={e => setLangfuseConfig(prev => ({ ...prev, host: e.target.value }))}
              placeholder="https://cloud.langfuse.com"
              disabled={isSavingLangfuse}
            />
          </div>
        </div>

        <div className="flex items-center gap-4 flex-wrap">
          <button
            type="button"
            onClick={() => void handleSaveLangfuse()}
            disabled={isSavingLangfuse}
            className="px-4 py-2 rounded-lg text-sm font-semibold bg-cyan-500 hover:bg-cyan-400 text-gray-950 transition-colors disabled:opacity-50"
          >
            {isSavingLangfuse ? 'Saving…' : langfuseSaveStatus === 'testing' ? 'Testing…' : 'Save & Verify'}
          </button>
          {langfuseSaveStatus === 'saved' && (
            <span className="text-sm text-emerald-400">✓ Settings saved</span>
          )}
          {langfuseSaveStatus === 'testing' && (
            <span className="text-sm text-gray-400 animate-pulse">Checking connection…</span>
          )}
          {langfuseSaveStatus === 'connected' && (
            <span className="text-sm text-emerald-400">✓ Connected — {langfuseTestMessage}</span>
          )}
          {langfuseSaveStatus === 'bad_keys' && (
            <span className="text-sm text-rose-400">✗ {langfuseTestMessage}</span>
          )}
          {langfuseSaveStatus === 'error' && (
            <span className="text-sm text-rose-400">Save failed — check the console</span>
          )}
          {langfuseConfig.publicKey && (
            <a
              href={langfuseConfig.dashboardUrl}
              target="_blank"
              rel="noreferrer"
              className="text-sm text-cyan-500 hover:text-cyan-400 underline underline-offset-2 transition-colors"
            >
              Open Langfuse dashboard ↗
            </a>
          )}
        </div>

        {/* Getting started hint */}
        {!langfuseConfig.isEnabled && !langfuseConfig.publicKey && (
          <div className="rounded-lg border border-indigo-500/20 bg-indigo-500/5 p-3 text-xs text-indigo-600 dark:text-indigo-300/80 space-y-1">
            <p className="font-medium">New to Langfuse?</p>
            <ol className="list-decimal ml-4 space-y-0.5">
              <li>Sign up free at <span className="font-mono">cloud.langfuse.com</span></li>
              <li>Create a project and copy your API keys from project settings</li>
              <li>Paste them above and click Save</li>
              <li>Add <span className="font-mono">WORKFLOW_OBSERVABILITY_PROVIDER=langfuse</span> to your environment and restart</li>
            </ol>
          </div>
        )}
      </div>

      {/* Recent Lifecycle Timeline */}
      <section className="space-y-3">
        <div>
          <h2 className="text-xs font-medium text-gray-400 uppercase tracking-wider flex items-center">
            Recent Lifecycle Timeline
            <InfoTip tip="Shows a step-by-step history of how recent tickets moved through the workflow. Great for Product Owners to see exactly what happened." />
          </h2>
          <p className="text-xs text-gray-500 mt-1">
            This view helps Product Owners see exactly how clarification conversations progressed.
          </p>
        </div>
        <div className="space-y-3">
          {timelineStopEvents.length > 0 ? (
            timelineStopEvents.map((event) => (
              <TimelineCard key={event.id} stopEvent={event} />
            ))
          ) : (
            <div className="bg-white dark:bg-gray-900 border border-gray-200 dark:border-gray-800 rounded-xl py-12 text-center">
              <p className="text-sm text-gray-500">No workflow stop events found yet.</p>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
