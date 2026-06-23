// Tests for Monitor → Live — two people watch the same automation feed, and a HITL approval is
// attributed to the operator who took it; automated events show no actor, and there are no
// presence/collaboration controls (FR-013, shared-visibility-only).
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import LiveSession from './LiveSession';

vi.mock('../api/client', () => {
  // Computed inside the factory because vi.mock is hoisted above module-level consts.
  const now = new Date().toISOString();
  return {
    listAllRepoTestRuns: vi.fn().mockResolvedValue([
      { buildRunId: 'run-1', createdTimestamp: now, repoRef: 'octocat/Hello-World', testSummary: 'tests passed', testStatus: 'passed' },
    ]),
    getExecutionLog: vi.fn().mockResolvedValue([]),
    getStopEvents: vi.fn().mockResolvedValue([
      {
        id: 'se-1', workflowId: 'wf-1', workflowName: 'Incident Triage', reason: 'PR review',
        summary: 'Approved the PR', checkpointId: 'c1', createdAt: now, status: 'resolved',
        resolvedAt: now, resolvedAction: 'approve', resolutionNotes: null,
        responderEmail: 'mike@smithbros.dev', payload: {},
      },
    ]),
  };
});

describe('Monitor → Live attribution (FR-013)', () => {
  it('shows the operator who took a HITL approval', async () => {
    render(<LiveSession />);
    expect(await screen.findByText(/by mike@smithbros\.dev/i)).toBeInTheDocument();
  });

  it('does not attribute an actor to automated events (repo-test run)', async () => {
    render(<LiveSession />);
    // The repo-test run is present...
    expect(await screen.findByText(/octocat\/Hello-World/i)).toBeInTheDocument();
    // ...and there is exactly one "by <actor>" attribution (the HITL approval), not one per event.
    expect(screen.getAllByText(/ by /i).length).toBe(1);
  });

  it('adds no presence or shared-control UI (observation only)', async () => {
    render(<LiveSession />);
    await screen.findByText(/octocat\/Hello-World/i);
    expect(screen.queryByText(/who.?s here|presence|currently viewing|take control|lock/i)).not.toBeInTheDocument();
  });
});
