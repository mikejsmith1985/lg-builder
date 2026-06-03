import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ActionStepBuilder from './ActionStepBuilder';
import type { ActionStep } from '../types';

const TWO_STEPS: ActionStep[] = [
  { instanceId: 'a1', actionKind: 'create', connector: 'jira', config: {} },
  { instanceId: 'a2', actionKind: 'writeback', connector: 'servicenow', config: {} },
];

describe('ActionStepBuilder', () => {
  it('renders a card titled by action and connector for each step', () => {
    render(<ActionStepBuilder actionSteps={TWO_STEPS} onChange={vi.fn()} isSaving={false} />);
    expect(screen.getByText('Create → Jira')).toBeInTheDocument();
    expect(screen.getByText('Writeback → ServiceNow')).toBeInTheDocument();
  });

  it('add flow: picking Create then GitHub appends a Create→GitHub action', async () => {
    const onChange = vi.fn();
    render(<ActionStepBuilder actionSteps={[]} onChange={onChange} isSaving={false} />);

    await userEvent.click(screen.getByRole('button', { name: '+ Create' }));
    await userEvent.click(screen.getByRole('button', { name: 'GitHub' }));

    expect(onChange).toHaveBeenCalledTimes(1);
    const next = onChange.mock.calls[0][0] as ActionStep[];
    expect(next).toHaveLength(1);
    expect(next[0]).toMatchObject({ actionKind: 'create', connector: 'github' });
  });

  it('only offers supported connectors per action (Close → GitHub only)', async () => {
    render(<ActionStepBuilder actionSteps={[]} onChange={vi.fn()} isSaving={false} />);
    await userEvent.click(screen.getByRole('button', { name: '+ Close' }));
    expect(screen.getByRole('button', { name: 'GitHub' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Jira' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'ServiceNow' })).not.toBeInTheDocument();
  });

  it('reorders steps when Move down is clicked', async () => {
    const onChange = vi.fn();
    render(<ActionStepBuilder actionSteps={TWO_STEPS} onChange={onChange} isSaving={false} />);

    const moveDownButtons = screen.getAllByRole('button', { name: 'Move down' });
    await userEvent.click(moveDownButtons[0]); // move the first card down

    const next = onChange.mock.calls[0][0] as ActionStep[];
    expect(next.map((s) => s.instanceId)).toEqual(['a2', 'a1']);
  });

  it('removes a step when the remove button is clicked', async () => {
    const onChange = vi.fn();
    render(<ActionStepBuilder actionSteps={TWO_STEPS} onChange={onChange} isSaving={false} />);

    const removeButtons = screen.getAllByRole('button', { name: 'Remove action' });
    await userEvent.click(removeButtons[0]);

    const next = onChange.mock.calls[0][0] as ActionStep[];
    expect(next.map((s) => s.instanceId)).toEqual(['a2']);
  });

  it('edits GitHub create labels into the step config', async () => {
    const onChange = vi.fn();
    const githubCreate: ActionStep[] = [
      { instanceId: 'g1', actionKind: 'create', connector: 'github', config: {} },
    ];
    render(<ActionStepBuilder actionSteps={githubCreate} onChange={onChange} isSaving={false} />);

    // One change event with the full value (the spy onChange doesn't re-thread state into the prop).
    fireEvent.change(screen.getByPlaceholderText('intake, automated'), { target: { value: 'bug, urgent' } });

    const lastCall = onChange.mock.calls[onChange.mock.calls.length - 1][0] as ActionStep[];
    expect(lastCall[0].config).toMatchObject({ labels: ['bug', 'urgent'] });
  });
});
