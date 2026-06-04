// Tests for the PlaybookViewer page — the read-only Playbook library + graph.
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import PlaybookViewer from './PlaybookViewer';

const PLAYBOOK_NAME = 'Playbook #1 — SDLC Intake to Delivery';
const PLAYBOOK_TRIGGER = 'Run me when a new ServiceNow ticket needs the standard intake-to-delivery flow.';

// The mock factory is hoisted, so the fixture must be built inside it (no outer references).
vi.mock('../api/client', () => {
  const playbook = {
    playbookId: 'playbook_1_sdlc',
    name: 'Playbook #1 — SDLC Intake to Delivery',
    description: 'The standard software-delivery flow.',
    trigger: 'Run me when a new ServiceNow ticket needs the standard intake-to-delivery flow.',
    source: 'builtin',
    graphRef: 'supervisor:SDLC_RAILS',
    isBuiltin: true,
    createdAt: '2026-06-04T00:00:00Z',
    graphSpec: {
      nodes: [
        { nodeId: 'intake', label: 'Intake Normalizer', kind: 'agent', lane: 'spine', agentId: 'worker_intake' },
        { nodeId: 'validation', label: 'Definition-of-Ready Validator', kind: 'agent', lane: 'spine', agentId: 'worker_validator' },
        { nodeId: 'dor_gate', label: 'Definition of Ready?', kind: 'gate', lane: 'spine', agentId: null },
        { nodeId: 'jira', label: 'Jira Story Author', kind: 'agent', lane: 'ready', agentId: 'worker_jira' },
        { nodeId: 'ready_done', label: 'Delivered — flow complete', kind: 'terminal', lane: 'ready', agentId: null },
        { nodeId: 'gap', label: 'Gap-Analysis Questioner', kind: 'agent', lane: 'not_ready', agentId: 'worker_gap' },
        { nodeId: 'hitl_pause', label: 'Pause for Product Owner (HITL)', kind: 'terminal', lane: 'not_ready', agentId: null },
      ],
      edges: [
        { source: 'intake', target: 'validation', label: '' },
        { source: 'validation', target: 'dor_gate', label: '' },
        { source: 'dor_gate', target: 'jira', label: 'Ready' },
        { source: 'dor_gate', target: 'gap', label: 'Not ready' },
      ],
    },
  };
  return { getPlaybooks: vi.fn().mockResolvedValue([playbook]) };
});

describe('PlaybookViewer', () => {
  it('renders the selected playbook trigger and graph nodes after loading', async () => {
    render(<PlaybookViewer />);

    // The trigger ("run me when…") is surfaced.
    await screen.findByText(PLAYBOOK_TRIGGER);
    expect(screen.getByText('Runs when')).toBeInTheDocument();

    // Spine + branch agent nodes render with their human labels.
    expect(screen.getByText('Intake Normalizer')).toBeInTheDocument();
    expect(screen.getByText('Definition-of-Ready Validator')).toBeInTheDocument();
    expect(screen.getByText('Jira Story Author')).toBeInTheDocument();
    expect(screen.getByText('Gap-Analysis Questioner')).toBeInTheDocument();

    // The decision gate and a branch edge label are shown.
    expect(screen.getByText('Definition of Ready?')).toBeInTheDocument();
    expect(screen.getByText('Not ready')).toBeInTheDocument();
  });

  it('lists the playbook in the library with its built-in badge', async () => {
    render(<PlaybookViewer />);
    await screen.findByText(PLAYBOOK_TRIGGER);
    expect(screen.getAllByText(PLAYBOOK_NAME).length).toBeGreaterThan(0);
    expect(screen.getByText('Built-in')).toBeInTheDocument();
  });
});
