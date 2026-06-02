// Root application component — configures client-side routing for all pages.
// On mount, GET /api/setup/status is checked; if setup_required is true the
// full app is replaced with <SetupWizard> until the user completes first-run
// configuration. Existing users with a key already configured see no change.
import { useState, useEffect } from 'react';
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import Layout from './components/Layout';
import Dashboard from './pages/Dashboard';
import Pipeline from './pages/Pipeline';
import BuildPipeline from './pages/BuildPipeline';
import ProductionPipeline from './pages/ProductionPipeline';
import WorkflowEditor from './pages/WorkflowEditor';
import WatcherManager from './pages/WatcherManager';
import NotificationRoutes from './pages/NotificationRoutes';
import StopEventQueue from './pages/StopEventQueue';
import Runtime from './pages/Runtime';
import Observability from './pages/Observability';
import DiagramViewer from './pages/DiagramViewer';
import UserGuide from './pages/UserGuide';
import { ChatProvider } from './contexts/ChatContext';
import ChatContainer from './components/chat/ChatContainer';
// @ts-ignore — JSX component without type declarations
import SetupWizard from './components/SetupWizard';

// ── Setup-status check ────────────────────────────────────────────────────

type SetupState = 'checking' | 'required' | 'done';

export default function App() {
  const [setupState, setSetupState] = useState<SetupState>('checking');

  useEffect(() => {
    let cancelled = false;

    fetch('/api/setup/status')
      .then((res) => res.json())
      .then((data: { setup_required?: boolean }) => {
        if (cancelled) return;
        setSetupState(data.setup_required === true ? 'required' : 'done');
      })
      .catch(() => {
        // If the endpoint is missing / network error, assume setup is not required
        // so existing deployments without the endpoint are unaffected.
        if (!cancelled) setSetupState('done');
      });

    return () => { cancelled = true; };
  }, []);

  // While waiting for the status response, render nothing (avoids a flash of
  // the full app on a first-run instance).
  if (setupState === 'checking') return null;

  // First-run: show only the wizard until onComplete fires.
  if (setupState === 'required') {
    return <SetupWizard onComplete={() => setSetupState('done')} />;
  }

  // Normal path — render the full admin console. ChatProvider wraps everything so the
  // conversational configurator (rendered as ChatContainer, overlaid above the routed
  // pages) keeps its state across navigation and dock-mode changes.
  return (
    <ChatProvider>
      <BrowserRouter>
        <Layout>
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/pipeline" element={<Pipeline />} />
            <Route path="/build-pipeline" element={<BuildPipeline />} />
            <Route path="/production-pipeline" element={<ProductionPipeline />} />
            <Route path="/rules" element={<WorkflowEditor />} />
            <Route path="/watchers" element={<WatcherManager />} />
            <Route path="/routes" element={<NotificationRoutes />} />
            <Route path="/approvals" element={<StopEventQueue />} />
            <Route path="/runtime" element={<Runtime />} />
            <Route path="/observability" element={<Observability />} />
            <Route path="/diagrams" element={<DiagramViewer />} />
            <Route path="/guide" element={<UserGuide />} />
          </Routes>
        </Layout>
        <ChatContainer />
      </BrowserRouter>
    </ChatProvider>
  );
}
