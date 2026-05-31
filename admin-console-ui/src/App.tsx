// Root application component — configures client-side routing for all pages
import { BrowserRouter, Routes, Route } from 'react-router-dom';
import Layout from './components/Layout';
import Dashboard from './pages/Dashboard';
import BuildPipeline from './pages/BuildPipeline';
import ProductionPipeline from './pages/ProductionPipeline';
import WorkflowEditor from './pages/WorkflowEditor';
import WatcherManager from './pages/WatcherManager';
import NotificationRoutes from './pages/NotificationRoutes';
import StopEventQueue from './pages/StopEventQueue';
import Runtime from './pages/Runtime';
import Observability from './pages/Observability';
import DiagramViewer from './pages/DiagramViewer';

export default function App() {
  return (
    <BrowserRouter>
      <Layout>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/build-pipeline" element={<BuildPipeline />} />
          <Route path="/production-pipeline" element={<ProductionPipeline />} />
          <Route path="/rules" element={<WorkflowEditor />} />
          <Route path="/watchers" element={<WatcherManager />} />
          <Route path="/routes" element={<NotificationRoutes />} />
          <Route path="/approvals" element={<StopEventQueue />} />
          <Route path="/runtime" element={<Runtime />} />
          <Route path="/observability" element={<Observability />} />
          <Route path="/diagrams" element={<DiagramViewer />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  );
}
