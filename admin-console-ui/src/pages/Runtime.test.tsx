// Tests for the Runtime page — verifies PO-friendly runtime controls and lifecycle timeline rendering.
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Runtime from './Runtime';
import { getLangfuseConfig, saveLangfuseConfig } from '../api/client';

vi.mock('../api/client', () => ({
  getAdminConfig: vi.fn().mockResolvedValue({
    configId: 'cfg-1',
    configName: 'Default',
    isActive: true,
    runner: {
      pollIntervalSeconds: 15,
      humanWaitTimeoutSeconds: 0,
      maxAutoResumeAttempts: 0,
      checkpointDirectory: '.hitl_checkpoints',
      environmentLabel: 'development',
    },
    validation: {
      businessValueKeywords: [],
      userPersonaKeywords: [],
      acceptanceCriteriaKeywords: [],
      minWordsForLlm: 20,
      maxGapQuestions: 4,
    },
    runtime: {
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
    },
    notificationChannels: [],
  }),
  getRuntimeStatus: vi.fn().mockResolvedValue({
    isRuntimeConfigured: true,
    integrationMode: 'mcp',
    primaryChannelPlatform: 'discord',
    hasNotificationRouteForPrimaryChannel: true,
    statusMessage:
      'Runtime is ready. AI requests will use MCP integrations and send clarifications through the selected channel.',
  }),
  getStopEvents: vi.fn().mockResolvedValue([
    {
      id: 'se-1',
      workflowId: 'wf-1',
      workflowName: 'Incident Triage Workflow',
      reason: 'Gap analysis',
      summary: 'Questions posted to Product Owner.',
      checkpointId: 'checkpoint-1',
      createdAt: new Date().toISOString(),
      status: 'pending',
      resolvedAt: null,
      resolvedAction: null,
      resolutionNotes: null,
      responderEmail: null,
      payload: {
        poQuestions: ['What is the launch date?'],
        poResponses: null,
        poResponseTimestamp: null,
        lifecycleTimeline: [
          {
            stage: 'QUESTIONS_SENT',
            timestamp: new Date().toISOString(),
            source: 'discord',
            actorName: 'workflow_runner',
            notes: 'Questions posted for Product Owner follow-up.',
          },
        ],
      },
    },
  ]),
  saveRuntimeConfig: vi.fn().mockResolvedValue({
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
      systemPrompt: 'Keep questions business-friendly.',
      temperature: 0.2,
    },
  }),
  testAiConnection: vi.fn().mockResolvedValue({
    isReachable: true,
    isModelMatch: true,
    configuredModel: 'claude-sonnet-4.5',
    actualModelUsed: 'claude-sonnet-4-5-20251101',
    statusMessage: 'Connected.',
  }),
  // Model discovery now drives the dropdown; return provider-specific lists and an
  // error case so the page's dynamic population and error surfacing can be exercised.
  getAvailableModels: vi.fn(async (aiProvider: string) => {
    if (aiProvider === 'openai') {
      return { models: ['gpt-5.4', 'gpt-5.3-codex', 'gpt-4.1'], errorMessage: null };
    }
    if (aiProvider === 'gemini') {
      return { models: [], errorMessage: 'Gemini API error (HTTP 401): invalid key' };
    }
    return { models: ['claude-opus-4-8', 'claude-sonnet-4.5'], errorMessage: null };
  }),
  // The Runtime page loads and saves Langfuse observability settings on mount; these must be
  // mocked or the page renders an error banner instead of its content (timeline, readiness).
  getLangfuseConfig: vi.fn().mockResolvedValue({
    isEnabled: false,
    publicKey: '',
    secretKey: '',
    host: 'https://cloud.langfuse.com',
    dashboardUrl: '',
  }),
  saveLangfuseConfig: vi.fn().mockResolvedValue({
    isEnabled: false,
    publicKey: '',
    secretKey: '',
    host: 'https://cloud.langfuse.com',
    dashboardUrl: '',
  }),
  testLangfuseConnection: vi.fn().mockResolvedValue({
    success: true,
    message: 'Connected — Langfuse keys are valid.',
  }),
}));

describe('Runtime page', () => {
  it('renders runtime heading and readiness panel', async () => {
    render(
      <MemoryRouter>
        <Runtime />
      </MemoryRouter>,
    );
    expect(await screen.findByText('Runtime')).toBeInTheDocument();
    expect(screen.getAllByText(/Runtime Readiness/i).length).toBeGreaterThan(0);
  });

  it('renders lifecycle timeline entries', async () => {
    render(
      <MemoryRouter>
        <Runtime />
      </MemoryRouter>,
    );
    expect(await screen.findByText('QUESTIONS_SENT')).toBeInTheDocument();
  });

  // The AI/LLM settings (API Token, live model dropdown, provider switch) were extracted into the
  // shared <AiSettingsPanel>; those behaviors are now covered by AiSettingsPanel.test.tsx. The
  // panel still renders on this page, so the Runtime page keeps loading without it.
  it('renders the shared AI Runtime panel', async () => {
    render(
      <MemoryRouter>
        <Runtime />
      </MemoryRouter>,
    );
    expect(await screen.findByText('AI Runtime')).toBeInTheDocument();
    expect(await screen.findByLabelText('API Token')).toBeInTheDocument();
  });

  // Regression for the masked-secret corruption bug: when the server reports a stored secret
  // (the __KEY_STORED__ sentinel), the field must render blank and saving WITHOUT retyping must
  // send the sentinel back — never a masked/blank value that would overwrite the real secret.
  it('preserves a stored Langfuse secret on save without retyping', async () => {
    vi.mocked(getLangfuseConfig).mockResolvedValueOnce({
      isEnabled: true,
      publicKey: 'pk-lf-abc',
      secretKey: '__KEY_STORED__',
      host: 'https://cloud.langfuse.com',
      dashboardUrl: 'https://cloud.langfuse.com/project',
    });
    vi.mocked(saveLangfuseConfig).mockResolvedValueOnce({
      isEnabled: true,
      publicKey: 'pk-lf-abc',
      secretKey: '__KEY_STORED__',
      host: 'https://cloud.langfuse.com',
      dashboardUrl: 'https://cloud.langfuse.com/project',
    });
    render(
      <MemoryRouter>
        <Runtime />
      </MemoryRouter>,
    );
    // The secret field renders blank with the "stored" affordance — never the sentinel string.
    const secretField = (await screen.findByPlaceholderText(
      'Key stored — type a new value to replace',
    )) as HTMLInputElement;
    expect(secretField.value).toBe('');

    fireEvent.click(screen.getByRole('button', { name: /Save & Verify/i }));

    await waitFor(() => {
      expect(saveLangfuseConfig).toHaveBeenCalledWith(
        expect.objectContaining({ secretKey: '__KEY_STORED__' }),
      );
    });
  });
});
