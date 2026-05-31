// Tests for the StopEventQueue page — verifies pending events display and review interaction.
import { describe, it, expect, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import StopEventQueue from './StopEventQueue';

vi.mock('../api/client', () => ({
  getStopEvents: vi.fn().mockResolvedValue([
    {
      id: 'se-1',
      workflowId: 'wf-1',
      workflowName: 'Incident Triage Workflow',
      reason: 'Missing field',
      summary: 'Questions were posted to Discord.',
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
          summary: 'Business context is still missing.',
          questions: [
            {
              questionText: 'What is the launch date?',
              relatedCriterion: 'Business Value',
              priority: 1,
            },
            {
              questionText: 'Who is the Product Owner?',
              relatedCriterion: 'User Persona',
              priority: 2,
            },
          ],
        },
        poQuestions: ['What is the launch date?', 'Who is the Product Owner?'],
        poResponses: null,
        poResponseTimestamp: null,
        conversationStatus: 'waiting_po_input',
        escalationState: 'none',
        lifecycleTimeline: [
          {
            stage: 'QUESTIONS_SENT',
            timestamp: new Date().toISOString(),
            source: 'discord',
            actorName: 'workflow_runner',
            notes: 'Questions were posted for Product Owner follow-up.',
          },
        ],
        ticketId: 'wf-1',
      },
    },
    {
      id: 'se-2',
      workflowId: 'wf-2',
      workflowName: 'Change Request Review',
      reason: 'No approver',
      summary: 'Discord response resolved the missing approver.',
      checkpointId: 'checkpoint-2',
      createdAt: new Date().toISOString(),
      status: 'rejected',
      resolvedAt: new Date().toISOString(),
      resolvedAction: 'rejected',
      resolutionNotes: 'Fixed',
      responderEmail: 'mgr@co.com',
      payload: {
        workflowStatus: 'COMPLETED',
        gapAnalysis: {
          hasGaps: true,
          summary: 'Approver was missing.',
          questions: [],
        },
        poQuestions: ['Who is the approver?'],
        poResponses: 'Approver: manager@example.com',
        poResponseTimestamp: new Date().toISOString(),
        approvalSource: 'discord',
        approvalNotes: 'Approver: manager@example.com',
        approvalResponderName: 'mgr@co.com',
        approvalMessageId: 'discord-message-2',
        conversationStatus: 'resolved',
        escalationState: 'resolved',
        lifecycleTimeline: [
          {
            stage: 'PO_RESPONDED',
            timestamp: new Date().toISOString(),
            source: 'discord',
            actorName: 'mgr@co.com',
            notes: 'Approver: manager@example.com',
          },
        ],
        ticketId: 'wf-2',
      },
    },
  ]),
  submitStopEventDecision: vi.fn().mockResolvedValue({}),
  reopenStopEventDecision: vi.fn().mockResolvedValue({}),
}));

describe('StopEventQueue page', () => {
  it('renders without crashing', () => {
    render(<MemoryRouter><StopEventQueue /></MemoryRouter>);
    expect(document.body).toBeTruthy();
  });

  it('shows workflow names in the event table after loading', async () => {
    render(<MemoryRouter><StopEventQueue /></MemoryRouter>);
    await screen.findByText('Incident Triage Workflow');
    expect(screen.getByText('Incident Triage Workflow')).toBeInTheDocument();
  });

  it('shows a Review button for the pending stop event', async () => {
    render(<MemoryRouter><StopEventQueue /></MemoryRouter>);
    await screen.findByText('Incident Triage Workflow');
    expect(screen.getByRole('button', { name: /review/i })).toBeInTheDocument();
  });

  it('shows a Reopen button for rejected resolved events', async () => {
    render(<MemoryRouter><StopEventQueue /></MemoryRouter>);
    await screen.findByText('Incident Triage Workflow');
    expect(screen.getByRole('button', { name: /reopen/i })).toBeInTheDocument();
  });

  it('shows gap questions and lifecycle details in the review panel', async () => {
    render(<MemoryRouter><StopEventQueue /></MemoryRouter>);
    await screen.findByText('Incident Triage Workflow');
    fireEvent.click(screen.getByRole('button', { name: /review/i }));

    expect(screen.getByText(/Gap Questions sent to Product Owner channel/i)).toBeInTheDocument();
    expect(screen.getByText(/What is the launch date\?/i)).toBeInTheDocument();
    expect(screen.getByText(/Who is the Product Owner\?/i)).toBeInTheDocument();
    expect(screen.getByText(/Lifecycle Timeline/i)).toBeInTheDocument();
    expect(screen.getByText(/QUESTIONS_SENT/i)).toBeInTheDocument();
  });
});
