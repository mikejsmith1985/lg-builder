// Root application component — configures client-side routing for all pages.
// First-run onboarding (connecting an AI provider) is handled chat-first by the assistant
// (see ChatProvider / ChatPanel), which auto-opens with an inline setup form when no key
// is configured — replacing the old full-screen setup wizard.
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import Layout from './components/Layout';
import Dashboard from './pages/Dashboard';
import Pipeline from './pages/Pipeline';
import BuildPipeline from './pages/BuildPipeline';
import ProductionPipeline from './pages/ProductionPipeline';
import WatcherManager from './pages/WatcherManager';
import NotificationRoutes from './pages/NotificationRoutes';
import StopEventQueue from './pages/StopEventQueue';
import Runtime from './pages/Runtime';
import Observability from './pages/Observability';
import WorkflowViewer from './pages/WorkflowViewer';
import AgentBuilder from './pages/AgentBuilder';
import RepoTestRunner from './pages/RepoTestRunner';
import LiveSession from './pages/LiveSession';
import AppsRegistry from './pages/AppsRegistry';
import UserGuide from './pages/UserGuide';
import { ChatProvider } from './contexts/ChatContext';
import { FontSizeProvider } from './contexts/FontSizeContext';
import { DevModeProvider } from './contexts/DevModeContext';
import ChatContainer from './components/chat/ChatContainer';
import FlowbotSpotlight from './components/chat/FlowbotSpotlight';

export default function App() {
  // Render the full admin console. ChatProvider wraps everything so the
  // conversational configurator (rendered as ChatContainer, overlaid above the routed
  // pages) keeps its state across navigation and dock-mode changes.
  return (
    <FontSizeProvider>
    <ChatProvider>
    <DevModeProvider>
      <BrowserRouter>
        <Layout>
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/pipeline" element={<Pipeline />} />
            <Route path="/build-pipeline" element={<BuildPipeline />} />
            <Route path="/production-pipeline" element={<ProductionPipeline />} />
            <Route path="/watchers" element={<WatcherManager />} />
            <Route path="/routes" element={<NotificationRoutes />} />
            <Route path="/approvals" element={<StopEventQueue />} />
            <Route path="/runtime" element={<Runtime />} />
            <Route path="/observability" element={<Observability />} />
            <Route path="/workflows" element={<WorkflowViewer />} />
            <Route path="/agents" element={<AgentBuilder />} />
            <Route path="/test-repo" element={<RepoTestRunner />} />
            <Route path="/live" element={<LiveSession />} />
            <Route path="/apps" element={<AppsRegistry />} />
            <Route path="/guide" element={<UserGuide />} />
          </Routes>
        </Layout>
        <FlowbotSpotlight />
        <ChatContainer />
      </BrowserRouter>
    </DevModeProvider>
    </ChatProvider>
    </FontSizeProvider>
  );
}
