// Shared application shell — provides the sidebar navigation and top header
// used by every page in the admin console.
import React, { useEffect, useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import { useTheme } from '../contexts/ThemeContext';
import { useOptionalChat } from '../contexts/ChatContext';
import { useFontSize, MIN_STEP, MAX_STEP } from '../contexts/FontSizeContext';
import { useOptionalDevMode } from '../contexts/DevModeContext';
import { HeaderArchitectureButton } from './ArchitectureInfo';
import { NAV_SECTIONS, HELP_LINK } from './nav/navModel';

// ── Constants ──────────────────────────────────────────────────────────────

// The sidebar shows one entry per grouped section (Monitor, Review Queue, Automation,
// Configuration, Repos & Apps) plus a persistent Help link — replacing the old flat list of
// 13 peer tabs. Sub-views (e.g. Monitor's Pipeline/Metrics/Live) appear as a tab strip inside
// each section's page (SectionNav), keeping the sidebar to ~5–6 coherent destinations.
const SIDEBAR_SECTIONS = NAV_SECTIONS.map((section) => ({
  to: section.basePath,
  label: section.label,
  icon: section.icon,
  requiresDevMode: Boolean(section.requiresDevMode),
}));

// ── Sub-components ────────────────────────────────────────────────────────

interface SidebarNavLinkProps {
  to: string;
  label: string;
  icon: string;
  onNavigate: () => void;
}

function SidebarNavLink({ to, label, icon, onNavigate }: SidebarNavLinkProps) {
  const location = useLocation();
  const isCurrentPage = to === '/' ? location.pathname === '/' : location.pathname.startsWith(to);

  return (
    <NavLink
      to={to}
      onClick={onNavigate}
      className={[
        'flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all duration-150',
        isCurrentPage
          ? 'bg-cyan-500/10 text-cyan-400 border-l-2 border-cyan-400 pl-[10px]'
          : 'text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-gray-100 border-l-2 border-transparent pl-[10px]',
      ].join(' ')}
    >
      <span className="text-base leading-none">{icon}</span>
      <span>{label}</span>
    </NavLink>
  );
}

// ── Main Layout component ─────────────────────────────────────────────────

interface LayoutProps {
  children: React.ReactNode;
}

/** Root layout wrapping every page — renders sidebar nav and top header */
export default function Layout({ children }: LayoutProps) {
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false);
  const { theme, toggleTheme } = useTheme();
  const { step, increase, decrease, reset } = useFontSize();
  // When the assistant is docked as a right-side panel, shift the whole app left so the
  // panel sits beside the content instead of covering it (large screens only).
  const chat = useOptionalChat();
  const isChatPanelDocked = chat?.dockMode === 'panel';
  const { enabled: devModeEnabled, revealed: devModeRevealed, setEnabled: setDevModeEnabled, toggleRevealed: toggleDevModeRevealed } = useOptionalDevMode();
  const [isTogglingDevMode, setIsTogglingDevMode] = useState(false);

  // Hidden reveal: Ctrl+Shift+Z surfaces (or re-hides) the Dev Mode switch. There's no other
  // affordance, so it stays invisible during a normal demo until someone who knows the combo asks.
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.ctrlKey && event.shiftKey && event.key.toLowerCase() === 'z') {
        event.preventDefault();
        toggleDevModeRevealed();
      }
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [toggleDevModeRevealed]);

  async function handleToggleDevMode() {
    setIsTogglingDevMode(true);
    try {
      await setDevModeEnabled(!devModeEnabled);
    } catch {
      /* surfaced by the unchanged switch position; non-fatal */
    } finally {
      setIsTogglingDevMode(false);
    }
  }

  function handleCloseSidebar() {
    setIsMobileSidebarOpen(false);
  }

  function handleToggleSidebar() {
    setIsMobileSidebarOpen((prev) => !prev);
  }

  return (
    <div
      className={[
        'min-h-screen bg-gray-50 dark:bg-gray-950 flex transition-[margin] duration-300',
        // Only shift on large screens; on small screens the panel takes the full width.
        isChatPanelDocked ? 'lg:mr-[420px]' : '',
      ].join(' ')}
      data-chat-docked={isChatPanelDocked ? 'true' : 'false'}
    >
      {/* ── Mobile sidebar backdrop ── */}
      {isMobileSidebarOpen && (
        <div
          className="fixed inset-0 z-20 bg-black/60 backdrop-blur-sm lg:hidden"
          onClick={handleCloseSidebar}
        />
      )}

      {/* ── Sidebar ── */}
      <aside
        className={[
          'fixed top-0 left-0 h-full w-60 bg-white dark:bg-gray-900 border-r border-gray-200 dark:border-gray-800 z-30',
          'flex flex-col transition-transform duration-300',
          'lg:translate-x-0 lg:static lg:z-auto',
          isMobileSidebarOpen ? 'translate-x-0' : '-translate-x-full',
        ].join(' ')}
      >
        {/* Sidebar header / brand */}
        <div className="flex items-center gap-3 px-4 py-5 border-b border-gray-200 dark:border-gray-800">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-cyan-500 to-indigo-600 flex items-center justify-center shadow-lg shadow-cyan-500/20">
            <span className="text-white text-xs font-bold">W</span>
          </div>
          <div>
            <p className="text-sm font-semibold bg-gradient-to-r from-cyan-600 to-indigo-500 dark:from-cyan-400 dark:to-indigo-400 bg-clip-text text-transparent">
              Admin Console
            </p>
            <p className="text-xs text-gray-500">Control Plane</p>
          </div>
        </div>

        {/* Navigation links — one per grouped section, then a persistent Help link.
            Dev-Mode-only sections are hidden unless Dev Mode is on (FR-014). */}
        <nav className="flex-1 p-3 space-y-0.5 overflow-y-auto">
          {SIDEBAR_SECTIONS.filter((section) => !section.requiresDevMode || devModeEnabled).map((section) => (
            <SidebarNavLink
              key={section.to}
              to={section.to}
              label={section.label}
              icon={section.icon}
              onNavigate={handleCloseSidebar}
            />
          ))}
          <div className="pt-2 mt-2 border-t border-gray-200 dark:border-gray-800">
            <SidebarNavLink
              to={HELP_LINK.to}
              label={HELP_LINK.label}
              icon={HELP_LINK.icon}
              onNavigate={handleCloseSidebar}
            />
          </div>
        </nav>

        {/* Version footer */}
        <div className="px-4 py-3 border-t border-gray-200 dark:border-gray-800">
          <p className="text-xs text-gray-400 dark:text-gray-600">Admin Console · v0.1</p>
        </div>
      </aside>

      {/* ── Main content area ── */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top header */}
        <header className="bg-white/80 dark:bg-gray-900/80 backdrop-blur border-b border-gray-200 dark:border-gray-800 px-4 py-3 flex items-center gap-4 sticky top-0 z-10">
          {/* Hamburger — only visible on mobile */}
          <button
            onClick={handleToggleSidebar}
            className="lg:hidden p-2 rounded-md text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800 hover:text-gray-900 dark:hover:text-gray-100 transition-colors"
            aria-label="Toggle navigation menu"
          >
            <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6h16M4 12h16M4 18h16" />
            </svg>
          </button>

          <h1 className="text-sm font-semibold text-gray-700 dark:text-gray-300">Admin Console</h1>

          {/* Architect-facing rundown for the current page (LangGraph / LLM / Admin Console / where it
              lives / who governs it). The plain-language field tips stay at field level. */}
          <HeaderArchitectureButton />

          {/* Spacer pushes status indicator to the right */}
          <div className="flex-1" />

          <div className="flex items-center gap-3">
            {/* Dev Mode switch — only rendered once revealed via Ctrl+Shift+Z. Deliberately
                undocumented so it stays out of sight during a normal demo. */}
            {devModeRevealed && (
              <button
                type="button"
                onClick={handleToggleDevMode}
                disabled={isTogglingDevMode}
                title="Dev Mode (Ctrl+Shift+Z to hide)"
                aria-pressed={devModeEnabled}
                className={[
                  'flex items-center gap-2 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition-colors disabled:opacity-50',
                  devModeEnabled
                    ? 'border-amber-500/50 bg-amber-500/10 text-amber-500'
                    : 'border-gray-200 dark:border-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-800',
                ].join(' ')}
              >
                <span
                  className={[
                    'inline-block w-2 h-2 rounded-full',
                    devModeEnabled ? 'bg-amber-400 animate-pulse' : 'bg-gray-400',
                  ].join(' ')}
                />
                Dev Mode {devModeEnabled ? 'On' : 'Off'}
              </button>
            )}

            {/* Font size control */}
            <div
              className="hidden sm:flex items-center border border-gray-200 dark:border-gray-700 rounded-lg overflow-hidden"
              title="Adjust text size (double-click label to reset)"
            >
              <button
                type="button"
                onClick={decrease}
                disabled={step <= MIN_STEP}
                aria-label="Decrease font size"
                className="px-2 py-1.5 text-[11px] font-bold leading-none text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-25 transition-colors select-none"
              >
                A
              </button>
              <button
                type="button"
                onDoubleClick={reset}
                onClick={() => {}}
                aria-label={`Font size: ${step === 0 ? 'default' : step > 0 ? `+${step}` : step} (double-click to reset)`}
                className="px-2 py-1 text-[10px] leading-none text-gray-400 dark:text-gray-500 border-x border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-800 transition-colors select-none min-w-[2rem] text-center"
              >
                {step === 0 ? 'Aa' : step > 0 ? `+${step}` : step}
              </button>
              <button
                type="button"
                onClick={increase}
                disabled={step >= MAX_STEP}
                aria-label="Increase font size"
                className="px-2 py-1.5 text-[17px] font-bold leading-none text-gray-500 dark:text-gray-400 hover:bg-gray-100 dark:hover:bg-gray-700 disabled:opacity-25 transition-colors select-none"
              >
                A
              </button>
            </div>

            {/* Dark / light mode toggle */}
            <button
              onClick={toggleTheme}
              title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              className="p-2 rounded-lg text-gray-500 dark:text-gray-400 hover:text-gray-900 dark:hover:text-gray-100 hover:bg-gray-100 dark:hover:bg-gray-700 transition-colors"
              aria-label="Toggle dark / light mode"
            >
              {theme === 'dark' ? (
                // Sun — switch to light
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
                    d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364-6.364l-.707.707M6.343 17.657l-.707.707M17.657 17.657l-.707-.707M6.343 6.343l-.707-.707M12 8a4 4 0 100 8 4 4 0 000-8z" />
                </svg>
              ) : (
                // Moon — switch to dark
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2}
                    d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z" />
                </svg>
              )}
            </button>

            <div className="hidden sm:flex items-center gap-2">
              <span className="w-1.5 h-1.5 bg-emerald-400 rounded-full animate-pulse" />
              <span className="text-xs text-gray-500">localhost:8000</span>
            </div>
          </div>
        </header>

        {/* Page content */}
        <main className="flex-1 p-4 sm:p-6 overflow-auto">
          {children}
        </main>
      </div>
    </div>
  );
}
