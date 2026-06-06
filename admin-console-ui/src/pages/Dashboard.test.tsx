// Tests for the Dashboard page — verifies metric cards and quick actions display correctly.
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Dashboard from './Dashboard';

vi.mock('../api/client', () => ({
  // Recent Completions fetches its own data; return none so the section stays hidden in tests.
  getPipelineWorkItems: vi.fn().mockResolvedValue([]),
  getAgents: vi.fn().mockResolvedValue([
    { agentId: 'worker_intake', name: 'Intake Normalizer', kind: 'worker', description: '', systemPrompt: '', model: '', connectors: [], ioContract: { inputs: [], outputs: [] }, rails: {}, isBuiltin: true, createdAt: '' },
  ]),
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
    notificationChannels: [
      { channelName: 'Eng Alerts', platform: 'discord', webhookUrl: 'https://x', isEnabled: true, notifyOnStop: true, notifyOnComplete: false, notifyOnError: true },
    ],
  }),
  getStopEvents: vi.fn().mockResolvedValue([
    {
      id: 'se-1',
      workflowId: 'wf-1',
      workflowName: 'Test',
      reason: 'Reason',
      summary: 'Questions posted to Discord.',
      checkpointId: 'checkpoint-1',
      createdAt: new Date().toISOString(),
      status: 'pending',
      resolvedAt: null,
      resolvedAction: null,
      resolutionNotes: null,
      responderEmail: null,
      payload: {
        workflowStatus: 'WAITING_PO_INPUT',
        gapAnalysis: {
          hasGaps: true,
          summary: 'Summary',
          questions: [{ questionText: 'What is the launch date?', relatedCriterion: 'Business Value', priority: 1 }],
        },
        poQuestions: ['What is the launch date?'],
        poResponses: null,
        poResponseTimestamp: null,
        ticketId: 'wf-1',
      },
    },
  ]),
}));

describe('Dashboard page', () => {
  it('shows the three metric card headings after data loads', async () => {
    render(<MemoryRouter><Dashboard /></MemoryRouter>);
    await screen.findByText('Pending Approvals');
    expect(screen.getByText('Active Channels')).toBeInTheDocument();
    expect(screen.getByText('Active Agents')).toBeInTheDocument();
  });

  it('shows quick action buttons after data loads', async () => {
    render(<MemoryRouter><Dashboard /></MemoryRouter>);
    await screen.findByText('Review Approvals');
    expect(screen.getByText('Configure Channels')).toBeInTheDocument();
    expect(screen.getByText('Configure Runtime')).toBeInTheDocument();
  });

  it('shows numeric metric counts after data loads', async () => {
    render(<MemoryRouter><Dashboard /></MemoryRouter>);
    await screen.findByText('Pending Approvals');
    const countElements = screen.getAllByText('1');
    expect(countElements.length).toBeGreaterThan(0);
  });

  it('shows the stop event summary in recent activity', async () => {
    render(<MemoryRouter><Dashboard /></MemoryRouter>);
    await screen.findByText('Pending Approvals');
    expect(screen.getByText('Questions posted to Discord.')).toBeInTheDocument();
  });

  it('shows Recent Completions when completed work items exist (A3)', async () => {
    const { getPipelineWorkItems } = await import('../api/client');
    // Both the In Progress and Recent Completions sections call getPipelineWorkItems, so use a
    // persistent mock (not Once). The completed item is filtered out of In Progress and shown in
    // Recent Completions.
    vi.mocked(getPipelineWorkItems).mockResolvedValue([
      {
        ticketId: 'INC0010050',
        ticketTitle: 'Invoice line-item API',
        jiraIssueId: 'SBRO-28',
        jiraIssueUrl: 'https://example.atlassian.net/browse/SBRO-28',
        overallStatus: 'complete',
        hasPendingHitl: false,
        hasDefect: false,
        prUrl: null,
        createdAt: '2026-06-02T09:00:00Z',
        updatedAt: '2026-06-02T10:00:00Z',
        buildRunId: null,
        productionRunId: null,
        events: [],
      },
    ]);

    render(<MemoryRouter><Dashboard /></MemoryRouter>);

    expect(await screen.findByText('Recent Completions')).toBeInTheDocument();
    expect(screen.getByText('INC0010050')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'SBRO-28' })).toHaveAttribute(
      'href',
      'https://example.atlassian.net/browse/SBRO-28',
    );
  });
});
