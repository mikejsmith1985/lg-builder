// Smoke tests for the root App component — verifies key routes render without crashing.
import { describe, it, expect, vi } from 'vitest';
import { render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Dashboard from './pages/Dashboard';
import WorkflowEditor from './pages/WorkflowEditor';
import WatcherManager from './pages/WatcherManager';
import NotificationRoutes from './pages/NotificationRoutes';
import StopEventQueue from './pages/StopEventQueue';
import Runtime from './pages/Runtime';

// Prevent real HTTP calls during unit tests
vi.mock('./api/client', () => ({
  getWorkflows: vi.fn().mockResolvedValue([]),
  createWorkflow: vi.fn().mockResolvedValue({}),
  deleteWorkflow: vi.fn().mockResolvedValue(undefined),
  getWatchers: vi.fn().mockResolvedValue([]),
  createWatcher: vi.fn().mockResolvedValue({}),
  deleteWatcher: vi.fn().mockResolvedValue(undefined),
  testWatcherConnection: vi.fn().mockResolvedValue({ success: true, message: 'ok' }),
  getStopEvents: vi.fn().mockResolvedValue([]),
  submitStopEventDecision: vi.fn().mockResolvedValue({}),
  getNotificationRoutes: vi.fn().mockResolvedValue([]),
  createNotificationRoute: vi.fn().mockResolvedValue({}),
  deleteNotificationRoute: vi.fn().mockResolvedValue(undefined),
  testDiscordWebhook: vi.fn().mockResolvedValue({ success: true, message: 'ok' }),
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
    statusMessage: 'Runtime is ready.',
  }),
  saveRuntimeConfig: vi.fn().mockResolvedValue({
    isEnabled: true,
    conversationPolicy: {
      primaryChannelPlatform: 'discord',
      responseSlaMinutes: 60,
      escalationSlaMinutes: 240,
      isAutoRejectEnabled: true,
      isReopenAllowed: true,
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
  }),
  getWorkflowTemplates: vi.fn().mockResolvedValue([]),
  applyWorkflowTemplate: vi.fn().mockResolvedValue({}),
  saveCustomTemplate: vi.fn().mockResolvedValue({ templateId: 'cust_1', name: 'Test', category: 'Custom', description: '', icon: '📋', isBuiltin: false }),
  deleteCustomTemplate: vi.fn().mockResolvedValue(undefined),
  saveWorkflowFullDefinition: vi.fn().mockResolvedValue({}),
}));

function renderWithRouter(component: React.ReactElement) {
  return render(<MemoryRouter>{component}</MemoryRouter>);
}

describe('App routes smoke test', () => {
  it('Dashboard renders without crashing', () => {
    renderWithRouter(<Dashboard />);
    expect(document.body).toBeTruthy();
  });

  it('WorkflowEditor renders without crashing', () => {
    renderWithRouter(<WorkflowEditor />);
    expect(document.body).toBeTruthy();
  });

  it('WatcherManager renders without crashing', () => {
    renderWithRouter(<WatcherManager />);
    expect(document.body).toBeTruthy();
  });

  it('NotificationRoutes renders without crashing', () => {
    renderWithRouter(<NotificationRoutes />);
    expect(document.body).toBeTruthy();
  });

  it('StopEventQueue renders without crashing', () => {
    renderWithRouter(<StopEventQueue />);
    expect(document.body).toBeTruthy();
  });

  it('Runtime renders without crashing', () => {
    renderWithRouter(<Runtime />);
    expect(document.body).toBeTruthy();
  });
});
