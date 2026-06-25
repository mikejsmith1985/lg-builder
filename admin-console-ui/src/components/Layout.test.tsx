// Tests for the shared Layout — verifies the sidebar shows the grouped sections (not the old
// flat 13 tabs) and that related capabilities are reachable. Covers SC-002 and US4 coherence.
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Layout from './Layout';

function renderLayout() {
  return render(
    <MemoryRouter>
      <Layout><div /></Layout>
    </MemoryRouter>,
  );
}

describe('Layout component', () => {
  it('renders the application header title', () => {
    renderLayout();
    // "Admin Console" appears in both the sidebar brand and the header title.
    expect(screen.getAllByText('Admin Console').length).toBeGreaterThan(0);
  });

  it('renders the five grouped section links plus a persistent User Guide', () => {
    renderLayout();
    expect(screen.getByRole('link', { name: /monitor/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /review queue/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /automation/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /configuration/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /repos & apps/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /user guide/i })).toBeInTheDocument();
  });

  it('no longer shows the old flat tabs that were consolidated (Observability / Runtime / Live Session)', () => {
    renderLayout();
    expect(screen.queryByRole('link', { name: /observability/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /runtime/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /live session/i })).not.toBeInTheDocument();
  });

  it('SC-002: keeps the sidebar to a small set of destinations (≤ 6), not the old 13', () => {
    renderLayout();
    // The sidebar nav is the first <nav> (the header has none). Count only its links.
    const navLinks = screen.getAllByRole('link');
    expect(navLinks.length).toBeLessThanOrEqual(6);
  });

  it('renders child content in the main area', () => {
    render(
      <MemoryRouter>
        <Layout>
          <span data-testid="child">Hello World</span>
        </Layout>
      </MemoryRouter>,
    );
    expect(screen.getByTestId('child')).toBeInTheDocument();
  });

  it('renders the mobile hamburger button for menu toggle', () => {
    renderLayout();
    expect(screen.getByLabelText(/toggle navigation menu/i)).toBeInTheDocument();
  });
});
