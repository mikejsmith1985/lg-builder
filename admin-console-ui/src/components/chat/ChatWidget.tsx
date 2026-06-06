// ChatWidget — the slim edge rail shown when the assistant dock is collapsed.
//
// Visible only when the assistant is collapsed ('closed'). It is a full-height tab pinned to
// the right edge — never a floating corner bubble — so the assistant always reads as the
// console's persistent focal point. Clicking it reopens the docked panel.

import { useChat } from '../../contexts/ChatContext';

export default function ChatWidget() {
  const { dockMode, setDockMode } = useChat();

  if (dockMode !== 'closed') return null;

  return (
    <button
      type="button"
      onClick={() => setDockMode('panel')}
      aria-label="Open assistant"
      title="Open the assistant"
      className="fixed top-0 right-0 z-50 h-full w-9 flex items-center justify-center
        bg-gray-900 border-l border-gray-800 text-gray-300 hover:text-white hover:bg-gray-800
        transition-colors"
    >
      <span className="[writing-mode:vertical-rl] rotate-180 text-xs font-medium tracking-wide">
        ✦ Assistant
      </span>
    </button>
  );
}
