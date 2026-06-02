// ChatContainer — places the shared ChatPanel into the right surface for the current dock mode.
//
// Renders the floating launcher when closed, and otherwise wraps a single ChatPanel instance in
// the float / side-panel / full-screen container. Keeping one ChatPanel instance (only the
// wrapper styling changes) means the transcript and composer survive dock-mode switches.

import { useChat } from '../../contexts/ChatContext';
import ChatWidget from './ChatWidget';
import ChatPanel from './ChatPanel';

const CONTAINER_CLASS_BY_MODE: Record<string, string> = {
  float:
    'fixed bottom-6 right-6 z-50 w-[400px] h-[600px] max-h-[85vh] rounded-xl shadow-2xl border border-gray-800 overflow-hidden',
  panel:
    'fixed top-0 right-0 z-50 h-full w-full sm:w-[420px] shadow-2xl border-l border-gray-800',
  fullscreen: 'fixed inset-0 z-50',
};

export default function ChatContainer() {
  const { dockMode } = useChat();

  if (dockMode === 'closed') {
    return <ChatWidget />;
  }

  if (dockMode === 'fullscreen') {
    return (
      <div className="fixed inset-0 z-50 bg-gray-950/80 backdrop-blur-sm flex items-stretch justify-center">
        <div className="w-full max-w-4xl h-full">
          <ChatPanel />
        </div>
      </div>
    );
  }

  return (
    <div className={CONTAINER_CLASS_BY_MODE[dockMode]}>
      <ChatPanel />
    </div>
  );
}
