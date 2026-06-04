// Tests for the PlaybookViewer page — the Playbook library, graph, and compose→approve flow.
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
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
  const worker = {
    agentId: 'worker_intake',
    name: 'Intake Normalizer',
    kind: 'worker',
    description: 'Normalize a ticket.',
    systemPrompt: '',
    model: '',
    connectors: ['servicenow'],
    ioContract: { inputs: [], outputs: [] },
    rails: {},
    isBuiltin: true,
    createdAt: '2026-06-04T00:00:00Z',
  };
  const draft = {
    playbookId: 'playbook_draft',
    name: 'Quick Triage',
    description: '',
    trigger: 'Run me for triage.',
    source: 'generated',
    graphRef: 'generated:linear:worker_intake',
    isBuiltin: false,
    createdAt: '2026-06-04T00:00:00Z',
    graphSpec: {
      nodes: [
        { nodeId: 'step_0', label: 'Intake Normalizer', kind: 'agent', lane: 'spine', agentId: 'worker_intake' },
        { nodeId: 'done', label: 'Complete', kind: 'terminal', lane: 'spine', agentId: null },
      ],
      edges: [{ source: 'step_0', target: 'done', label: '' }],
    },
  };
  const runTrace = {
    playbookId: 'playbook_1_sdlc',
    completed: false,
    steps: [
      { agentId: 'worker_intake', name: 'Intake Normalizer', status: 'skipped', summary: 'Needs a live connector.', output: null },
      { agentId: 'worker_validator', name: 'Definition-of-Ready Validator', status: 'ran', summary: 'Definition of Ready: NOT READY.', output: { is_ready: false } },
    ],
  };
  return {
    getPlaybooks: vi.fn().mockResolvedValue([playbook]),
    getAgents: vi.fn().mockResolvedValue([worker]),
    draftPlaybook: vi.fn().mockResolvedValue(draft),
    createPlaybook: vi.fn().mockResolvedValue({ ...draft, playbookId: 'playbook_saved' }),
    deletePlaybook: vi.fn().mockResolvedValue(undefined),
    runPlaybook: vi.fn().mockResolvedValue(runTrace),
    runPlaybookLive: vi.fn().mockResolvedValue({
      playbookId: 'playbook_1_sdlc',
      completed: true,
      steps: [
        { agentId: 'worker_intake', name: 'Intake Normalizer', status: 'ran', summary: 'Normalized INC0010088.', output: null },
        { agentId: 'worker_jira', name: 'Jira Story Author', status: 'ran', summary: 'Created Jira issue SBRO-99.', output: { jira_issue_id: 'SBRO-99' } },
      ],
    }),
  };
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

  it('composes a playbook: add step → preview the generated draft → approve & save', async () => {
    const client = await import('../api/client');
    render(<PlaybookViewer />);
    await screen.findByText(PLAYBOOK_TRIGGER);

    // Open the composer.
    fireEvent.click(screen.getByRole('button', { name: '+ New playbook' }));
    await screen.findByText('New playbook');

    // Fill the spec and add a worker step.
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'worker_intake' } });
    const inputs = document.querySelectorAll('input');
    fireEvent.change(inputs[0], { target: { value: 'Quick Triage' } }); // Name
    fireEvent.change(inputs[1], { target: { value: 'Run me for triage.' } }); // Trigger

    // Preview generates the draft (no save yet — the HITL gate).
    fireEvent.click(screen.getByRole('button', { name: 'Preview' }));
    await screen.findByText('Generated draft — review before saving');
    expect(client.draftPlaybook).toHaveBeenCalled();
    expect(client.createPlaybook).not.toHaveBeenCalled();

    // Approve → save to library.
    fireEvent.click(screen.getByRole('button', { name: 'Approve & save to library' }));
    await waitFor(() => expect(client.createPlaybook).toHaveBeenCalled());
  });

  it('runs a playbook and renders the per-step trace (monitoring view)', async () => {
    render(<PlaybookViewer />);
    await screen.findByText(PLAYBOOK_TRIGGER);

    fireEvent.click(screen.getByRole('button', { name: 'Run (offline)' }));

    // The trace shows each step with its status.
    await screen.findByText(/Run trace/);
    expect(screen.getByText('1. Intake Normalizer')).toBeInTheDocument();
    expect(screen.getByText('skipped')).toBeInTheDocument();
    expect(screen.getByText('2. Definition-of-Ready Validator')).toBeInTheDocument();
    expect(screen.getByText('ran')).toBeInTheDocument();
  });

  it('duplicates a playbook: opens the composer pre-filled as a "Copy of …" template', async () => {
    render(<PlaybookViewer />);
    await screen.findByText(PLAYBOOK_TRIGGER);

    // Use the selected built-in playbook as a jump-off point.
    fireEvent.click(screen.getByRole('button', { name: 'Duplicate' }));

    // The composer opens pre-filled with the source playbook's name (as a copy), trigger, and steps.
    await screen.findByText('New playbook');
    const nameInput = document.querySelectorAll('input')[0] as HTMLInputElement;
    expect(nameInput.value).toBe(`Copy of ${PLAYBOOK_NAME}`);
    const triggerInput = document.querySelectorAll('input')[1] as HTMLInputElement;
    expect(triggerInput.value).toBe(PLAYBOOK_TRIGGER);
    // The agent steps were carried over (the source has 3 worker nodes).
    expect(screen.getAllByText('Intake Normalizer').length).toBeGreaterThan(0);
  });

  it('runs live after a ticket prompt + confirmation, rendering the live trace', async () => {
    const client = await import('../api/client');
    vi.spyOn(window, 'prompt').mockReturnValue('INC0010088');
    vi.spyOn(window, 'confirm').mockReturnValue(true);

    render(<PlaybookViewer />);
    await screen.findByText(PLAYBOOK_TRIGGER);

    fireEvent.click(screen.getByRole('button', { name: 'Run live ⚡' }));

    await waitFor(() => expect(client.runPlaybookLive).toHaveBeenCalledWith('playbook_1_sdlc', { ticket_id: 'INC0010088' }));
    await screen.findByText(/Run trace/);
    expect(screen.getByText('2. Jira Story Author')).toBeInTheDocument();
    expect(screen.getByText('Created Jira issue SBRO-99.')).toBeInTheDocument();
  });
});
