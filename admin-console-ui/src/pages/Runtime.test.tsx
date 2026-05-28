// Tests for the Runtime page — verifies PO-friendly runtime controls and lifecycle timeline rendering.
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import Runtime from './Runtime';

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

  it('shows API Token field label and provider-specific model options', async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <Runtime />
      </MemoryRouter>,
    );

    await screen.findByText('Runtime');
    expect(screen.getByLabelText('API Token')).toBeInTheDocument();

    const providerSelect = screen.getByLabelText('AI provider');
    const modelSelect = screen.getByLabelText('Model name') as HTMLSelectElement;
    expect(modelSelect.value).toBe('claude-sonnet-4.5');

    await user.selectOptions(providerSelect, 'openai');
    expect(modelSelect.value).toBe('gpt-5.4');
    expect(screen.getByRole('option', { name: 'gpt-5.3-codex' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'gpt-4.1' })).toBeInTheDocument();
  });
});
