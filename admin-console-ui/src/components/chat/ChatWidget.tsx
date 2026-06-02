// ChatWidget — the floating launcher button for the conversational configurator.
//
// Visible only when the chat is closed; clicking it opens the assistant in floating mode.

import { useChat } from '../../contexts/ChatContext';

export default function ChatWidget() {
  const { dockMode, setDockMode } = useChat();

  if (dockMode !== 'closed') return null;

  return (
    <button
      type="button"
      onClick={() => setDockMode('float')}
      aria-label="Open the workflow assistant"
      title="Workflow Assistant"
      className="fixed bottom-6 right-6 z-50 w-14 h-14 rounded-full flex items-center justify-center
        bg-gradient-to-br from-cyan-500 to-indigo-600 text-white text-xl shadow-2xl shadow-cyan-500/30
        hover:scale-105 transition-transform"
    >
      ✨
    </button>
  );
}
