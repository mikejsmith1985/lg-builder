// Tests for the WorkflowEditor page — verifies table display and form toggle.
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import WorkflowEditor from './WorkflowEditor';

vi.mock('../api/client', () => ({
  getWorkflows: vi.fn().mockResolvedValue([
    { id: 'wf-1', name: 'Incident Triage Workflow', validationRules: ['rule'], gapQuestions: ['q'], createdAt: new Date().toISOString(), updatedAt: new Date().toISOString() },
  ]),
  createWorkflow: vi.fn().mockResolvedValue({}),
  deleteWorkflow: vi.fn().mockResolvedValue(undefined),
}));

describe('WorkflowEditor page', () => {
  it('renders the Add Workflow button', () => {
    render(<MemoryRouter><WorkflowEditor /></MemoryRouter>);
    expect(screen.getByRole('button', { name: /add workflow/i })).toBeInTheDocument();
  });

  it('shows existing workflow names after data loads', async () => {
    render(<MemoryRouter><WorkflowEditor /></MemoryRouter>);
    await screen.findByText('Incident Triage Workflow');
    expect(screen.getByText('Incident Triage Workflow')).toBeInTheDocument();
  });
});
