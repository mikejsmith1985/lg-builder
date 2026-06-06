// Tests for the architect-facing ArchitectureInfo indicator.
import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import {
  ArchitectureInfo,
  HeaderArchitectureButton,
  ARCHITECTURE_FACTS,
  resolveArchitectureForPath,
  type ArchitecturePageKey,
} from './ArchitectureInfo';

describe('ArchitectureInfo', () => {
  it('is collapsed by default and reveals the structured breakdown on click', () => {
    render(<ArchitectureInfo page="reviewQueue" />);

    const button = screen.getByRole('button', { name: /architecture details/i });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText(/LangGraph framework/)).not.toBeInTheDocument();

    fireEvent.click(button);

    // All five architect-facing dimensions render (in a portal), plus accurate Review-Queue facts.
    expect(screen.getByText('LangGraph framework')).toBeInTheDocument();
    expect(screen.getByText('LLM responsibility')).toBeInTheDocument();
    expect(screen.getByText('Admin Console (our code)')).toBeInTheDocument();
    expect(screen.getByText('Where it lives')).toBeInTheDocument();
    expect(screen.getByText('Governed by')).toBeInTheDocument();
    expect(screen.getByText('Paid upgrades (optional)')).toBeInTheDocument();
    expect(screen.getByText(/workflow_stop_events/)).toBeInTheDocument();
  });

  it('has complete, non-empty facts for every page key', () => {
    const keys = Object.keys(ARCHITECTURE_FACTS) as ArchitecturePageKey[];
    expect(keys.length).toBeGreaterThanOrEqual(10);
    for (const key of keys) {
      const facts = ARCHITECTURE_FACTS[key];
      for (const field of ['summary', 'langgraph', 'llm', 'lgBuilder', 'livesIn', 'governedBy', 'paidEnhancements'] as const) {
        expect(facts[field].trim().length, `${key}.${field} must be non-empty`).toBeGreaterThan(0);
      }
    }
  });

  it('resolves routes to the right architecture key', () => {
    expect(resolveArchitectureForPath('/')?.key).toBe('dashboard');
    expect(resolveArchitectureForPath('/approvals')?.key).toBe('reviewQueue');
    expect(resolveArchitectureForPath('/watchers')?.key).toBe('config');
    expect(resolveArchitectureForPath('/playbooks')?.key).toBe('playbooks');
    expect(resolveArchitectureForPath('/unknown-route')).toBeNull();
  });

  it('header button shows the current page rundown, and nothing on an unmapped route', () => {
    const { unmount } = render(
      <MemoryRouter initialEntries={['/approvals']}>
        <HeaderArchitectureButton />
      </MemoryRouter>,
    );
    const button = screen.getByRole('button', { name: /architecture details/i });
    fireEvent.click(button);
    // Labelled with the current page, and showing that page's facts.
    expect(screen.getByText(/Architecture · Review Queue/)).toBeInTheDocument();
    unmount();

    render(
      <MemoryRouter initialEntries={['/nope']}>
        <HeaderArchitectureButton />
      </MemoryRouter>,
    );
    expect(screen.queryByRole('button', { name: /architecture details/i })).not.toBeInTheDocument();
  });
});
