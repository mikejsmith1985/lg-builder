// ChatContainer — places the shared ChatPanel into the right surface for the current dock mode.
//
// Renders the floating launcher when closed, and otherwise wraps a single ChatPanel instance in
// the float / side-panel / full-screen container. Keeping one ChatPanel instance (only the
// wrapper styling changes) means the transcript and composer survive dock-mode switches.

import { useChat } from '../../contexts/ChatContext';
import ChatWidget from './ChatWidget';
import ChatPanel from './ChatPanel';
import WorkflowEditor from '../../pages/WorkflowEditor';

export default function ChatContainer() {
  const { dockMode, messages, isStreaming, isOnboarding } = useChat();

  if (dockMode === 'closed') {
    return <ChatWidget />;
  }

  if (dockMode === 'fullscreen') {
    // Split view: chat on the left, a live Workflow Builder preview on the right so the
    // operator watches the configuration change as the assistant applies it. The preview
    // re-mounts (and re-fetches) at the end of each turn — keyed by message count + the
    // streaming flag — so it reflects whatever the assistant just changed.
    const previewRefreshKey = `${messages.length}-${isStreaming ? 'streaming' : 'idle'}`;
    return (
      <div className="fixed inset-0 z-50 bg-gray-950 flex items-stretch">
        <div className="w-full max-w-xl h-full border-r border-gray-800 shrink-0">
          <ChatPanel />
        </div>
        <div className="flex-1 h-full overflow-auto bg-gray-950 p-6">
          <div className="mb-4 text-xs uppercase tracking-wider text-gray-500">Live preview — Workflow Builder</div>
          <WorkflowEditor key={previewRefreshKey} />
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
