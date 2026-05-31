// Tests for the WorkflowEditor page (AI validation rules and gap analysis)
// Verifies loading, error, pre-filled data, save behavior, and tab navigation

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import WorkflowEditor from './WorkflowEditor';

// Use vi.hoisted so mock data is defined before vi.mock factory hoisting
const { mockAdminConfig, mockValidationConfig } = vi.hoisted(() => {
  const mockValidationConfig = {
    businessValueKeywords: ['roi', 'business value'],
    userPersonaKeywords: ['as a', 'as an'],
    acceptanceCriteriaKeywords: ['given', 'when', 'then'],
    minWordsForLlm: 20,
    maxGapQuestions: 4,
  };

  return {
    mockValidationConfig,
    mockAdminConfig: {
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
      validation: mockValidationConfig,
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
      workflowBlueprint: {
        pipelineSteps: ['intake', 'validation', 'gap_analysis', 'hitl_pause', 'jira_create', 'servicenow_writeback'],
        isNotReadyPathEnabled: true,
        readyPathSteps: ['jira_create', 'servicenow_writeback'],
        notReadyPathSteps: ['gap_analysis', 'hitl_pause'],
      },
      notificationChannels: [],
    },
  };
});

vi.mock('../api/client', () => ({
  getAdminConfig: vi.fn().mockResolvedValue(mockAdminConfig),
  saveValidationConfig: vi.fn().mockResolvedValue(mockValidationConfig),
  saveWorkflowBlueprintConfig: vi.fn().mockResolvedValue(mockAdminConfig.workflowBlueprint),
  getWorkflows: vi.fn().mockResolvedValue([
    {
      id: 'wf-1',
      name: 'Incident Triage Workflow',
      validationRules: ['rule one'],
      gapQuestions: ['what is the impact?'],
      createdAt: new Date().toISOString(),
      updatedAt: new Date().toISOString(),
    },
  ]),
  createWorkflow: vi.fn().mockResolvedValue({}),
  deleteWorkflow: vi.fn().mockResolvedValue(undefined),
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

  it('shows the Validation Rules tab as active by default', async () => {
    renderPage();
    await screen.findByText('Save Rules');
    const validationTab = screen.getByRole('tab', { name: 'Validation Rules' });
    expect(validationTab).toHaveAttribute('aria-selected', 'true');
  });

  it('pre-fills business value keywords from loaded config', async () => {
    renderPage();
    await screen.findByText('roi');
    expect(screen.getByText('roi')).toBeInTheDocument();
    expect(screen.getByText('business value')).toBeInTheDocument();
  });

  it('pre-fills min words threshold from loaded config', async () => {
    renderPage();
    const minWordsInput = await screen.findByLabelText(/Minimum Words Before AI Validation/i);
    expect(minWordsInput).toHaveValue(20);
  });

  it('pre-fills max gap questions threshold from loaded config', async () => {
    renderPage();
    const maxGapInput = await screen.findByLabelText(/Max Gap Questions Per Ticket/i);
    expect(maxGapInput).toHaveValue(4);
  });

  it('shows error state when API fails', async () => {
    const { getAdminConfig } = await import('../api/client');
    vi.mocked(getAdminConfig).mockRejectedValueOnce(new Error('Network error'));

    renderPage();
    await screen.findByText(/Failed to load validation configuration/i);
    expect(screen.getByText(/Failed to load validation configuration/i)).toBeInTheDocument();
  });

  it('Save Rules button calls saveValidationConfig', async () => {
    const { saveValidationConfig } = await import('../api/client');
    renderPage();
    await screen.findByText('Save Rules');

    await userEvent.click(screen.getByRole('button', { name: /Save Rules/i }));

    await waitFor(() => {
      expect(saveValidationConfig).toHaveBeenCalledOnce();
    });
  });

  it('Save Rules shows success message after save', async () => {
    renderPage();
    await screen.findByText('Save Rules');

    await userEvent.click(screen.getByRole('button', { name: /Save Rules/i }));

    expect(await screen.findByText(/Validation rules saved successfully/i)).toBeInTheDocument();
  });

  it('clicking Gap Analysis tab shows informational panel', async () => {
    renderPage();
    await screen.findByText('Save Rules');

    await userEvent.click(screen.getByRole('tab', { name: 'Gap Analysis Templates' }));
    expect(await screen.findByText(/What is Gap Analysis/i)).toBeInTheDocument();
  });

  it('Gap Analysis tab loads legacy workflow names', async () => {
    renderPage();
    await screen.findByText('Save Rules');

    await userEvent.click(screen.getByRole('tab', { name: 'Gap Analysis Templates' }));
    expect(await screen.findByText('Incident Triage Workflow')).toBeInTheDocument();
  });

  it('renders Workflow Builder tab', async () => {
    renderPage();
    await screen.findByText('Save Rules');

    await userEvent.click(screen.getByRole('tab', { name: 'Workflow Builder' }));
    expect(await screen.findByText(/Save Workflow Blueprint/i)).toBeInTheDocument();
    expect(await screen.findByText(/Workflow Builder Guide/i)).toBeInTheDocument();
    expect(await screen.findByText(/Save-time guardrails/i)).toBeInTheDocument();
  });

  it('Workflow Builder save calls saveWorkflowBlueprintConfig and shows success message', async () => {
    const { saveWorkflowBlueprintConfig } = await import('../api/client');
    renderPage();
    await screen.findByText('Save Rules');

    await userEvent.click(screen.getByRole('tab', { name: 'Workflow Builder' }));
    await userEvent.click(screen.getByRole('button', { name: /Save Workflow Blueprint/i }));

    await waitFor(() => {
      expect(saveWorkflowBlueprintConfig).toHaveBeenCalledOnce();
    });
    expect(await screen.findByText(/Workflow blueprint saved successfully/i)).toBeInTheDocument();
  });

  it('Workflow Builder shows backend validation error details', async () => {
    const { saveWorkflowBlueprintConfig } = await import('../api/client');
    vi.mocked(saveWorkflowBlueprintConfig).mockRejectedValueOnce(
      new Error('ready_path_steps must include jira_create before servicenow_writeback.'),
    );

    renderPage();
    await screen.findByText('Save Rules');
    await userEvent.click(screen.getByRole('tab', { name: 'Workflow Builder' }));
    await userEvent.click(screen.getByRole('button', { name: /Save Workflow Blueprint/i }));

    expect(
      await screen.findByText(/ready_path_steps must include jira_create before servicenow_writeback/i),
    ).toBeInTheDocument();
  });
});
