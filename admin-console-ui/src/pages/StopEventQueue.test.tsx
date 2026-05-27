// Tests for the StopEventQueue page — verifies pending events display and review interaction.
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import StopEventQueue from './StopEventQueue';

vi.mock('../api/client', () => ({
  getStopEvents: vi.fn().mockResolvedValue([
    { id: 'se-1', workflowId: 'wf-1', workflowName: 'Incident Triage Workflow', reason: 'Missing field', createdAt: new Date().toISOString(), status: 'pending', resolvedAt: null, resolutionNotes: null, responderEmail: null },
    { id: 'se-2', workflowId: 'wf-2', workflowName: 'Change Request Review', reason: 'No approver', createdAt: new Date().toISOString(), status: 'approved', resolvedAt: new Date().toISOString(), resolutionNotes: 'Fixed', responderEmail: 'mgr@co.com' },
  ]),
  submitStopEventDecision: vi.fn().mockResolvedValue({}),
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
});
