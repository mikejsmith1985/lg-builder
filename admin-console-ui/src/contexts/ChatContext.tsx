// ChatContext — global state and streaming logic for the conversational configurator.
//
// The chat state (dock mode, session id, message list, streaming flag, and the send action)
// lives at the application root so it survives the widget being opened, closed, or moved
// between dock modes (float / panel / fullscreen). Components read it via the useChat hook.
//
// sendMessage POSTs to the SSE endpoint /api/chat/message and consumes the Server-Sent-Events
// stream, appending assistant text token by token as it arrives.

import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { getSetupStatus } from '../api/client';

export type DockMode = 'closed' | 'float' | 'panel' | 'fullscreen';

export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  /** Names of tools the assistant invoked during this message (shown as subtle chips). */
  tools?: string[];
}

interface ChatContextValue {
  dockMode: DockMode;
  setDockMode: (mode: DockMode) => void;
  messages: ChatMessage[];
  isStreaming: boolean;
  sendMessage: (text: string) => Promise<void>;
  /** True until an LLM provider key is configured — drives the inline onboarding setup form. */
  isOnboarding: boolean;
  /** Call after the operator finishes the inline setup so Flowbot switches to normal chat. */
  completeOnboarding: () => void;
}

// Opened-once-per-session guard so Flowbot doesn't re-pop on every navigation.
const ONBOARDING_OPENED_KEY = 'flowbot-onboarding-opened';

const ChatContext = createContext<ChatContextValue | undefined>(undefined);

/** Parse the complete SSE frames currently in the buffer, returning [frames, remainder]. */
function splitSseFrames(buffer: string): [string[], string] {
  const parts = buffer.split('\n\n');
  const remainder = parts.pop() ?? '';
  return [parts, remainder];
}

export function ChatProvider({ children }: { children: React.ReactNode }) {
  const [dockMode, setDockMode] = useState<DockMode>('closed');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [isOnboarding, setIsOnboarding] = useState(false);
  // The server assigns a session id on the first turn; subsequent turns reuse it for continuity.
  const sessionIdRef = useRef<string | null>(null);

  // On first load, if no AI provider key is configured yet, mark onboarding and pop Flowbot
  // open (once per session) so the operator is walked through connecting a provider — chat-first,
  // replacing the old full-screen setup wizard. Failures are ignored (assume configured).
  useEffect(() => {
    let isCancelled = false;
    getSetupStatus()
      .then(({ setupRequired }) => {
        if (isCancelled || !setupRequired) return;
        setIsOnboarding(true);
        if (!sessionStorage.getItem(ONBOARDING_OPENED_KEY)) {
          sessionStorage.setItem(ONBOARDING_OPENED_KEY, '1');
          setDockMode('float');
        }
      })
      .catch(() => {
        /* status endpoint unavailable — don't block the app, assume configured */
      });
    return () => {
      isCancelled = true;
    };
  }, []);

  const completeOnboarding = useCallback(() => setIsOnboarding(false), []);

  /** Append text to the in-flight assistant message (the last message in the list). */
  const appendToAssistant = useCallback((text: string) => {
    setMessages((previous) => {
      const next = [...previous];
      const last = next[next.length - 1];
      if (last && last.role === 'assistant') {
        next[next.length - 1] = { ...last, content: last.content + text };
      }
      return next;
    });
  }, []);

  const noteToolUse = useCallback((toolName: string) => {
    setMessages((previous) => {
      const next = [...previous];
      const last = next[next.length - 1];
      if (last && last.role === 'assistant') {
        next[next.length - 1] = { ...last, tools: [...(last.tools ?? []), toolName] };
      }
      return next;
    });
  }, []);

  const handleFrame = useCallback(
    (frame: string) => {
      const dataLine = frame.split('\n').find((line) => line.startsWith('data:'));
      if (!dataLine) return;
      let event: { type: string; text?: string; name?: string; message?: string; session_id?: string };
      try {
        event = JSON.parse(dataLine.slice('data:'.length).trim());
      } catch {
        return; // ignore malformed frame
      }
      if (event.type === 'session' && event.session_id) {
        sessionIdRef.current = event.session_id;
      } else if (event.type === 'token' && event.text) {
        appendToAssistant(event.text);
      } else if (event.type === 'tool' && event.name) {
        noteToolUse(event.name);
      } else if (event.type === 'error' && event.message) {
        appendToAssistant(`\n\n⚠️ ${event.message}`);
      }
    },
    [appendToAssistant, noteToolUse],
  );

  const sendMessage = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || isStreaming) return;

      // Optimistically render the user's message and an empty assistant bubble to fill in.
      setMessages((previous) => [
        ...previous,
        { role: 'user', content: trimmed },
        { role: 'assistant', content: '' },
      ]);
      setIsStreaming(true);

      try {
        const response = await fetch('/api/chat/message', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ message: trimmed, session_id: sessionIdRef.current }),
        });
        if (!response.ok || !response.body) {
          appendToAssistant('⚠️ The assistant is unavailable right now. Please try again.');
          return;
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        // eslint-disable-next-line no-constant-condition
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const [frames, remainder] = splitSseFrames(buffer);
          buffer = remainder;
          for (const frame of frames) handleFrame(frame);
        }
        // Flush any trailing frame left in the buffer.
        if (buffer.trim()) handleFrame(buffer);
      } catch {
        appendToAssistant('⚠️ The connection was interrupted. Please try again.');
      } finally {
        setIsStreaming(false);
      }
    },
    [appendToAssistant, handleFrame, isStreaming],
  );

  const value: ChatContextValue = {
    dockMode,
    setDockMode,
    messages,
    isStreaming,
    sendMessage,
    isOnboarding,
    completeOnboarding,
  };
  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>;
}

/** Access the conversational configurator state and actions. Must be used within ChatProvider. */
export function useChat(): ChatContextValue {
  const context = useContext(ChatContext);
  if (context === undefined) {
    throw new Error('useChat must be used within a ChatProvider');
  }
  return context;
}

/** Like useChat, but returns undefined instead of throwing when there is no provider.
 *  Used by Layout, which only needs the dock mode for its margin and is also rendered
 *  standalone (e.g. in tests) without the chat provider. */
export function useOptionalChat(): ChatContextValue | undefined {
  return useContext(ChatContext);
}
