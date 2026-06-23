// Root application component — configures client-side routing for all pages.
// Routes are generated from the declarative nav model (components/nav/navModel): each section
// becomes a parent route whose views are nested child routes rendered inside a SectionShell,
// and every legacy flat path redirects to its new owning view so old bookmarks keep working.
// First-run onboarding (connecting an AI provider) is handled chat-first by the assistant
// (see ChatProvider / ChatPanel), which auto-opens with an inline setup form when no key
// is configured — replacing the old full-screen setup wizard.
import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import Layout from './components/Layout';
import SectionShell from './pages/shells/SectionShell';
import UserGuide from './pages/UserGuide';
import { NAV_SECTIONS, ROUTE_REDIRECTS, isSingleView } from './components/nav/navModel';
import { ChatProvider } from './contexts/ChatContext';
import { FontSizeProvider } from './contexts/FontSizeContext';
import { DevModeProvider } from './contexts/DevModeContext';
import ChatContainer from './components/chat/ChatContainer';
import FlowbotSpotlight from './components/chat/FlowbotSpotlight';

// The console's landing destination — Monitor's default view (work-item status).
export const HOME_PATH = '/monitor/pipeline';

/**
 * The console's route table, generated from the nav model. Exported (without a router) so it
 * can be mounted inside any router — BrowserRouter in the app, MemoryRouter in tests.
 */
export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<Navigate to={HOME_PATH} replace />} />

      {NAV_SECTIONS.map((section) => {
        // A single-view section (e.g. Review Queue) renders its page directly at the
        // section path with no sub-tab strip.
        if (isSingleView(section)) {
          const onlyView = section.views[0];
          return (
            <Route key={section.id} path={section.basePath} element={<onlyView.Component />} />
          );
        }
        // Multi-view sections render a shell (tab strip + outlet); the index route
        // lands on the section's default view.
        const defaultView =
          section.views.find((view) => view.id === section.defaultViewId) ?? section.views[0];
        return (
          <Route key={section.id} path={section.basePath} element={<SectionShell section={section} />}>
            <Route index element={<Navigate to={defaultView.path} replace />} />
            {section.views.map((view) => (
              <Route key={view.id} path={view.id} element={<view.Component />} />
            ))}
          </Route>
        );
      })}

      {/* Backward-compatible redirects: every old flat path → its new owning view (FR-012). */}
      {ROUTE_REDIRECTS.map((redirect) => (
        <Route
          key={redirect.from}
          path={redirect.from}
          element={<Navigate to={redirect.to} replace />}
        />
      ))}

      {/* Help — persistent, outside the primary work navigation (FR-016). */}
      <Route path="/guide" element={<UserGuide />} />

      {/* Unknown paths fall back to the landing view rather than dead-ending. */}
      <Route path="*" element={<Navigate to={HOME_PATH} replace />} />
    </Routes>
  );
}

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
          <AppRoutes />
        </Layout>
        <FlowbotSpotlight />
        <ChatContainer />
      </BrowserRouter>
    </DevModeProvider>
    </ChatProvider>
    </FontSizeProvider>
  );
}
