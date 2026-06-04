// Tests for ChatContext — focused on the authoring split-view plumbing: a streamed
// tool_result for a drafted playbook must surface as a draftSignal the composer can apply.
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { ChatProvider, useChat } from './ChatContext';

// A tiny consumer that drives sendMessage and renders the resulting draftSignal.
function Harness() {
  const { sendMessage, draftSignal } = useChat();
  return (
    <div>
      <button onClick={() => void sendMessage('build me a triage playbook')}>send</button>
      <div data-testid="signal">
        {draftSignal ? `${draftSignal.kind}:${String(draftSignal.data.name)}` : 'none'}
      </div>
    </div>
  );
}

/** Build a fetch Response whose body streams the given SSE frames, like the chat endpoint. */
function sseResponse(frames: string[]): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const frame of frames) controller.enqueue(encoder.encode(frame));
      controller.close();
    },
  });
  return { ok: true, body: stream } as unknown as Response;
}

describe('ChatContext draft signal', () => {
  beforeEach(() => {
    localStorage.clear();
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('turns a streamed draft_playbook tool_result into a playbook draftSignal', async () => {
    const frames = [
      'data: {"type":"token","text":"Here is a triage flow."}\n\n',
      'data: {"type":"tool","name":"draft_playbook"}\n\n',
      'data: {"type":"tool_result","name":"draft_playbook","result":"{\\"draft\\":true,\\"name\\":\\"Quick Triage\\",\\"trigger\\":\\"run on triage\\",\\"description\\":\\"\\",\\"steps\\":[\\"worker_intake\\"]}"}\n\n',
      'data: {"type":"done"}\n\n',
    ];
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(sseResponse(frames));

    render(
      <ChatProvider>
        <Harness />
      </ChatProvider>,
    );

    expect(screen.getByTestId('signal').textContent).toBe('none');
    await act(async () => {
      fireEvent.click(screen.getByText('send'));
    });

    await waitFor(() => expect(screen.getByTestId('signal').textContent).toBe('playbook:Quick Triage'));
  });

  it('ignores tool_results that carry no draft (plain status strings)', async () => {
    const frames = [
      'data: {"type":"tool","name":"get_current_config"}\n\n',
      'data: {"type":"tool_result","name":"get_current_config","result":"No active configuration yet."}\n\n',
      'data: {"type":"done"}\n\n',
    ];
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(sseResponse(frames));

    render(
      <ChatProvider>
        <Harness />
      </ChatProvider>,
    );

    await act(async () => {
      fireEvent.click(screen.getByText('send'));
    });

    // No draft was produced, so the signal stays empty.
    await waitFor(() => expect(screen.getByTestId('signal').textContent).toBe('none'));
  });
});
