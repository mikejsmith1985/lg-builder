// ChatPanel — the conversational configurator UI, shared across all dock modes.
//
// Renders the message transcript (assistant replies as markdown), a streaming indicator,
// quick-action chips, the composer, and a header with dock-mode switcher buttons. It reads
// all state from ChatContext so the same instance works whether floating, docked, or full screen.

import React, { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { useChat, type DockMode } from '../../contexts/ChatContext';
import FlowbotSetup from './FlowbotSetup';
import UserSelector from './UserSelector';

const QUICK_ACTIONS = [
  'What can you help me with?',
  'How does the review queue work?',
  'Show me the workflow templates',
  'Help me set up a software delivery workflow',
];

function ModeButton({
  label,
  isActive,
  onClick,
  children,
}: {
  label: string;
  isActive?: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className={`p-1.5 rounded-md text-sm transition-colors ${
        isActive
          ? 'bg-cyan-500/20 text-cyan-300'
          : 'text-gray-400 hover:text-gray-100 hover:bg-gray-700'
      }`}
    >
      {children}
    </button>
  );
}

export default function ChatPanel() {
  const { dockMode, setDockMode, messages, isStreaming, sendMessage, isOnboarding, isSelectingUser, currentUser, completeOnboarding, switchUser } = useChat();
  const [draft, setDraft] = useState('');
  const transcriptEndRef = useRef<HTMLDivElement>(null);

  // Keep the latest message in view as tokens stream in. Guarded with optional call because
  // jsdom (test environment) does not implement scrollIntoView.
  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView?.({ behavior: 'smooth' });
  }, [messages]);

  const handleSend = () => {
    const text = draft;
    setDraft('');
    void sendMessage(text);
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      handleSend();
    }
  };

  const switchTo = (mode: DockMode) => () => setDockMode(mode);

  return (
    <div className="flex flex-col h-full bg-gray-900 text-gray-100 rounded-[inherit] overflow-hidden">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3 border-b border-gray-800 bg-gray-900">
        <div className="flex items-center gap-2">
          <span className="w-6 h-6 rounded-md bg-gradient-to-br from-cyan-500 to-indigo-600 flex items-center justify-center text-xs">🤖</span>
          <span className="text-sm font-semibold">Flowbot</span>
          {currentUser && (
            <span className="text-xs text-gray-500">
              · {currentUser}
              <button
                type="button"
                onClick={switchUser}
                className="ml-1.5 text-cyan-600 hover:text-cyan-400 transition-colors"
                title="Switch user"
              >
                switch
              </button>
            </span>
          )}
        </div>
        <div className="flex items-center gap-0.5">
          <ModeButton label="Floating window" isActive={dockMode === 'float'} onClick={switchTo('float')}>▢</ModeButton>
          <ModeButton label="Dock to side" isActive={dockMode === 'panel'} onClick={switchTo('panel')}>⬓</ModeButton>
          <ModeButton label="Full screen" isActive={dockMode === 'fullscreen'} onClick={switchTo('fullscreen')}>⛶</ModeButton>
          <ModeButton label="Close" onClick={switchTo('closed')}>✕</ModeButton>
        </div>
      </div>

      {/* Transcript */}
      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
        {isSelectingUser && (
          <UserSelector />
        )}
        {!isSelectingUser && isOnboarding && (
          <div className="text-sm text-gray-300 space-y-3">
            <p>
              👋 Hi <span className="font-semibold text-cyan-300">{currentUser}</span>! I'm{' '}
              <span className="font-semibold text-gray-100">Flowbot</span> — connect your own AI
              provider key and I can help with anything in this console.
            </p>
            <FlowbotSetup onComplete={completeOnboarding} />
            <button
              type="button"
              onClick={() => completeOnboarding()}
              className="text-xs text-gray-500 hover:text-gray-300 underline transition-colors"
            >
              Skip for now
            </button>
          </div>
        )}
        {!isSelectingUser && !isOnboarding && messages.length === 0 && (
          <div className="text-sm text-gray-400">
            <p className="mb-3">
              Hi, I'm <span className="font-semibold text-gray-200">Flowbot</span> 🤖 — I help with everything
              here. Ask how any feature works, or have me set up your workflow.
            </p>
            <div className="flex flex-wrap gap-2">
              {QUICK_ACTIONS.map((action) => (
                <button
                  key={action}
                  type="button"
                  onClick={() => void sendMessage(action)}
                  className="text-xs px-3 py-1.5 bg-gray-800 border border-gray-700 text-gray-300 rounded-full hover:bg-gray-700 transition-colors"
                >
                  {action}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((message, index) => (
          <div
            key={index}
            className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}
          >
            <div
              className={`max-w-[85%] rounded-xl px-3 py-2 text-sm ${
                message.role === 'user'
                  ? 'bg-cyan-500 text-gray-950'
                  : 'bg-gray-800 text-gray-100'
              }`}
            >
              {message.role === 'assistant' ? (
                <div className="prose prose-invert prose-sm max-w-none break-words">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {message.content || (isStreaming ? '…' : '')}
                  </ReactMarkdown>
                  {message.tools && message.tools.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {message.tools.map((tool, toolIndex) => (
                        <span
                          key={toolIndex}
                          className="text-[10px] uppercase tracking-wide text-cyan-300/80 bg-cyan-500/10 px-2 py-0.5 rounded"
                        >
                          ⚙ {tool.replace(/_/g, ' ')}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <span className="whitespace-pre-wrap break-words">{message.content}</span>
              )}
            </div>
          </div>
        ))}

        {isStreaming && (
          <div className="flex justify-start" aria-label="Assistant is typing">
            <div className="flex gap-1 px-3 py-2">
              <span className="w-1.5 h-1.5 bg-gray-500 rounded-full animate-bounce [animation-delay:-0.3s]" />
              <span className="w-1.5 h-1.5 bg-gray-500 rounded-full animate-bounce [animation-delay:-0.15s]" />
              <span className="w-1.5 h-1.5 bg-gray-500 rounded-full animate-bounce" />
            </div>
          </div>
        )}
        <div ref={transcriptEndRef} />
      </div>

      {/* Composer — hidden during onboarding until a provider is connected. */}
      {!isOnboarding && (
        <div className="border-t border-gray-800 p-3">
          <div className="flex items-end gap-2">
            <textarea
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={handleKeyDown}
              rows={1}
              placeholder="Ask Flowbot anything…"
              aria-label="Message Flowbot"
              className="flex-1 resize-none rounded-lg bg-gray-800 border border-gray-700 px-3 py-2 text-sm text-gray-100 placeholder-gray-500 focus:outline-none focus:border-cyan-500 max-h-32"
            />
            <button
              type="button"
              onClick={handleSend}
              disabled={isStreaming || !draft.trim()}
              className="px-3 py-2 rounded-lg text-sm font-semibold bg-cyan-500 hover:bg-cyan-400 text-gray-950 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              Send
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
