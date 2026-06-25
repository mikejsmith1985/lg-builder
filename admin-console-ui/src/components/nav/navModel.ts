// Declarative navigation model — the single source of truth for the admin console's
// information architecture. Both the sidebar (Layout) and the router (App) are generated
// from NAV_SECTIONS, so a section/view is defined once here and appears in both places.
//
// Why this exists: the console previously had 13 flat sidebar items with four overlapping
// "what's happening" surfaces and a settings panel that lived in two places. This model
// groups capabilities by user goal (Monitor / Review Queue / Automation / Configuration /
// Repos & Apps) so every destination owns one job and nothing is duplicated.
import type { ComponentType } from 'react';

import Dashboard from '../../pages/Dashboard';
import Pipeline from '../../pages/Pipeline';
import Observability from '../../pages/Observability';
import LiveSession from '../../pages/LiveSession';
import WorkflowViewer from '../../pages/WorkflowViewer';
import AgentBuilder from '../../pages/AgentBuilder';
import AutomationPolicy from '../../pages/AutomationPolicy';
import WatcherManager from '../../pages/WatcherManager';
import AiSettings from '../../pages/AiSettings';
import NotificationRoutes from '../../pages/NotificationRoutes';
import RepoTestRunner from '../../pages/RepoTestRunner';
import AppsRegistry from '../../pages/AppsRegistry';
import StopEventQueue from '../../pages/StopEventQueue';

/** A single sub-destination inside a section (e.g. Monitor → Pipeline). */
export interface NavView {
  /** kebab-case id, unique within its section; also the final URL segment. */
  id: string;
  /** Sub-tab label shown in the section's view strip. */
  label: string;
  /** Full route path: `${section.basePath}/${id}` (or the basePath for a single-view section). */
  path: string;
  /** One-line distinct primary purpose — used to prove no two destinations overlap (FR-011). */
  purpose: string;
  /** The page component re-homed at this view (internals unchanged). */
  Component: ComponentType;
  /** Hidden unless Dev Mode is on (FR-014). */
  requiresDevMode?: boolean;
}

/** A top-level grouped destination in the sidebar. */
export interface NavSection {
  /** kebab-case id, unique; the URL base segment. */
  id: string;
  /** Sidebar label. */
  label: string;
  /** Sidebar glyph (matches the existing icon style). */
  icon: string;
  /** `/${id}`. */
  basePath: string;
  /** One or more views. A single-view section renders its view directly (no sub-tab strip). */
  views: NavView[];
  /** The view rendered by the section's index route; must reference a member of `views`. */
  defaultViewId: string;
  /** Hidden unless Dev Mode is on (FR-014). */
  requiresDevMode?: boolean;
}

/** Backward-compatibility mapping: old flat path → new owning path (FR-012). */
export interface RouteRedirect {
  from: string;
  to: string;
}

/** True when a section has exactly one view (renders directly at its basePath, no sub-tabs). */
export function isSingleView(section: NavSection): boolean {
  return section.views.length === 1;
}

