// Tests for WatcherManager (System Configuration) page
// Verifies loading, error, and form display behavior for ServiceNow/Jira/Runner tabs

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import WatcherManager from './WatcherManager';

// Use vi.hoisted so mock data is available before vi.mock factory is hoisted
const { mockAdminConfig } = vi.hoisted(() => ({
  mockAdminConfig: {
    configId: 'cfg-1',
    configName: 'Default',
    isActive: true,
    servicenow: {
      instanceUrl: 'https://acme.service-now.com',
      username: 'admin',
      password: '***',
      pollTicketLimit: 10,
      requestTimeoutSeconds: 20,
      webhookSecret: '',
      issueTypes: [
        {
          issueTypeName: 'Incident',
          tableName: 'incident',
          pollQueryFilter: 'active=true',
          writebackReadyComment: 'DOR Met',
          writebackReadyState: '2',
          selectedFields: [
            { fieldName: 'short_description', fieldLabel: 'Short Description' },
            { fieldName: 'description', fieldLabel: 'Description' },
          ],
          displayFieldNames: ['short_description'],
        },
      ],
    },
    jira: {
      baseUrl: 'https://acme.atlassian.net',
      username: 'admin@acme.com',
      apiToken: '***',
      projectKey: 'SDLC',
      defaultIssueType: 'Story',
      defaultPriority: 'Medium',
      apiVersion: '2',
      autoLabels: ['dbai-poc'],
      fieldConfigs: [],
    },
    runner: {
      pollIntervalSeconds: 15,
      humanWaitTimeoutSeconds: 0,
      maxAutoResumeAttempts: 0,
      checkpointDirectory: '.hitl_checkpoints',
      environmentLabel: 'development',
    },
    validation: {
      businessValueKeywords: ['roi'],
      userPersonaKeywords: ['as a'],
      acceptanceCriteriaKeywords: ['given'],
      minWordsForLlm: 20,
      maxGapQuestions: 4,
    },
    runtime: {
      isEnabled: true,
      conversationPolicy: {
        primaryChannelPlatform: 'discord' as const,
        responseSlaMinutes: 60,
        escalationSlaMinutes: 240,
        isAutoRejectEnabled: true,
        isReopenAllowed: true,
        plainLanguageGuidance:
          'Ask one clear question at a time in plain language and wait for the Product Owner response.',
      },
      aiRuntime: {
        integrationMode: 'mcp' as const,
        aiProvider: 'anthropic',
        modelName: 'claude-sonnet-4.5',
        credentialReference: '',
        systemPrompt:
          'Validate readiness, ask clarifying questions, and keep explanations business-friendly.',
        temperature: 0.2,
      },
    },
    notificationChannels: [],
  },
}));

// The Test tab is Dev-Mode-gated; force Dev Mode on so these tests exercise it as before.
vi.mock('../contexts/DevModeContext', () => ({
  useDevModeEnabled: () => true,
  useDevMode: () => ({ enabled: true, revealed: false, loading: false, setEnabled: vi.fn(), toggleRevealed: vi.fn() }),
  useOptionalDevMode: () => ({ enabled: true, revealed: false, loading: false, setEnabled: vi.fn(), toggleRevealed: vi.fn() }),
}));

vi.mock('../api/client', () => ({
  getAdminConfig: vi.fn().mockResolvedValue(mockAdminConfig),
  saveServiceNowConfig: vi.fn().mockResolvedValue(mockAdminConfig.servicenow),
  saveJiraConfig: vi.fn().mockResolvedValue(mockAdminConfig.jira),
  saveRunnerConfig: vi.fn().mockResolvedValue(mockAdminConfig.runner),
  testServiceNowConnection: vi.fn().mockResolvedValue({ success: true, message: 'Connected' }),
  testJiraConnection: vi.fn().mockResolvedValue({ success: true, message: 'Connected' }),
  // The AI tab renders the shared <AiSettingsPanel>, which loads/saves the runtime config itself.
  saveRuntimeConfig: vi.fn().mockResolvedValue(mockAdminConfig.runtime),
  testAiConnection: vi.fn().mockResolvedValue({
    isReachable: true,
    isModelMatch: true,
    configuredModel: 'claude-sonnet-4.5',
    actualModelUsed: 'claude-sonnet-4-5-20251101',
    statusMessage: 'Connected.',
  }),
  getAvailableModels: vi.fn().mockResolvedValue({ models: ['claude-opus-4-8', 'claude-sonnet-4.5'], errorMessage: null }),
  getStopEvents: vi.fn().mockResolvedValue([
    {
      id: 'se-001',
      workflowId: 'INC0012345',
      workflowName: 'INC0012345',
      reason: 'Missing criteria',
      summary: 'Need PO clarification',
      checkpointId: 'checkpoint-se-001',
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
        ticketId: 'INC0012345',
      },
    },
  ]),
  createLiveScenarioIncident: vi.fn().mockResolvedValue({
    scenarioName: 'ready_path',
    incidentNumber: 'INC0012345',
    incidentSysId: 'sysid-ready-123',
    expectedBehavior: 'This ticket should pass validation and continue without Product Owner intervention.',
  }),
}));

