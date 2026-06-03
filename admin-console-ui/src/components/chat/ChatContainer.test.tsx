// Tests for Flowbot — the floating launcher, opening the panel, streaming an assistant reply
// over a mocked SSE response, tool chips, closing, and the chat-first onboarding flow.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ChatProvider } from '../../contexts/ChatContext';
import ChatContainer from './ChatContainer';

// The provider checks setup status on mount; default to "configured" so most tests start in
// normal chat mode. Onboarding tests override getSetupStatus per-test.
vi.mock('../../api/client', () => ({
  getSetupStatus: vi.fn().mockResolvedValue({ setupRequired: false }),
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

describe('Flowbot chat', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(sseResponse(STREAMED_REPLY)));
    sessionStorage.clear(); // reset the once-per-session onboarding auto-open guard
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it('shows the Flowbot launcher and opens the panel on click', async () => {
    renderChat();
    const launcher = screen.getByRole('button', { name: /open flowbot/i });
    await userEvent.click(launcher);
    // "Flowbot" appears in both the header and the welcome blurb.
    expect(screen.getAllByText('Flowbot').length).toBeGreaterThan(0);
  });

  it('streams an assistant reply and shows the tools it used', async () => {
    renderChat();
    await userEvent.click(screen.getByRole('button', { name: /open flowbot/i }));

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
    await userEvent.click(screen.getByRole('button', { name: /open flowbot/i }));

    await userEvent.click(screen.getByRole('button', { name: /show me the workflow templates/i }));

    await waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    const requestBody = JSON.parse((fetch as ReturnType<typeof vi.fn>).mock.calls[0][1].body);
    expect(requestBody.message).toBe('Show me the workflow templates');
  });

  it('closes the panel and shows the launcher again', async () => {
    renderChat();
    await userEvent.click(screen.getByRole('button', { name: /open flowbot/i }));
    expect(screen.getAllByText('Flowbot').length).toBeGreaterThan(0);

    await userEvent.click(screen.getByRole('button', { name: /^close$/i }));

    // Panel gone: no "Flowbot" text remains (only the launcher button, by aria-label).
    expect(screen.queryAllByText('Flowbot')).toHaveLength(0);
    expect(screen.getByRole('button', { name: /open flowbot/i })).toBeInTheDocument();
  });

  it('auto-opens with the inline setup form when no AI key is configured', async () => {
    const { getSetupStatus } = await import('../../api/client');
    vi.mocked(getSetupStatus).mockResolvedValueOnce({ setupRequired: true });

    renderChat();

    // Flowbot pops open on its own and shows the onboarding setup, not the composer.
    expect(await screen.findByText(/connect an AI provider/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Anthropic' })).toBeInTheDocument();
    expect(screen.queryByLabelText(/message flowbot/i)).not.toBeInTheDocument();
  });

  it('completes onboarding: load live models, connect, then chat is enabled', async () => {
    const { getSetupStatus, getAvailableModels, configureLlmSetup, testLlmConnection } = await import('../../api/client');
    vi.mocked(getSetupStatus).mockResolvedValueOnce({ setupRequired: true });

    renderChat();
    await screen.findByText(/connect an AI provider/i);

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
