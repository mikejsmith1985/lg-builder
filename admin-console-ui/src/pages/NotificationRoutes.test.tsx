// Tests for the NotificationRoutes page — verifies route list and Add Route button.
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import NotificationRoutes from './NotificationRoutes';

vi.mock('../api/client', () => ({
  getNotificationRoutes: vi.fn().mockResolvedValue([
    { id: 'r-1', name: 'Engineering Alerts', webhookUrl: 'https://discord.com/api/webhooks/xxx/yyy', isValid: true, lastNotificationAt: new Date().toISOString() },
  ]),
  createNotificationRoute: vi.fn().mockResolvedValue({}),
  deleteNotificationRoute: vi.fn().mockResolvedValue(undefined),
  testDiscordWebhook: vi.fn().mockResolvedValue({ success: true, message: 'Delivered' }),
}));

describe('NotificationRoutes page', () => {
  it('renders without crashing', () => {
    render(<MemoryRouter><NotificationRoutes /></MemoryRouter>);
    expect(document.body).toBeTruthy();
  });

  it('shows the Add Route button after loading', async () => {
    render(<MemoryRouter><NotificationRoutes /></MemoryRouter>);
    // findByText waits for async loading to complete
    const addButton = await screen.findByText('Add Route');
    expect(addButton).toBeInTheDocument();
  });

  it('shows route names after data loads', async () => {
    render(<MemoryRouter><NotificationRoutes /></MemoryRouter>);
    await screen.findByText('Engineering Alerts');
    expect(screen.getByText('Engineering Alerts')).toBeInTheDocument();
  });
});
