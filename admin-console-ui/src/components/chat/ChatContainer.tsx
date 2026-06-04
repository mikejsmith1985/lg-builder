// ChatContainer — places the shared ChatPanel into the right surface for the current dock mode.
//
// Renders the floating launcher when closed, and otherwise wraps a single ChatPanel instance in
// the float / side-panel / full-screen container. Keeping one ChatPanel instance (only the
// wrapper styling changes) means the transcript and composer survive dock-mode switches.

import { useChat } from '../../contexts/ChatContext';
import ChatWidget from './ChatWidget';
import ChatPanel from './ChatPanel';

export default function ChatContainer() {
  const { dockMode, isOnboarding, authoringTarget } = useChat();

  // While a page hosts the split authoring view, that page renders its own embedded
  // ChatPanel beside the composer — so the global container steps aside to avoid a
  // duplicate Flowbot surface.
  if (authoringTarget) {
    return null;
  }

  if (dockMode === 'closed') {
    return <ChatWidget />;
  }

  if (dockMode === 'fullscreen') {
    // Full-screen chat: Flowbot takes the whole viewport, centered on a comfortable column.
    // (The previous split view rendered a live Workflow Builder preview alongside the chat;
    // that builder surface has been removed, so full-screen is now a focused chat-only view.)
    return (
      <div className="fixed inset-0 z-50 bg-gray-950 flex items-stretch justify-center">
        <div className="w-full max-w-3xl h-full border-x border-gray-800">
          <ChatPanel />
        </div>
      </div>
    );
  }

  // float / panel — add a spring entrance + breathing glow during onboarding so the
  // panel visually "pops" above the spotlight backdrop.
  const baseClass =
    dockMode === 'float'
      ? 'fixed bottom-6 right-6 z-50 w-[400px] h-[600px] max-h-[85vh] rounded-xl shadow-2xl border border-gray-800 overflow-hidden'
      : 'fixed top-0 right-0 z-50 h-full w-full sm:w-[420px] shadow-2xl border-l border-gray-800';

  return (
    <div
      className={baseClass}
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
