// Tests for the assistant dock — user selector on launch, then key-setup onboarding, then chat.
// The flow is now: UserSelector → key setup (if no stored key) → chat.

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

describe('Assistant chat', () => {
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
    expect(screen.queryByLabelText(/message the assistant/i)).not.toBeInTheDocument();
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

    const input = screen.getByLabelText(/message the assistant/i);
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

  it('collapses the docked panel to the edge rail and can reopen it', async () => {
    renderChat();
    // Docked by default — the header collapse control is present.
    const collapse = screen.getByRole('button', { name: /collapse/i });
    expect(collapse).toBeInTheDocument();

    await userEvent.click(collapse);

    // Panel is gone (its header collapse control too); only the reopen rail remains.
    expect(screen.queryByRole('button', { name: /collapse/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /open assistant/i })).toBeInTheDocument();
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
    expect(await screen.findByLabelText(/message the assistant/i)).toBeInTheDocument();
  });

  it('reads an attached workflow spec file into the composer as a build request', async () => {
    renderChat();
    await pickUser('Mike');
    await skipOnboarding();

    const specFile = new File(['graph TD; A-->B'], 'workflow.mmd', { type: 'text/plain' });
    await userEvent.upload(screen.getByLabelText(/attach a workflow spec/i), specFile);

    await waitFor(() => {
      const composer = screen.getByLabelText(/message the assistant/i) as HTMLTextAreaElement;
      expect(composer.value).toContain('graph TD; A-->B');
      expect(composer.value).toMatch(/build the agents and playbook/i);
    });
  });
});