function renderPage() {
  return render(<MemoryRouter><WatcherManager /></MemoryRouter>);
}

describe('WatcherManager (System Configuration) page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders without crashing', () => {
    renderPage();
    expect(document.body).toBeTruthy();
  });

  it('shows loading state initially', () => {
    renderPage();
    expect(screen.getByText(/loading configuration/i)).toBeInTheDocument();
  });

  it('shows the page heading after loading', async () => {
    renderPage();
    await screen.findByText('System Configuration');
    expect(screen.getByText('System Configuration')).toBeInTheDocument();
  });

  it('shows the ServiceNow tab as active by default', async () => {
    renderPage();
    await screen.findByText('System Configuration');
    const snTab = screen.getByRole('tab', { name: 'ServiceNow' });
    expect(snTab).toHaveAttribute('aria-selected', 'true');
  });

  it('pre-fills ServiceNow instance URL from loaded config', async () => {
    renderPage();
    const instanceUrlInput = await screen.findByDisplayValue('https://acme.service-now.com');
    expect(instanceUrlInput).toBeInTheDocument();
  });

  it('shows error state when API fails', async () => {
    const { getAdminConfig } = await import('../api/client');
    vi.mocked(getAdminConfig).mockRejectedValueOnce(new Error('Network error'));

    renderPage();
    await screen.findByText(/Failed to load configuration/i);
    expect(screen.getByText(/Failed to load configuration/i)).toBeInTheDocument();
  });

  it('clicking Jira tab shows Jira form fields', async () => {
    renderPage();
    await screen.findByText('System Configuration');

    await userEvent.click(screen.getByRole('tab', { name: 'Jira' }));
    expect(await screen.findByLabelText(/Base URL/i)).toBeInTheDocument();
  });

  it('clicking Runner Settings tab shows poll interval field', async () => {
    renderPage();
    await screen.findByText('System Configuration');

    await userEvent.click(screen.getByRole('tab', { name: 'Runner Settings' }));
    expect(await screen.findByLabelText(/Cycle Interval/i)).toBeInTheDocument();
  });

  // AI/LLM settings moved out of Config into the dedicated Configuration → AI view (FR-006),
  // so the Config page no longer exposes an "AI" tab.
  it('no longer shows an AI tab (AI settings live in their own Configuration view)', async () => {
    renderPage();
    await screen.findByText('System Configuration');

    expect(screen.queryByRole('tab', { name: 'AI' })).not.toBeInTheDocument();
  });

  it('Save Settings button calls saveServiceNowConfig', async () => {
    const { saveServiceNowConfig } = await import('../api/client');
    renderPage();
    await screen.findByText('System Configuration');

    await userEvent.click(screen.getByRole('button', { name: /Save Settings/i }));

    await waitFor(() => {
      expect(saveServiceNowConfig).toHaveBeenCalledOnce();
    });
  });

  it('Test Connection button calls testServiceNowConnection and shows result', async () => {
    const { testServiceNowConnection } = await import('../api/client');
    renderPage();
    await screen.findByText('System Configuration');

    await userEvent.click(screen.getByRole('button', { name: /Test Connection/i }));

    await waitFor(() => {
      expect(testServiceNowConnection).toHaveBeenCalledOnce();
    });
    expect(await screen.findByText(/Connected/i)).toBeInTheDocument();
  });

  it('Test tab shows execution log entries after running a live scenario', async () => {
    const { createLiveScenarioIncident } = await import('../api/client');
    renderPage();
    await screen.findByText('System Configuration');

    await userEvent.click(screen.getByRole('tab', { name: 'Test' }));
    await userEvent.click(screen.getByRole('button', { name: /Run Ready Path Test/i }));

    await waitFor(() => {
      expect(createLiveScenarioIncident).toHaveBeenCalledWith('ready_path');
    });
    expect((await screen.findAllByText(/Execution Log/i)).length).toBeGreaterThan(0);
    expect(screen.getByText(/Starting ready_path scenario test run/i)).toBeInTheDocument();
    expect(screen.getByText(/Calling \/api\/test\/live-scenarios\/ready_path/i)).toBeInTheDocument();
    expect(screen.getByText(/Created incident INC0012345/i)).toBeInTheDocument();
    expect(await screen.findByText(/Tracking workflow progression for INC0012345/i)).toBeInTheDocument();
  });
});
