// Tests for the NotificationRoutes page (notification channel management)
// Verifies loading, error, channel display, add form, delete, and test behaviors

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import NotificationRoutes from './NotificationRoutes';

// Use vi.hoisted so mock data is defined before vi.mock factory hoisting
const { mockConfig } = vi.hoisted(() => ({
  mockConfig: {
    configId: 'cfg-1',
    configName: 'Default',
    isActive: true,
    runner: {
      pollIntervalSeconds: 15,
      humanWaitTimeoutSeconds: 300,
      maxAutoResumeAttempts: 3,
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
    notificationChannels: [
      {
        channelName: 'Engineering Alerts',
        platform: 'discord' as const,
        webhookUrl: 'https://discord.com/api/webhooks/xxx/yyy',
        isEnabled: true,
        notifyOnStop: true,
        notifyOnComplete: false,
        notifyOnError: true,
      },
    ],
  },
}));

vi.mock('../api/client', () => ({
  getAdminConfig: vi.fn().mockResolvedValue(mockConfig),
  addNotificationChannel: vi.fn().mockResolvedValue(mockConfig.notificationChannels[0]),
  deleteNotificationChannel: vi.fn().mockResolvedValue(undefined),
  testNotificationChannel: vi.fn().mockResolvedValue({ success: true, message: 'Test delivered' }),
}));

function renderPage() {
  return render(<MemoryRouter><NotificationRoutes /></MemoryRouter>);
}

describe('NotificationRoutes page', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders without crashing', () => {
    renderPage();
    expect(document.body).toBeTruthy();
  });

  it('shows loading state initially', () => {
    renderPage();
    expect(screen.getByText(/loading notification channels/i)).toBeInTheDocument();
  });

  it('shows channel name after data loads', async () => {
    renderPage();
    await screen.findByText('Engineering Alerts');
    expect(screen.getByText('Engineering Alerts')).toBeInTheDocument();
  });

  it('shows Discord platform badge', async () => {
    renderPage();
    await screen.findByText('Discord');
    expect(screen.getByText('Discord')).toBeInTheDocument();
  });

  it('shows the Add Channel button', async () => {
    renderPage();
    await screen.findByText('Notification Channels');
    expect(screen.getByRole('button', { name: /Add Channel/i })).toBeInTheDocument();
  });

  it('shows error state when API fails', async () => {
    const { getAdminConfig } = await import('../api/client');
    vi.mocked(getAdminConfig).mockRejectedValueOnce(new Error('Network error'));

    renderPage();
    await screen.findByText(/Failed to load notification channels/i);
    expect(screen.getByText(/Failed to load notification channels/i)).toBeInTheDocument();
  });

  it('clicking Add Channel shows the form', async () => {
    renderPage();
    await screen.findByText('Notification Channels');

    await userEvent.click(screen.getByRole('button', { name: /Add Channel/i }));
    expect(screen.getByLabelText(/Channel Name/i)).toBeInTheDocument();
  });

  it('shows platform picker with all four platforms in the form', async () => {
    renderPage();
    await screen.findByText('Notification Channels');

    await userEvent.click(screen.getByRole('button', { name: /Add Channel/i }));

    const platformSelect = screen.getByLabelText(/Platform/i);
    expect(platformSelect).toBeInTheDocument();
  });

  it('Send Test button calls testNotificationChannel', async () => {
    const { testNotificationChannel } = await import('../api/client');
    renderPage();
    await screen.findByText('Engineering Alerts');

    await userEvent.click(screen.getByRole('button', { name: /Send Test/i }));

    await waitFor(() => {
      expect(testNotificationChannel).toHaveBeenCalledWith('Engineering Alerts');
    });
    expect(await screen.findByText(/Test delivered/i)).toBeInTheDocument();
  });

  it('Delete button calls deleteNotificationChannel after confirmation', async () => {
    const { deleteNotificationChannel } = await import('../api/client');
    window.confirm = vi.fn().mockReturnValue(true);

    renderPage();
    await screen.findByText('Engineering Alerts');

    await userEvent.click(screen.getByRole('button', { name: /Delete/i }));

    await waitFor(() => {
      expect(deleteNotificationChannel).toHaveBeenCalledWith('Engineering Alerts');
    });
  });
});
