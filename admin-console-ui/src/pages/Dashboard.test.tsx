// Tests for the Dashboard page — verifies metric cards and quick actions display correctly.
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Dashboard from './Dashboard';

vi.mock('../api/client', () => ({
  getWorkflows: vi.fn().mockResolvedValue([
    { id: 'wf-1', name: 'Test Workflow', validationRules: ['rule-a'], gapQuestions: [], createdAt: '', updatedAt: '' },
  ]),
  getAdminConfig: vi.fn().mockResolvedValue({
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
    expect(screen.getByText('Configured Rules')).toBeInTheDocument();
  });

  it('shows quick action buttons after data loads', async () => {
    render(<MemoryRouter><Dashboard /></MemoryRouter>);
    await screen.findByText('Review Approvals');
    expect(screen.getByText('Configure Rules')).toBeInTheDocument();
    expect(screen.getByText('Configure Channels')).toBeInTheDocument();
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
});
