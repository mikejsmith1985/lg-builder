// Tests for the Dashboard page — verifies metric cards and quick actions display correctly.
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Dashboard from './Dashboard';

vi.mock('../api/client', () => ({
  getWorkflows: vi.fn().mockResolvedValue([
    { id: 'wf-1', name: 'Test Workflow', validationRules: ['rule-a'], gapQuestions: [], createdAt: '', updatedAt: '' },
  ]),
  getWatchers: vi.fn().mockResolvedValue([
    { id: 'w-1', name: 'Watcher 1', sourceType: 'Jira', config: {}, isActive: true, lastSyncAt: null },
  ]),
  getStopEvents: vi.fn().mockResolvedValue([
    { id: 'se-1', workflowId: 'wf-1', workflowName: 'Test', reason: 'Reason', createdAt: new Date().toISOString(), status: 'pending', resolvedAt: null, resolutionNotes: null, responderEmail: null },
  ]),
}));

describe('Dashboard page', () => {
  it('shows the three metric card headings after data loads', async () => {
    render(<MemoryRouter><Dashboard /></MemoryRouter>);
    // findByText waits for async fetch to complete before asserting
    await screen.findByText('Pending Approvals');
    expect(screen.getByText('Active Watchers')).toBeInTheDocument();
    expect(screen.getByText('Configured Rules')).toBeInTheDocument();
  });

  it('shows quick action buttons after data loads', async () => {
    render(<MemoryRouter><Dashboard /></MemoryRouter>);
    await screen.findByText('Review Approvals');
    expect(screen.getByText('Configure Rules')).toBeInTheDocument();
    expect(screen.getByText('Add Watcher')).toBeInTheDocument();
  });

  it('shows numeric metric counts after data loads', async () => {
    render(<MemoryRouter><Dashboard /></MemoryRouter>);
    await screen.findByText('Pending Approvals');
    // At least one count value is visible in the metric cards
    const countElements = screen.getAllByText('1');
    expect(countElements.length).toBeGreaterThan(0);
  });
});