export const NAV_SECTIONS: NavSection[] = [
  {
    id: 'monitor',
    label: 'Monitor',
    icon: '⟳',
    basePath: '/monitor',
    defaultViewId: 'pipeline',
    views: [
      {
        id: 'overview',
        label: 'Overview',
        path: '/monitor/overview',
        purpose: 'At-a-glance pending approvals, active channels, and active agents.',
        Component: Dashboard,
      },
      {
        id: 'pipeline',
        label: 'Pipeline',
        path: '/monitor/pipeline',
        purpose: 'Durable status of every work item from intake to production.',
        Component: Pipeline,
      },
      {
        id: 'metrics',
        label: 'Metrics',
        path: '/monitor/metrics',
        purpose: 'Pipeline health and HITL approval metrics over time.',
        Component: Observability,
      },
      {
        id: 'live',
        label: 'Live',
        path: '/monitor/live',
        purpose: 'Real-time activity feed for watching automation during paired testing.',
        Component: LiveSession,
      },
    ],
  },
  {
    id: 'review-queue',
    label: 'Review Queue',
    icon: '✦',
    basePath: '/review-queue',
    defaultViewId: 'queue',
    views: [
      {
        id: 'queue',
        label: 'Review Queue',
        path: '/review-queue',
        purpose: 'Approve or reject pending human-in-the-loop decisions.',
        Component: StopEventQueue,
      },
    ],
  },
  {
    id: 'automation',
    label: 'Automation',
    icon: '◆',
    basePath: '/automation',
    defaultViewId: 'workflows',
    views: [
      {
        id: 'workflows',
        label: 'Workflows',
        path: '/automation/workflows',
        purpose: 'Inspect workflow definitions and run traces.',
        Component: WorkflowViewer,
      },
      {
        id: 'agents',
        label: 'Agents',
        path: '/automation/agents',
        purpose: 'View, test, and manage the agents that workflows route to.',
        Component: AgentBuilder,
      },
      {
        id: 'policy',
        label: 'Policy',
        path: '/automation/policy',
        purpose: 'Conversation policy: SLAs, escalation, auto-reject, and SimHITL.',
        Component: AutomationPolicy,
      },
    ],
  },
  {
    id: 'configuration',
    label: 'Configuration',
    icon: '⬡',
    basePath: '/configuration',
    defaultViewId: 'integrations',
    views: [
      {
        id: 'integrations',
        label: 'Integrations',
        path: '/configuration/integrations',
        purpose: 'ServiceNow, Jira, GitHub, and Runner integration settings.',
        Component: WatcherManager,
      },
      {
        id: 'ai',
        label: 'AI',
        path: '/configuration/ai',
        purpose: 'AI/LLM provider, model, key, and system-prompt settings (the single AI home).',
        Component: AiSettings,
      },
      {
        id: 'channels',
        label: 'Channels',
        path: '/configuration/channels',
        purpose: 'Notification channels for workflow event alerts.',
        Component: NotificationRoutes,
      },
    ],
  },
  {
    id: 'repos-apps',
    label: 'Repos & Apps',
    icon: '▦',
    basePath: '/repos-apps',
    defaultViewId: 'test-repo',
    views: [
      {
        id: 'test-repo',
        label: 'Test a Repo',
        path: '/repos-apps/test-repo',
        purpose: 'Trigger test runs against any accessible repository.',
        Component: RepoTestRunner,
      },
      {
        id: 'apps',
        label: 'Apps',
        path: '/repos-apps/apps',
        purpose: 'Register, build, and run apps on demand (scale-to-zero).',
        Component: AppsRegistry,
      },
    ],
  },
];

// Every old flat path keeps working — it redirects to its new owning view (FR-012).
export const ROUTE_REDIRECTS: RouteRedirect[] = [
  { from: '/pipeline', to: '/monitor/pipeline' },
  { from: '/observability', to: '/monitor/metrics' },
  { from: '/live', to: '/monitor/live' },
  { from: '/runtime', to: '/automation/policy' },
  { from: '/workflows', to: '/automation/workflows' },
  { from: '/agents', to: '/automation/agents' },
  { from: '/watchers', to: '/configuration/integrations' },
  { from: '/routes', to: '/configuration/channels' },
  { from: '/test-repo', to: '/repos-apps/test-repo' },
  { from: '/apps', to: '/repos-apps/apps' },
  { from: '/approvals', to: '/review-queue' },
  { from: '/build-pipeline', to: '/monitor/pipeline' },
  { from: '/production-pipeline', to: '/monitor/pipeline' },
];

/** The persistent Help entry, kept out of the primary work navigation (FR-016). */
export const HELP_LINK = { to: '/guide', label: 'User Guide', icon: 'ⓘ' } as const;
