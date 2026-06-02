// Verifies the in-app User Guide renders the bundled admin-console manual as formatted markdown
// (not a raw-text dump), so operators/reviewers can read it inside the console.
import { render, screen } from '@testing-library/react';
import { describe, it, expect } from 'vitest';
import UserGuide from './UserGuide';

describe('UserGuide page', () => {
  it('renders the bundled manual as parsed markdown', () => {
    render(<UserGuide />);

    // The top-level title renders as a heading element — proves the markdown was parsed and
    // rendered (react-markdown), not dumped as raw text.
    expect(
      screen.getByRole('heading', { name: /Capabilities & User Manual/ })
    ).toBeInTheDocument();

    // A later section is present too, confirming the full manual is rendered.
    expect(screen.getByText(/Extending the flow to a more complex feature/i)).toBeInTheDocument();
  });
});
