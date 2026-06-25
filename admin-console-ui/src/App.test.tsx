// Smoke + routing tests for the root App — verifies key pages render and every legacy
// path redirects to its new owning view (FR-012), and AI settings have a single home (FR-006).
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router-dom';
import Dashboard from './pages/Dashboard';
import WatcherManager from './pages/WatcherManager';
import NotificationRoutes from './pages/NotificationRoutes';
import StopEventQueue from './pages/StopEventQueue';
import AutomationPolicy from './pages/AutomationPolicy';
import { AppRoutes } from './App';
import { ROUTE_REDIRECTS } from './components/nav/navModel';

// Permissive API mock: shaped responses for the config endpoints pages read fields from, and a
// default no-op (resolves to []) for every other endpoint so any page can render after a redirect
// without a real HTTP call or an undefined-function crash.
vi.mock('./api/client', () => {
  const shapedConfig = {
    configId: 'cfg-1',
    configName: 'Default',
    isActive: true,
    runner: {
      pollIntervalSeconds: 15,
      humanWaitTimeoutSeconds: 0,
      maxAutoResumeAttempts: 0,
      checkpointDirectory: '.hitl_checkpoints',
      environmentLabel: 'development',
    },
    validation: {
      businessValueKeywords: [],
      userPersonaKeywords: [],
      acceptanceCriteriaKeywords: [],
      minWordsForLlm: 20,
      maxGapQuestions: 4,
    },
    runtime: {
      isEnabled: true,
      devModeEnabled: false,
      conversationPolicy: {
        primaryChannelPlatform: 'discord',
        responseSlaMinutes: 60,
        escalationSlaMinutes: 240,
        isAutoRejectEnabled: true,
        isReopenAllowed: true,
        multiResponsePolicy: 'first_response_wins',
        plainLanguageGuidance: 'Ask one clear question at a time.',
        simHitlEnabled: false,
        simHitlWebhookUrl: '',
        simHitlTestbotResponds: true,
        simHitlBossbotResponds: false,
        escalationChannelWebhookUrl: '',
      },
      aiRuntime: {
        integrationMode: 'mcp',
        aiProvider: 'anthropic',
        modelName: 'claude-sonnet-4.5',
        credentialReference: '',
        systemPrompt: 'Validate readiness.',
        temperature: 0.2,
      },
    },
    notificationChannels: [],
  };
  const overrides: Record<string, unknown> = {
    getAdminConfig: vi.fn().mockResolvedValue(shapedConfig),
    saveRuntimeConfig: vi.fn().mockResolvedValue(shapedConfig.runtime),
    getRuntimeStatus: vi.fn().mockResolvedValue({
      isRuntimeConfigured: true,
      integrationMode: 'mcp',
      primaryChannelPlatform: 'discord',
      hasNotificationRouteForPrimaryChannel: true,
      statusMessage: 'Runtime is ready.',
    }),
    getLangfuseConfig: vi.fn().mockResolvedValue({
      isEnabled: true, publicKey: '', secretKey: '', host: 'https://cloud.langfuse.com', dashboardUrl: 'https://cloud.langfuse.com',
    }),
    testWatcherConnection: vi.fn().mockResolvedValue({ success: true, message: 'ok' }),
    testDiscordWebhook: vi.fn().mockResolvedValue({ success: true, message: 'ok' }),
    testLangfuseConnection: vi.fn().mockResolvedValue({ success: true, message: 'ok' }),
  };
  return new Proxy(overrides, {
    get(target, prop) {
      if (typeof prop !== 'string' || prop === 'then' || prop === '__esModule' || prop === 'default') {
        return undefined;
      }
      if (!(prop in target)) {
        target[prop] = vi.fn().mockResolvedValue([]);
      }
      return target[prop];
    },
  });
});

function renderWithRouter(component: React.ReactElement) {
  return render(<MemoryRouter>{component}</MemoryRouter>);
}

// Renders the current pathname so redirect tests can assert where the router landed.
function LocationProbe() {
  const location = useLocation();
  return <div data-testid="pathname">{location.pathname}</div>;
}

describe('App routes smoke test', () => {
  it('Dashboard renders without crashing', () => {
    renderWithRouter(<Dashboard />);
    expect(document.body).toBeTruthy();
  });

  it('WatcherManager renders without crashing', () => {
    renderWithRouter(<WatcherManager />);
    expect(document.body).toBeTruthy();
  });

  it('NotificationRoutes renders without crashing', () => {
    renderWithRouter(<NotificationRoutes />);
    expect(document.body).toBeTruthy();
  });

  it('StopEventQueue renders without crashing', () => {
    renderWithRouter(<StopEventQueue />);
    expect(document.body).toBeTruthy();
  });

  it('AutomationPolicy (formerly Runtime) renders without crashing', () => {
    renderWithRouter(<AutomationPolicy />);
    expect(document.body).toBeTruthy();
  });
});

describe('legacy route redirects (FR-012)', () => {
  it.each(ROUTE_REDIRECTS)('redirects $from → $to', ({ from, to }) => {
    render(
      <MemoryRouter initialEntries={[from]}>
        <AppRoutes />
        <LocationProbe />
      </MemoryRouter>,
    );
    expect(screen.getByTestId('pathname').textContent).toBe(to);
  });

  it('the bare root redirects to the Monitor landing view', () => {
    render(
      <MemoryRouter initialEntries={['/']}>
        <AppRoutes />
        <LocationProbe />
      </MemoryRouter>,
    );
    expect(screen.getByTestId('pathname').textContent).toBe('/monitor/pipeline');
  });
});

describe('AI settings have a single home (FR-006)', () => {
  it('the dedicated AI view renders the AI settings page', () => {
    render(
      <MemoryRouter initialEntries={['/configuration/ai']}>
        <AppRoutes />
      </MemoryRouter>,
    );
    expect(screen.getByRole('heading', { name: /ai settings/i })).toBeInTheDocument();
  });
});
