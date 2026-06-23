// Tests for AgentBuilder's assistant-driven authoring jump.
//
// Manual create has been retired; when the assistant authors an agent (the create_agent tool emits
// a draft signal), the page must jump to the new agent and flag it for review. Kept in a separate
// file from AgentBuilder.test.tsx because it mocks ChatContext for the whole module.
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import AgentBuilder from './AgentBuilder';

const renderPage = () => render(<MemoryRouter><AgentBuilder /></MemoryRouter>);

// The mock factory is hoisted, so fixtures are built inside it (no outer references).
vi.mock('../api/client', () => {
  const base = {
    kind: 'worker',
    systemPrompt: '',
    model: '',
    connectors: ['servicenow'],
    ioContract: { inputs: [], outputs: [] },
    rails: {},
    createdAt: '2026-06-04T00:00:00Z',
  };
  const agents = [
    { ...base, agentId: 'worker_intake', name: 'Intake Normalizer', description: 'Normalize a ticket.', isBuiltin: true },
    { ...base, agentId: 'agent_new', name: 'Backlog Checker', description: 'Check whether a ticket is in the backlog.', isBuiltin: false },
  ];
  // AgentConfigForm (rendered for the selected agent) loads its config schema on mount.
  const schemaFor = (agentId: string) => ({ agentId, groups: [] });
  return {
    getAgents: vi.fn().mockResolvedValue(agents),
    updateAgent: vi.fn(),
    deleteAgent: vi.fn(),
    testAgent: vi.fn(),
    getAgentConfigSchema: vi.fn((agentId: string) => Promise.resolve(schemaFor(agentId))),
    saveAgentConfig: vi.fn((agentId: string) => Promise.resolve(schemaFor(agentId))),
    resetAgentConfig: vi.fn((agentId: string) => Promise.resolve(schemaFor(agentId))),
  };
});

// Simulate the assistant having just authored an agent: useOptionalChat returns a draft signal
// carrying the new agent's id (the same shape ChatContext emits from the create_agent tool result).
vi.mock('../contexts/ChatContext', () => ({
  useOptionalChat: () => ({
    draftSignal: { kind: 'agent', data: { created_agent_id: 'agent_new' }, nonce: 1 },
  }),
}));

describe('AgentBuilder — assistant-driven authoring', () => {
  beforeEach(() => vi.clearAllMocks());

  it('jumps to the agent the assistant just created and flags it for review', async () => {
    renderPage();

    // The page selects the freshly-created agent (heading) and shows the review banner.
    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Backlog Checker' })).toBeInTheDocument();
    });
    expect(screen.getByText(/just created this agent/i)).toBeInTheDocument();
  });

  it('no longer offers a manual "+ New agent" entry point', async () => {
    renderPage();
    await waitFor(() => expect(screen.getByText('Agents')).toBeInTheDocument());
    expect(screen.queryByRole('button', { name: /\+ new agent/i })).not.toBeInTheDocument();
  });
});
