// Tests for the DiagramViewer page component.
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import DiagramViewer from './DiagramViewer';

describe('DiagramViewer', () => {
  it('renders an iframe pointing at the diagrams-viewer endpoint', () => {
    render(<DiagramViewer />);
    const iframe = screen.getByTitle('SDLC Diagram Viewer');
    expect(iframe).toBeInstanceOf(HTMLIFrameElement);
    expect(iframe).toHaveAttribute('src', '/diagrams-viewer/');
  });

  it('renders the iframe without a visible border', () => {
    render(<DiagramViewer />);
    const iframe = screen.getByTitle('SDLC Diagram Viewer');
    expect(iframe.className).toContain('border-0');
  });
});
