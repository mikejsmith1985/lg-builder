// Tests for the shared Layout component — verifies nav links and responsive header render.
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Layout from './Layout';

describe('Layout component', () => {
  it('renders the application header title', () => {
    render(
      <MemoryRouter>
        <Layout><div /></Layout>
      </MemoryRouter>,
    );
    expect(screen.getByText('Workflow Admin Console')).toBeInTheDocument();
  });

  it('renders all sidebar navigation links', () => {
    render(
      <MemoryRouter>
        <Layout><div /></Layout>
      </MemoryRouter>,
    );
    expect(screen.getByRole('link', { name: /dashboard/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /workflow builder/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /sources/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /routes/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /review queue/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /runtime/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /observability/i })).toBeInTheDocument();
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
    render(
      <MemoryRouter>
        <Layout><div /></Layout>
      </MemoryRouter>,
    );
    expect(screen.getByLabelText(/toggle navigation menu/i)).toBeInTheDocument();
  });
});
