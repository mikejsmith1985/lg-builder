// ChatContext — global state and streaming logic for the conversational configurator.
//
// Now also manages per-user AI key storage so each team member's credentials persist
// in their browser's localStorage. On launch the assistant shows a user selector; selecting
// a user auto-configures the backend with their stored key (no re-entry needed) or
// shows the key setup form if they haven't connected before.

import React, { createContext, useCallback, useContext, useRef, useState } from 'react';
import { configureLlmSetup } from '../api/client';

// The assistant is a persistent right-hand dock ('panel'). 'closed' collapses it to a slim
// edge rail that reopens it; 'fullscreen' expands it over the whole viewport. There is no
// floating corner-bubble mode — the assistant is the console's ambient focal point.
export type DockMode = 'closed' | 'panel' | 'fullscreen';

export interface ChatMessage {
  role: 'user' | 'assistant';
  content: string;
  /** Names of tools the assistant invoked during this message (shown as subtle chips). */
  tools?: string[];
}

/** Which authoring surface the split-view composer is bound to (null = not authoring).
 * 'agent-config' is not an authoring target but a refresh signal: the assistant changed an
 * existing agent's configuration, so an open Agents tab should re-fetch that agent (FR-008a). */
export type AuthoringTarget = 'workflow' | 'agent' | 'agent-config';

/**
 * A live draft Flowbot produced via a tool, surfaced to the authoring split-view so the
 * right-pane composer can auto-populate ("describe → see it → approve"). The `nonce`
 * changes on every new draft so a composer effect can apply each one exactly once.
 */
export interface DraftSignal {
  kind: AuthoringTarget;
  /** Raw parsed tool result (shape depends on kind). */
  data: Record<string, unknown>;
  nonce: number;
}

/** Stored per-user in localStorage — the key is obfuscation-only (base64), not encryption. */
export interface UserConfig {
  provider: string;
  model: string;
  /** Raw API key — stored as base64 to keep it out of plain-text localStorage values. */
  keyB64: string;
}

export const TEAM_MEMBERS = ['Chuck', 'Daniel', 'John', 'Mike'] as const;
export type TeamMember = typeof TEAM_MEMBERS[number];

const CURRENT_USER_KEY = 'dbai-current-user';
const userConfigKey = (name: string) => `dbai-user-config-${name}`;

export function loadUserConfig(name: string): UserConfig | null {
  try {
    const raw = localStorage.getItem(userConfigKey(name));
    if (!raw) return null;
    return JSON.parse(raw) as UserConfig;
  } catch { return null; }
}

export function saveUserConfig(name: string, config: UserConfig): void {
  localStorage.setItem(userConfigKey(name), JSON.stringify(config));
}

export function decodeKey(config: UserConfig): string {
  try { return atob(config.keyB64); } catch { return config.keyB64; }
}

interface ChatContextValue {
  dockMode: DockMode;
  setDockMode: (mode: DockMode) => void;
  messages: ChatMessage[];
  isStreaming: boolean;
  sendMessage: (text: string) => Promise<void>;
  /** Non-null when a page has opened the split authoring view (Flowbot beside a composer). */
  authoringTarget: AuthoringTarget | null;
  /** Open the split authoring view bound to a surface — Flowbot docks beside the composer. */
  openAuthoring: (target: AuthoringTarget) => void;
  /** Close the split authoring view (returns Flowbot to its floating launcher). */
  closeAuthoring: () => void;
  /** The most recent draft Flowbot produced via a tool, for the composer to auto-populate from. */
  draftSignal: DraftSignal | null;
  /** null = no user selected yet; string = selected team member name */
  currentUser: string | null;
  /** True when no user is selected — Flowbot shows the user picker first. */
  isSelectingUser: boolean;
  /** True after user is selected but before their key is configured. */
  isOnboarding: boolean;
  /** Select a team member — auto-configures their key from localStorage if stored. */
  selectUser: (name: string) => Promise<void>;
  /** Switch to a different user — resets to user selector. */
  switchUser: () => void;
  /** Called after key setup completes — saves config for re-use next session. */
  completeOnboarding: (config?: UserConfig) => void;
}

const ChatContext = createContext<ChatContextValue | undefined>(undefined);

function splitSseFrames(buffer: string): [string[], string] {
  const parts = buffer.split('\n\n');
  const remainder = parts.pop() ?? '';
  return [parts, remainder];
}

