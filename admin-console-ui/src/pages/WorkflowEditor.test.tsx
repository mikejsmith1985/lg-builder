// Tests for the WorkflowEditor page — unified pipeline card layout.
// Verifies loading, error states, card expansion, and atomic save behavior.

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import WorkflowEditor from './WorkflowEditor';

const { mockAdminConfig } = vi.hoisted(() => {
  const mockValidationConfig = {
    businessValueKeywords: ['roi', 'business value'],
    userPersonaKeywords: ['as a', 'as an'],
    acceptanceCriteriaKeywords: ['given', 'when', 'then'],
    minWordsForLlm: 20,
    maxGapQuestions: 4,
    dorLlmPrompt: 'You are a DoR validator. {schema}',
    gapQuestionPrompt: 'Ask clarifying questions. Title: {title}',
  };

  return {
    mockAdminConfig: {
      configId: 'cfg-1',
      configName: 'Default',
      isActive: true,
      servicenow: {
        instanceUrl: 'https://dev99999.service-now.com',
        username: 'admin@example.com',
        password: '***',
        tableName: 'incident',
        pollQueryFilter: 'active=true',
        pollTicketLimit: 10,
        requestTimeoutSeconds: 20,
        writebackReadyComment: 'DOR Met, proceed to dev',
        writebackReadyState: '2',
        webhookSecret: '',
        selectedFields: [
          { fieldName: 'short_description', fieldLabel: 'Short Description' },
          { fieldName: 'description', fieldLabel: 'Description' },
        ],
        displayFieldNames: ['short_description'],
      },
      jira: {
        baseUrl: 'https://example.atlassian.net',
        username: 'dev@example.com',
        apiToken: '***',
        projectKey: 'SDLC',
        defaultIssueType: 'Story',
        defaultPriority: 'Medium',
        apiVersion: '3',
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
      validation: mockValidationConfig,
      runtime: {
        isEnabled: true,
        conversationPolicy: {
          primaryChannelPlatform: 'discord' as const,
          responseSlaMinutes: 60,
          escalationSlaMinutes: 240,
          isAutoRejectEnabled: true,
          isReopenAllowed: true,
          plainLanguageGuidance: 'Ask one clear question at a time.',
        },
        aiRuntime: {
          integrationMode: 'mcp' as const,
          aiProvider: 'anthropic',
          modelName: 'claude-haiku-4-5-20251001',
          credentialReference: '',
          systemPrompt: 'Validate readiness.',
          temperature: 0.2,
        },
      },
      workflowBlueprint: {
        pipelineSteps: [
          'intake', 'validation', 'gap_analysis',
          'hitl_pause', 'jira_create', 'servicenow_writeback',
        ],
        isNotReadyPathEnabled: true,
        readyPathSteps: ['jira_create', 'servicenow_writeback'],
        notReadyPathSteps: ['gap_analysis', 'hitl_pause'],
        actionSteps: [
          { instanceId: 'jira-create-0', actionKind: 'create', connector: 'jira', config: {} },
          { instanceId: 'servicenow-writeback-1', actionKind: 'writeback', connector: 'servicenow', config: {} },
        ],
      },
      notificationChannels: [],
    },
  };
});

vi.mock('../api/client', () => ({
  getAdminConfig: vi.fn().mockResolvedValue(mockAdminConfig),
  saveWorkflowFullDefinition: vi.fn().mockResolvedValue(mockAdminConfig),
  // Template Gallery rendered at the top of the editor — return no templates by default
  // so existing editor assertions are unaffected (the gallery renders nothing when empty).
  getWorkflowTemplates: vi.fn().mockResolvedValue([]),
  applyWorkflowTemplate: vi.fn().mockResolvedValue(mockAdminConfig),
  saveCustomTemplate: vi.fn().mockResolvedValue({ templateId: 'cust_1', name: 'Test', category: 'Custom', description: '', icon: '📋', isBuiltin: false }),
  deleteCustomTemplate: vi.fn().mockResolvedValue(undefined),
  // Kept for backward compat — not called by the new WorkflowEditor
  saveValidationConfig: vi.fn().mockResolvedValue({}),
  saveWorkflowBlueprintConfig: vi.fn().mockResolvedValue({}),
  getWorkflows: vi.fn().mockResolvedValue([]),
  createWorkflow: vi.fn().mockResolvedValue({}),
  deleteWorkflow: vi.fn().mockResolvedValue(undefined),
  // GitHub write-connector section loads its config on mount.
  getGitHubConfig: vi.fn().mockResolvedValue({
    repo: '', appId: '', privateKey: '', installationId: '', defaultLabels: [], isConfigured: false,
  }),
  saveGitHubConfig: vi.fn().mockResolvedValue({
    repo: '', appId: '', privateKey: '', installationId: '', defaultLabels: [], isConfigured: false,
  }),
  testGitHubConnection: vi.fn().mockResolvedValue({ success: false, message: '' }),
}));

function renderPage() {
  return render(<MemoryRouter><WorkflowEditor /></MemoryRouter>);
}

describe('WorkflowEditor page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders without crashing', () => {
    renderPage();
    expect(document.body).toBeTruthy();
  });

  it('shows the page heading', () => {
    renderPage();
    expect(screen.getByText('Workflow Editor')).toBeInTheDocument();
  });

  it('shows all six pipeline step cards', async () => {
    renderPage();
    await screen.findByText('Intake');
    expect(screen.getByText('Intake')).toBeInTheDocument();
    expect(screen.getByText('Validation')).toBeInTheDocument();
    expect(screen.getByText('Gap Analysis')).toBeInTheDocument();
    expect(screen.getByText('HITL Pause')).toBeInTheDocument();
    expect(screen.getByText('Jira Create')).toBeInTheDocument();
    expect(screen.getByText('ServiceNow Writeback')).toBeInTheDocument();
  });

  it('shows Intake card expanded by default with ServiceNow instance URL', async () => {
    renderPage();
    // Intake is expanded by default — the instance URL input should be visible
    const urlInput = await screen.findByDisplayValue('https://dev99999.service-now.com');
    expect(urlInput).toBeInTheDocument();
  });

  it('shows lock badge on Intake and Validation cards', async () => {
    renderPage();
    await screen.findByText('Intake');
    // StepCardShell renders "🔒 locked" for locked steps
    const lockBadges = screen.getAllByText(/🔒/);
    expect(lockBadges.length).toBeGreaterThanOrEqual(2);
  });

  it('shows error state when API fails', async () => {
    const { getAdminConfig } = await import('../api/client');
    vi.mocked(getAdminConfig).mockRejectedValueOnce(new Error('Network error'));

    renderPage();
    await screen.findByText(/Failed to load/i);
    expect(screen.getByText(/Failed to load/i)).toBeInTheDocument();
  });

  it('Save Workflow Definition button calls saveWorkflowFullDefinition', async () => {
    const { saveWorkflowFullDefinition } = await import('../api/client');
    renderPage();
    await screen.findByText('Intake');

    const saveButton = screen.getByRole('button', { name: /Save Workflow Definition/i });
    await userEvent.click(saveButton);

    await waitFor(() => {
      expect(saveWorkflowFullDefinition).toHaveBeenCalledOnce();
    });
  });

  it('Save shows success message after successful save', async () => {
    renderPage();
    await screen.findByText('Intake');

    await userEvent.click(screen.getByRole('button', { name: /Save Workflow Definition/i }));

    expect(await screen.findByText(/saved/i)).toBeInTheDocument();
  });

  it('Save shows error message on API failure', async () => {
    const { saveWorkflowFullDefinition } = await import('../api/client');
    vi.mocked(saveWorkflowFullDefinition).mockRejectedValueOnce(new Error('Server error'));

    renderPage();
    await screen.findByText('Intake');

    await userEvent.click(screen.getByRole('button', { name: /Save Workflow Definition/i }));

    expect(await screen.findByText(/error|failed/i)).toBeInTheDocument();
  });

  it('renders the composable ready-path action builder with the default actions', async () => {
    renderPage();
    await screen.findByText('Ready-path actions');
    // The two default actions migrated from the legacy ready path show as titled cards.
    expect(screen.getByText('Create → Jira')).toBeInTheDocument();
    expect(screen.getByText('Writeback → ServiceNow')).toBeInTheDocument();
  });

  it('adds a Create → GitHub action and includes it in the saved definition', async () => {
    const { saveWorkflowFullDefinition } = await import('../api/client');
    renderPage();
    await screen.findByText('Ready-path actions');

    await userEvent.click(screen.getByRole('button', { name: '+ Create' }));
    await userEvent.click(screen.getByRole('button', { name: 'GitHub' }));
    await userEvent.click(screen.getByRole('button', { name: /Save Workflow Definition/i }));

    await waitFor(() => expect(saveWorkflowFullDefinition).toHaveBeenCalledOnce());
    const savedPayload = vi.mocked(saveWorkflowFullDefinition).mock.calls[0][0];
    const savedActions = savedPayload.blueprint.actionSteps ?? [];
    expect(savedActions.some((s) => s.actionKind === 'create' && s.connector === 'github')).toBe(true);
  });

  it('shows the GitHub write-connector section', async () => {
    renderPage();
    await screen.findByText('Intake');
    expect(screen.getByRole('button', { name: /GitHub connection/i })).toBeInTheDocument();
  });

  it('expanding Validation card reveals AI evaluation prompt label', async () => {
    renderPage();
    await screen.findByText('Validation');

    // Validation card starts collapsed — click its expand chevron (aria-label="Expand")
    // The Validation card is the second card; find all Expand buttons and click the second one.
    const expandButtons = await screen.findAllByRole('button', { name: /Expand/i });
    // First expand button belongs to Validation (Intake is already expanded = its button says "Collapse")
    await userEvent.click(expandButtons[0]);

    await screen.findByText(/AI Evaluation Prompt/i);
    expect(screen.getByText(/AI Evaluation Prompt/i)).toBeInTheDocument();
  });
});
