// Tests for global test setup — verifies jest-dom matchers are registered.
import { describe, it, expect } from 'vitest';

describe('test-setup', () => {
  it('jest-dom matchers are available after setup', () => {
    // If the setup file loaded correctly, toBeInTheDocument() is available.
    // We verify this by checking that the expect function has been extended.
    const domElement = document.createElement('div');
    document.body.appendChild(domElement);
    expect(domElement).toBeInTheDocument();
    document.body.removeChild(domElement);
  });
});