export function ChatProvider({ children }: { children: React.ReactNode }) {
  const [dockMode, setDockMode] = useState<DockMode>('panel');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const sessionIdRef = useRef<string | null>(null);

  // Split authoring view: a page opens it (Flowbot beside a composer); draftSignal carries
  // the latest tool-produced draft so the composer can auto-populate from what Flowbot said.
  const [authoringTarget, setAuthoringTarget] = useState<AuthoringTarget | null>(null);
  const [draftSignal, setDraftSignal] = useState<DraftSignal | null>(null);
  const draftNonceRef = useRef(0);

  const openAuthoring = useCallback((target: AuthoringTarget) => {
    setAuthoringTarget(target);
  }, []);
  const closeAuthoring = useCallback(() => {
    setAuthoringTarget(null);
  }, []);

  // User selection — persisted in localStorage across sessions.
  const [currentUser, setCurrentUser] = useState<string | null>(
    () => localStorage.getItem(CURRENT_USER_KEY),
  );
  // If a user is already stored from a prior session, check if they have a saved config.
  // If they do, we auto-configure on mount (see selectUser); if not, show key setup.
  const [isOnboarding, setIsOnboarding] = useState<boolean>(() => {
    const stored = localStorage.getItem(CURRENT_USER_KEY);
    if (!stored) return true; // no user selected — will show user picker
    return loadUserConfig(stored) === null; // user selected but no saved key
  });

  const isSelectingUser = currentUser === null;

  const selectUser = useCallback(async (name: string) => {
    localStorage.setItem(CURRENT_USER_KEY, name);
    setCurrentUser(name);
    const stored = loadUserConfig(name);
    if (stored) {
      // User has been here before — silently push their key to the backend so
      // the chat endpoint can use it, then drop straight into chat.
      try {
        await configureLlmSetup(stored.provider, stored.model, decodeKey(stored));
        setIsOnboarding(false);
      } catch {
        // If the auto-configure call fails (e.g. invalid stored key), show setup.
        setIsOnboarding(true);
      }
    } else {
      setIsOnboarding(true);
    }
  }, []);

  const switchUser = useCallback(() => {
    localStorage.removeItem(CURRENT_USER_KEY);
    setCurrentUser(null);
    setIsOnboarding(true);
    setMessages([]);
    sessionIdRef.current = null;
  }, []);

  const completeOnboarding = useCallback((config?: UserConfig) => {
    if (config && currentUser) {
      saveUserConfig(currentUser, {
        ...config,
        // Ensure the key is stored as base64 — FlowbotSetup passes the raw key.
        keyB64: config.keyB64.startsWith('sk-') || config.keyB64.length > 0
          ? btoa(config.keyB64)
          : config.keyB64,
      });
    }
    setIsOnboarding(false);
  }, [currentUser]);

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

  // Map a streamed tool result into a draft signal the authoring composer can apply.
  // Only the draft/create tools carry a usable preview payload; everything else is ignored.
  const emitDraftFromToolResult = useCallback((name: string, result: string) => {
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(result) as Record<string, unknown>;
    } catch {
      return; // Non-JSON tool results (plain status strings) carry no draft.
    }
    let kind: AuthoringTarget | null = null;
    if ((name === 'draft_workflow' || name === 'save_workflow') && (parsed.draft || parsed.saved)) {
      kind = 'workflow';
    } else if (name === 'create_agent' && parsed.created_agent_id) {
      kind = 'agent';
    } else if (name === 'update_agent_config' && parsed.agent_id) {
      // The assistant changed an existing agent's config — signal the Agents tab to re-fetch it
      // so an assistant edit appears instantly and identically to an operator edit (FR-008a).
      kind = 'agent-config';
    }
    if (!kind) return;
    draftNonceRef.current += 1;
    setDraftSignal({ kind, data: parsed, nonce: draftNonceRef.current });
  }, []);

  const handleFrame = useCallback(
    (frame: string) => {
      const dataLine = frame.split('\n').find((line) => line.startsWith('data:'));
      if (!dataLine) return;
      let event: {
        type: string;
        text?: string;
        name?: string;
        message?: string;
        session_id?: string;
        result?: string;
      };
      try {
        event = JSON.parse(dataLine.slice('data:'.length).trim());
      } catch {
        return;
      }
      if (event.type === 'session' && event.session_id) {
        sessionIdRef.current = event.session_id;
      } else if (event.type === 'token' && event.text) {
        appendToAssistant(event.text);
      } else if (event.type === 'tool' && event.name) {
        noteToolUse(event.name);
      } else if (event.type === 'tool_result' && event.name && typeof event.result === 'string') {
        emitDraftFromToolResult(event.name, event.result);
      } else if (event.type === 'error' && event.message) {
        appendToAssistant(`\n\n⚠️ ${event.message}`);
      }
    },
    [appendToAssistant, noteToolUse, emitDraftFromToolResult],
  );

  const sendMessage = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed || isStreaming) return;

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
    authoringTarget,
    openAuthoring,
    closeAuthoring,
    draftSignal,
    currentUser,
    isSelectingUser,
    isOnboarding,
    selectUser,
    switchUser,
    completeOnboarding,
  };
  return <ChatContext.Provider value={value}>{children}</ChatContext.Provider>;
}

export function useChat(): ChatContextValue {
  const context = useContext(ChatContext);
  if (context === undefined) throw new Error('useChat must be used within a ChatProvider');
  return context;
}

export function useOptionalChat(): ChatContextValue | undefined {
  return useContext(ChatContext);
}
