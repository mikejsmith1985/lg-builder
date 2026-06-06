// Tests for AiSettingsPanel — the shared AI/LLM settings editor used on both the Config and
// Runtime pages. Verifies the key-entry field, live model discovery, provider switching, the
// error surface, and that save does a read-modify-write through saveRuntimeConfig.
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AiSettingsPanel from './AiSettingsPanel';

// vi.mock is hoisted above module-level code, so the mock's data must live in vi.hoisted to be
// available when the factory runs.
const { storedRuntime } = vi.hoisted(() => ({
  storedRuntime: {
    isEnabled: true,
    conversationPolicy: {
      primaryChannelPlatform: 'discord' as const,
      responseSlaMinutes: 60,
      escalationSlaMinutes: 240,
      isAutoRejectEnabled: true,
      isReopenAllowed: true,
      multiResponsePolicy: 'first_response_wins' as const,
      plainLanguageGuidance: 'Ask one clear question at a time.',
      simHitlEnabled: false,
      simHitlWebhookUrl: '',
      simHitlTestbotResponds: true,
      simHitlBossbotResponds: false,
      escalationChannelWebhookUrl: '',
    },
    aiRuntime: {
      integrationMode: 'mcp' as const,
      aiProvider: 'anthropic',
      modelName: 'claude-sonnet-4.5',
      credentialReference: '',
      systemPrompt: 'Validate readiness, ask clarifying questions, keep it business-friendly.',
      temperature: 0.2,
    },
  },
}));

vi.mock('../../api/client', () => ({
  getAdminConfig: vi.fn().mockResolvedValue({
    configId: 'cfg-1',
    configName: 'Default',
    isActive: true,
    runtime: storedRuntime,
    notificationChannels: [],
  }),
  saveRuntimeConfig: vi.fn().mockResolvedValue(storedRuntime),
  testAiConnection: vi.fn().mockResolvedValue({
    isReachable: true,
    isModelMatch: true,
    configuredModel: 'claude-sonnet-4.5',
    actualModelUsed: 'claude-sonnet-4-5-20251101',
    statusMessage: 'Connected.',
  }),
  // Model discovery drives the dropdown; return provider-specific lists plus an error case so the
  // panel's dynamic population and error surfacing can both be exercised.
  getAvailableModels: vi.fn(async (aiProvider: string) => {
    if (aiProvider === 'openai') {
      return { models: ['gpt-5.4', 'gpt-5.3-codex', 'gpt-4.1'], errorMessage: null };
    }
    if (aiProvider === 'gemini') {
      return { models: [], errorMessage: 'Gemini API error (HTTP 401): invalid key' };
    }
    return { models: ['claude-opus-4-8', 'claude-sonnet-4.5'], errorMessage: null };
  }),
}));

describe('AiSettingsPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders the AI Runtime card and API Token field after loading', async () => {
    render(<AiSettingsPanel />);
    expect(await screen.findByText('AI Runtime')).toBeInTheDocument();
    expect(screen.getByLabelText('API Token')).toBeInTheDocument();
  });

  it('populates the model dropdown live from the provider and refetches on provider change', async () => {
    const user = userEvent.setup();
    render(<AiSettingsPanel />);
    await screen.findByText('AI Runtime');

    // Entering a credential triggers a dynamic model fetch for the selected provider.
    await user.type(screen.getByLabelText('API Token'), 'sk-test-key');
    expect(await screen.findByRole('option', { name: 'claude-opus-4-8' })).toBeInTheDocument();

    // Switching providers refetches and shows that provider's models instead.
    await user.selectOptions(screen.getByLabelText('AI provider'), 'openai');
    expect(await screen.findByRole('option', { name: 'gpt-4.1' })).toBeInTheDocument();
    expect(screen.getByRole('option', { name: 'gpt-5.3-codex' })).toBeInTheDocument();
  });

  it('surfaces an error message when the model list cannot be loaded', async () => {
    const user = userEvent.setup();
    render(<AiSettingsPanel />);
    await screen.findByText('AI Runtime');

    await user.type(screen.getByLabelText('API Token'), 'sk-test-key');
    await user.selectOptions(screen.getByLabelText('AI provider'), 'gemini');

    expect(await screen.findByText(/Could not load models/i)).toBeInTheDocument();
    expect(screen.getByText(/Gemini API error \(HTTP 401\)/i)).toBeInTheDocument();
  });

  it('saves via a read-modify-write through saveRuntimeConfig', async () => {
    const user = userEvent.setup();
    const { getAdminConfig, saveRuntimeConfig } = await import('../../api/client');
    render(<AiSettingsPanel />);
    await screen.findByText('AI Runtime');

    await user.click(screen.getByRole('button', { name: /Save AI Settings/i }));

    await waitFor(() => {
      expect(saveRuntimeConfig).toHaveBeenCalledOnce();
    });
    // Read-modify-write: getAdminConfig is called once on mount and again at save time to pull the
    // current runtime so the conversation policy is preserved.
    expect(vi.mocked(getAdminConfig).mock.calls.length).toBeGreaterThanOrEqual(2);
    // The save payload carries the conversation policy from the freshly-read config, not just the AI section.
    const savedArg = vi.mocked(saveRuntimeConfig).mock.calls[0][0];
    expect(savedArg.conversationPolicy).toBeDefined();
    expect(savedArg.aiRuntime.aiProvider).toBe('anthropic');
    expect(await screen.findByText('AI settings saved successfully.')).toBeInTheDocument();
  });
});
