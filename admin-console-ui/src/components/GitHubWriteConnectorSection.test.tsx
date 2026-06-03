import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import GitHubWriteConnectorSection from './GitHubWriteConnectorSection';

const { mockGetGitHubConfig, mockSaveGitHubConfig, mockTestGitHubConnection } = vi.hoisted(() => ({
  mockGetGitHubConfig: vi.fn(),
  mockSaveGitHubConfig: vi.fn(),
  mockTestGitHubConnection: vi.fn(),
}));

vi.mock('../api/client', () => ({
  getGitHubConfig: mockGetGitHubConfig,
  saveGitHubConfig: mockSaveGitHubConfig,
  testGitHubConnection: mockTestGitHubConnection,
}));

describe('GitHubWriteConnectorSection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetGitHubConfig.mockResolvedValue({
      repo: 'acme/widgets', appId: '123', privateKey: '***', installationId: '789',
      defaultLabels: ['intake'], isConfigured: true,
    });
    mockSaveGitHubConfig.mockResolvedValue({
      repo: 'acme/widgets', appId: '123', privateKey: '***', installationId: '789',
      defaultLabels: ['intake'], isConfigured: true,
    });
    mockTestGitHubConnection.mockResolvedValue({ success: true, message: 'Connected to acme/widgets' });
  });

  it('loads and shows the stored repo when expanded', async () => {
    render(<GitHubWriteConnectorSection />);
    await waitFor(() => expect(mockGetGitHubConfig).toHaveBeenCalled());
    await userEvent.click(screen.getByRole('button', { name: /GitHub connection/i }));
    expect((screen.getByPlaceholderText('acme/widgets') as HTMLInputElement).value).toBe('acme/widgets');
  });

  it('does not show the stored private key in the clear (masked)', async () => {
    render(<GitHubWriteConnectorSection />);
    await waitFor(() => expect(mockGetGitHubConfig).toHaveBeenCalled());
    await userEvent.click(screen.getByRole('button', { name: /GitHub connection/i }));
    // The PEM textarea is blank when a key is stored; a hint placeholder signals it's kept.
    expect(screen.getByPlaceholderText(/A key is stored/i)).toBeInTheDocument();
  });

  it('saves settings via saveGitHubConfig', async () => {
    render(<GitHubWriteConnectorSection />);
    await waitFor(() => expect(mockGetGitHubConfig).toHaveBeenCalled());
    await userEvent.click(screen.getByRole('button', { name: /GitHub connection/i }));
    await userEvent.click(screen.getByRole('button', { name: /Save GitHub settings/i }));
    await waitFor(() => expect(mockSaveGitHubConfig).toHaveBeenCalledOnce());
  });

  it('runs the connection test and shows the result', async () => {
    render(<GitHubWriteConnectorSection />);
    await waitFor(() => expect(mockGetGitHubConfig).toHaveBeenCalled());
    await userEvent.click(screen.getByRole('button', { name: /GitHub connection/i }));
    await userEvent.click(screen.getByRole('button', { name: /Test connection/i }));
    await waitFor(() => expect(screen.getByText(/Connected to acme\/widgets/i)).toBeInTheDocument());
  });
});
