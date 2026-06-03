// Tests for Flowbot — user selector on launch, then key-setup onboarding, then chat.
// The flow is now: UserSelector → FlowbotSetup (if no stored key) → chat.

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ChatProvider } from '../../contexts/ChatContext';
import ChatContainer from './ChatContainer';

vi.mock('../../api/client', () => ({
  configureLlmSetup: vi.fn().mockResolvedValue(undefined),
  getAvailableModels: vi.fn().mockResolvedValue({ models: ['claude-sonnet-4-6'], errorMessage: null }),
  testLlmConnection: vi.fn().mockResolvedValue({ success: true, message: 'ok' }),
}));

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

/** Click a team-member button to get past the user selector. */
async function pickUser(name = 'Mike') {
  await userEvent.click(screen.getByRole('button', { name: new RegExp(name, 'i') }));
}

/** Skip onboarding after picking a user. */
async function skipOnboarding() {
  await userEvent.click(screen.getByRole('button', { name: /skip for now/i }));
}

describe('Flowbot chat', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(sseResponse(STREAMED_REPLY)));
    localStorage.clear();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('always opens to the user selector on launch', () => {
    renderChat();
    // Should show team member buttons before anything else.
    expect(screen.getByRole('button', { name: /chuck/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /daniel/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /john/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /mike/i })).toBeInTheDocument();
    // Key setup and chat composer are not shown yet.
    expect(screen.queryByPlaceholderText(/paste your key/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/message flowbot/i)).not.toBeInTheDocument();
  });

  it('shows key setup after picking a user (no stored config)', async () => {
    renderChat();
    await pickUser('Mike');
    expect(await screen.findByPlaceholderText(/paste your key/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /skip for now/i })).toBeInTheDocument();
  });

  it('streams an assistant reply and shows the tools it used', async () => {
    renderChat();
    await pickUser('Mike');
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
    await pickUser('Mike');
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

    expect(screen.queryAllByText('Flowbot')).toHaveLength(0);
    expect(screen.getByRole('button', { name: /open flowbot/i })).toBeInTheDocument();
  });

  it('completes onboarding: load live models, connect, then chat is enabled', async () => {
    const { getAvailableModels, configureLlmSetup, testLlmConnection } = await import('../../api/client');

    renderChat();
    await pickUser('Mike');

    await userEvent.type(screen.getByPlaceholderText(/paste your key/i), 'sk-test-key');
    await userEvent.click(screen.getByRole('button', { name: /load models/i }));

    await waitFor(() => expect(getAvailableModels).toHaveBeenCalledWith('anthropic', 'sk-test-key'));
    await userEvent.click(screen.getByRole('button', { name: /connect & start/i }));

    await waitFor(() => {
      expect(configureLlmSetup).toHaveBeenCalledWith('anthropic', 'claude-sonnet-4-6', 'sk-test-key');
      expect(testLlmConnection).toHaveBeenCalled();
    });
    expect(await screen.findByLabelText(/message flowbot/i)).toBeInTheDocument();
  });
});
