// Tests for the AgentBuilder page — the dual-audience (card + raw) registry view.
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import AgentBuilder from './AgentBuilder';

vi.mock('../api/client', () => {
  const agents = [
    {
      agentId: 'worker_validator',
      name: 'Definition-of-Ready Validator',
      kind: 'worker',
      description: 'Use me after intake to judge a ticket against the Definition of Ready.',
      systemPrompt: 'You are a strict DoR validator.',
      model: '',
      connectors: [],
      ioContract: { inputs: ['raw_title', 'raw_description'], outputs: ['validation_result'] },
      rails: { uses_llm: true },
      isBuiltin: true,
      createdAt: '2026-06-04T00:00:00Z',
    },
    {
      agentId: 'watcher_servicenow_poller',
      name: 'ServiceNow Poller',
      kind: 'watcher',
      description: 'Always-on: poll ServiceNow for new tickets.',
      systemPrompt: '',
      model: '',
      connectors: ['servicenow'],
      ioContract: { inputs: ['poll_query'], outputs: ['ticket_state'] },
      rails: {},
      isBuiltin: true,
      createdAt: '2026-06-04T00:00:00Z',
    },
  ];
  return {
    getAgents: vi.fn().mockResolvedValue(agents),
    createAgent: vi.fn(),
    updateAgent: vi.fn(),
    deleteAgent: vi.fn(),
    testAgent: vi.fn(),
  };
});

describe('AgentBuilder', () => {
  it('lists agents and shows the selected agent as a business card', async () => {
    render(<AgentBuilder />);
    // Both agents appear in the library list.
    await screen.findAllByText('Definition-of-Ready Validator');
    expect(screen.getByText('ServiceNow Poller')).toBeInTheDocument();
    // The card (business) view surfaces the description (also previewed in the list) and the io contract.
    expect(
      screen.getAllByText('Use me after intake to judge a ticket against the Definition of Ready.').length,
    ).toBeGreaterThan(0);
    // "Inputs"/"Outputs" labels are unique to the card view.
    expect(screen.getByText('Inputs')).toBeInTheDocument();
    expect(screen.getByText('Outputs')).toBeInTheDocument();
    // Built-in agents show the badge.
    expect(screen.getAllByText('Built-in').length).toBeGreaterThan(0);
  });

  it('toggles to the raw view showing the underlying record', async () => {
    render(<AgentBuilder />);
    await screen.findAllByText('Definition-of-Ready Validator');
    fireEvent.click(screen.getByRole('button', { name: 'Raw' }));
    // The raw view renders the persisted record, including its id.
    expect(screen.getByText(/"agentId": "worker_validator"/)).toBeInTheDocument();
  });

  it('offers Edit and Test but not Delete for a built-in agent', async () => {
    render(<AgentBuilder />);
    await screen.findAllByText('Definition-of-Ready Validator');
    expect(screen.getByRole('button', { name: 'Edit' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Test' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
  });
});
