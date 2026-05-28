// Shared application shell — provides the header and sidebar navigation
// used by every page in the admin console.
import React, { useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';

// ── Constants ──────────────────────────────────────────────────────────────

const NAV_LINKS = [
  { to: '/', label: 'Dashboard', icon: '🏠' },
  { to: '/rules', label: 'Rules', icon: '⚙️' },
  { to: '/watchers', label: 'Watchers', icon: '👁️' },
  { to: '/routes', label: 'Routes', icon: '🔔' },
  { to: '/approvals', label: 'Approvals', icon: '✅' },
  { to: '/runtime', label: 'Runtime', icon: '🧭' },
] as const;

// ── Sub-components ────────────────────────────────────────────────────────

interface SidebarNavLinkProps {
  to: string;
  label: string;
  icon: string;
  onNavigate: () => void;
}

function SidebarNavLink({ to, label, icon, onNavigate }: SidebarNavLinkProps) {
  const location = useLocation();
  // Exact match for dashboard, prefix match for all other routes
  const isCurrentPage = to === '/' ? location.pathname === '/' : location.pathname.startsWith(to);

  return (
    <NavLink
      to={to}
      onClick={onNavigate}
      className={[
        'flex items-center gap-3 px-4 py-3 rounded-lg text-sm font-medium transition-colors',
        isCurrentPage
          ? 'bg-brand-600 text-white'
          : 'text-gray-600 hover:bg-gray-100 hover:text-gray-900',
      ].join(' ')}
    >
      <span className="text-lg">{icon}</span>
      {label}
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

  function handleCloseSidebar() {
    setIsMobileSidebarOpen(false);
  }

  function handleToggleSidebar() {
    setIsMobileSidebarOpen((prev) => !prev);
  }

  return (
    <div className="min-h-screen bg-gray-50 flex">
      {/* ── Mobile sidebar backdrop ── */}
      {isMobileSidebarOpen && (
        <div
          className="fixed inset-0 z-20 bg-black/40 lg:hidden"
          onClick={handleCloseSidebar}
        />
      )}

      {/* ── Sidebar ── */}
      <aside
        className={[
          'fixed top-0 left-0 h-full w-64 bg-white border-r border-gray-200 z-30',
          'flex flex-col transition-transform duration-300',
          'lg:translate-x-0 lg:static lg:z-auto',
          isMobileSidebarOpen ? 'translate-x-0' : '-translate-x-full',
        ].join(' ')}
      >
        {/* Sidebar header */}
        <div className="flex items-center gap-2 px-4 py-5 border-b border-gray-200">
          <div className="w-8 h-8 bg-brand-600 rounded-lg flex items-center justify-center">
            <span className="text-white text-sm font-bold">W</span>
          </div>
          <div>
            <p className="text-sm font-semibold text-gray-900">Workflow Admin</p>
            <p className="text-xs text-gray-500">Console</p>
          </div>
        </div>

        {/* Navigation links */}
        <nav className="flex-1 p-4 space-y-1">
          {NAV_LINKS.map((link) => (
            <SidebarNavLink
              key={link.to}
              to={link.to}
              label={link.label}
              icon={link.icon}
              onNavigate={handleCloseSidebar}
            />
          ))}
        </nav>

        {/* Version footer */}
        <div className="px-4 py-3 border-t border-gray-200">
          <p className="text-xs text-gray-400">Workflow Admin Console v0.1</p>
        </div>
      </aside>

      {/* ── Main content area ── */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top header */}
        <header className="bg-white border-b border-gray-200 px-4 py-3 flex items-center gap-4">
          {/* Hamburger — only visible on mobile */}
          <button
            onClick={handleToggleSidebar}
            className="lg:hidden p-2 rounded-md text-gray-500 hover:bg-gray-100"
            aria-label="Toggle navigation menu"
          >
            <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6h16M4 12h16M4 18h16" />
            </svg>
          </button>

          <h1 className="text-lg font-semibold text-gray-900">Workflow Admin Console</h1>

          {/* Spacer pushes status indicator to the right */}
          <div className="flex-1" />

          <span className="text-xs text-gray-400 hidden sm:block">
            Connected to localhost:8000
          </span>
        </header>

        {/* Page content */}
        <main className="flex-1 p-4 sm:p-6 overflow-auto">
          {children}
        </main>
      </div>
    </div>
  );
}
