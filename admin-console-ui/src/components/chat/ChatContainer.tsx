// ChatContainer — places the shared ChatPanel into the right surface for the current dock mode.
//
// Renders the slim edge rail when collapsed, and otherwise wraps a single ChatPanel instance in
// the docked side-panel (default) or full-screen container. Keeping one ChatPanel instance (only
// the wrapper styling changes) means the transcript and composer survive dock-mode switches.

import { useChat } from '../../contexts/ChatContext';
import ChatWidget from './ChatWidget';
import ChatPanel from './ChatPanel';

export default function ChatContainer() {
  const { dockMode, isOnboarding, authoringTarget } = useChat();

  // While a page hosts the split authoring view, that page renders its own embedded
  // ChatPanel beside the composer — so the global container steps aside to avoid a
  // duplicate assistant surface.
  if (authoringTarget) {
    return null;
  }

  if (dockMode === 'closed') {
    return <ChatWidget />;
  }

  if (dockMode === 'fullscreen') {
    // Full-screen chat: the assistant takes the whole viewport, centered on a comfortable column.
    return (
      <div className="fixed inset-0 z-50 bg-gray-950 flex items-stretch justify-center">
        <div className="w-full max-w-3xl h-full border-x border-gray-800">
          <ChatPanel />
        </div>
      </div>
    );
  }

  // Docked panel (default) — pinned full-height on the right. The Layout reserves space for it
  // so page content sits beside it, not under it. A spring entrance + breathing glow during
  // onboarding makes the panel visually "pop" above the spotlight backdrop.
  return (
    <div
      className="fixed top-0 right-0 z-50 h-full w-full sm:w-[420px] shadow-2xl border-l border-gray-800"
      style={
        isOnboarding
          ? {
              animation: 'flowbotEnter 0.45s cubic-bezier(0.34, 1.56, 0.64, 1) both, flowbotGlow 2.5s ease-in-out 0.45s infinite',
            }
          : undefined
      }
    >
      <ChatPanel />
    </div>
  );
}
