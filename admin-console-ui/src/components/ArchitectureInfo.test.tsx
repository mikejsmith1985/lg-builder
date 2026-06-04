// Tests for the architect-facing ArchitectureInfo indicator.
import { describe, it, expect } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { ArchitectureInfo, ARCHITECTURE_FACTS, type ArchitecturePageKey } from './ArchitectureInfo';

describe('ArchitectureInfo', () => {
  it('is collapsed by default and reveals the structured breakdown on click', () => {
    render(<ArchitectureInfo page="reviewQueue" />);

    // The pill is present; the panel is not shown until clicked.
    const button = screen.getByRole('button', { name: /architecture details/i });
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText(/LangGraph framework/)).not.toBeInTheDocument();

    fireEvent.click(button);

    // All five architect-facing dimensions render, plus the page-specific summary + facts.
    expect(screen.getByText('LangGraph framework')).toBeInTheDocument();
    expect(screen.getByText('LLM responsibility')).toBeInTheDocument();
    expect(screen.getByText('LG-Builder (our code)')).toBeInTheDocument();
    expect(screen.getByText('Where it lives')).toBeInTheDocument();
    expect(screen.getByText('Governed by')).toBeInTheDocument();
    // The Review Queue facts are accurate: it lives in the workflow_stop_events SQLite table.
    expect(screen.getByText(/workflow_stop_events/)).toBeInTheDocument();
  });

  it('has complete, non-empty facts for every page key', () => {
    const keys = Object.keys(ARCHITECTURE_FACTS) as ArchitecturePageKey[];
    expect(keys.length).toBeGreaterThanOrEqual(10);
    for (const key of keys) {
      const facts = ARCHITECTURE_FACTS[key];
      for (const field of ['summary', 'langgraph', 'llm', 'lgBuilder', 'livesIn', 'governedBy'] as const) {
        expect(facts[field].trim().length, `${key}.${field} must be non-empty`).toBeGreaterThan(0);
      }
    }
  });
});
