// Tests for Flowbot — chat-first onboarding (always opens on launch), skipping onboarding
// into normal chat, streaming an assistant reply over a mocked SSE response, tool chips,
// quick actions, closing/reopening, and completing the inline provider setup.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ChatProvider } from '../../contexts/ChatContext';
import ChatContainer from './ChatContainer';

// FlowbotSetup (the inline onboarding form) calls these; default them to success.
vi.mock('../../api/client', () => ({
  getAvailableModels: vi.fn().mockResolvedValue({ models: ['claude-sonnet-4-6'], errorMessage: null }),
  configureLlmSetup: vi.fn().mockResolvedValue(undefined),
  testLlmConnection: vi.fn().mockResolvedValue({ success: true, message: 'ok' }),
}));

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

/** Dismiss the always-on onboarding to reach the normal chat composer. */
async function skipOnboarding() {
  await userEvent.click(screen.getByRole('button', { name: /skip for now/i }));
}

describe('Flowbot chat', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(sseResponse(STREAMED_REPLY)));
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it('always opens to the inline onboarding setup on launch', () => {
    renderChat();
    // Flowbot is open on mount showing the setup form — not a launcher, not the composer.
    expect(screen.getByRole('button', { name: 'Anthropic' })).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/paste your key/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /skip for now/i })).toBeInTheDocument();
    expect(screen.queryByLabelText(/message flowbot/i)).not.toBeInTheDocument();
  });

  it('streams an assistant reply and shows the tools it used', async () => {
    renderChat();
    await skipOnboarding();

    const input = screen.getByLabelText(/message flowbot/i);
    await userEvent.type(input, 'show templates');
    await userEvent.click(screen.getByRole('button', { name: /^send$/i }));

    await waitFor(() => {
      expect(screen.getByText(/here are your templates\./i)).toBeInTheDocument();
    });
    expect(screen.getByText(/list workflow templates/i)).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith('/api/chat/message', expect.objectContaining({ method: 'POST' }));
  });

  it('sends a quick-action prompt without typing', async () => {
    renderChat();
    await skipOnboarding();

    await userEvent.click(screen.getByRole('button', { name: /show me the workflow templates/i }));

    await waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    const requestBody = JSON.parse((fetch as ReturnType<typeof vi.fn>).mock.calls[0][1].body);
    expect(requestBody.message).toBe('Show me the workflow templates');
  });

  it('closes the panel and shows the launcher again', async () => {
    renderChat();
    expect(screen.getAllByText('Flowbot').length).toBeGreaterThan(0);

    await userEvent.click(screen.getByRole('button', { name: /^close$/i }));

    // Panel gone: no "Flowbot" text remains (only the launcher button, by aria-label).
    expect(screen.queryAllByText('Flowbot')).toHaveLength(0);
    expect(screen.getByRole('button', { name: /open flowbot/i })).toBeInTheDocument();
  });

  it('completes onboarding: load live models, connect, then chat is enabled', async () => {
    const { getAvailableModels, configureLlmSetup, testLlmConnection } = await import('../../api/client');

    renderChat();

    await userEvent.type(screen.getByPlaceholderText(/paste your key/i), 'sk-test-key');
    await userEvent.click(screen.getByRole('button', { name: /load models/i }));

    // The live model list drives the dropdown (no hardcoded models).
    await waitFor(() => expect(getAvailableModels).toHaveBeenCalledWith('anthropic', 'sk-test-key'));
    await userEvent.click(screen.getByRole('button', { name: /connect & start/i }));

    await waitFor(() => {
      expect(configureLlmSetup).toHaveBeenCalledWith('anthropic', 'claude-sonnet-4-6', 'sk-test-key');
      expect(testLlmConnection).toHaveBeenCalled();
    });
    // After connecting, onboarding ends and the normal composer appears.
    expect(await screen.findByLabelText(/message flowbot/i)).toBeInTheDocument();
  });
});
