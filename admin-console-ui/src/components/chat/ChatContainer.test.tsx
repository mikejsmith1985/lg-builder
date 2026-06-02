// Tests for the conversational configurator chat — the floating widget, opening the panel,
// streaming an assistant reply over a mocked SSE response, tool chips, and closing.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ChatProvider } from '../../contexts/ChatContext';
import ChatContainer from './ChatContainer';

/** Build a fetch-like Response whose body streams the given SSE frames. */
function sseResponse(frames: string[]): Response {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      const encoder = new TextEncoder();
      for (const frame of frames) controller.enqueue(encoder.encode(frame));
      controller.close();
    },
  });
  return { ok: true, body } as unknown as Response;
}

const STREAMED_REPLY = [
  'data: {"type":"session","session_id":"chat_test"}\n\n',
  'data: {"type":"token","text":"Here are "}\n\n',
  'data: {"type":"tool","name":"list_workflow_templates"}\n\n',
  'data: {"type":"token","text":"your templates."}\n\n',
  'data: {"type":"done"}\n\n',
];

function renderChat() {
  return render(
    <ChatProvider>
      <ChatContainer />
    </ChatProvider>,
  );
}

describe('Conversational configurator chat', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(sseResponse(STREAMED_REPLY)));
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it('shows the floating launcher and opens the panel on click', async () => {
    renderChat();
    const launcher = screen.getByRole('button', { name: /open the workflow assistant/i });
    await userEvent.click(launcher);
    expect(screen.getByText('Workflow Assistant')).toBeInTheDocument();
  });

  it('streams an assistant reply and shows the tools it used', async () => {
    renderChat();
    await userEvent.click(screen.getByRole('button', { name: /open the workflow assistant/i }));

    const input = screen.getByLabelText(/message the workflow assistant/i);
    await userEvent.type(input, 'show templates');
    await userEvent.click(screen.getByRole('button', { name: /^send$/i }));

    // The streamed assistant text is assembled from the token frames.
    await waitFor(() => {
      expect(screen.getByText(/here are your templates\./i)).toBeInTheDocument();
    });
    // The tool the assistant called is surfaced as a chip.
    expect(screen.getByText(/list workflow templates/i)).toBeInTheDocument();

    // The user's message was posted to the SSE endpoint.
    expect(fetch).toHaveBeenCalledWith('/api/chat/message', expect.objectContaining({ method: 'POST' }));
  });

  it('sends a quick-action prompt without typing', async () => {
    renderChat();
    await userEvent.click(screen.getByRole('button', { name: /open the workflow assistant/i }));

    await userEvent.click(screen.getByRole('button', { name: /show me the templates/i }));

    await waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    const requestBody = JSON.parse((fetch as ReturnType<typeof vi.fn>).mock.calls[0][1].body);
    expect(requestBody.message).toBe('Show me the templates');
  });

  it('closes the panel and shows the launcher again', async () => {
    renderChat();
    await userEvent.click(screen.getByRole('button', { name: /open the workflow assistant/i }));
    expect(screen.getByText('Workflow Assistant')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /^close$/i }));

    expect(screen.queryByText('Workflow Assistant')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /open the workflow assistant/i })).toBeInTheDocument();
  });
});
