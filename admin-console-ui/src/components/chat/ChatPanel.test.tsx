// Tests for the assistant composer — it must show its full placeholder (not clipped to one line)
// and be configured to grow with multi-line input up to a cap, then scroll (FR-015, contract C-1/C-2).
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import ChatPanel from './ChatPanel';

// Put ChatPanel straight into the chat state (past user-selection / onboarding) so the composer
// renders, without standing up the whole ChatProvider onboarding flow.
vi.mock('../../contexts/ChatContext', () => ({
  useChat: () => ({
    dockMode: 'widget',
    setDockMode: vi.fn(),
    messages: [],
    isStreaming: false,
    sendMessage: vi.fn(),
    isOnboarding: false,
    isSelectingUser: false,
    currentUser: 'Mike',
    completeOnboarding: vi.fn(),
    switchUser: vi.fn(),
  }),
}));

describe('assistant composer (FR-015)', () => {
  it('C-1: shows the full placeholder and is at least two lines tall (not clipped)', () => {
    render(<ChatPanel />);
    const composer = screen.getByLabelText(/message the assistant/i) as HTMLTextAreaElement;
    expect(composer).toBeInTheDocument();
    expect(composer.placeholder).toBe('Ask anything, or describe what to build…');
    // rows=2 guarantees the two-line placeholder is fully visible rather than clipped to one line.
    expect(composer.rows).toBe(2);
  });

  it('C-2: is capped and scrollable so it grows then scrolls instead of growing unbounded', () => {
    render(<ChatPanel />);
    const composer = screen.getByLabelText(/message the assistant/i) as HTMLTextAreaElement;
    expect(composer.style.maxHeight).toBe('140px');
    expect(composer.className).toContain('overflow-y-auto');
    expect(composer.className).toContain('resize-none');
  });
});
