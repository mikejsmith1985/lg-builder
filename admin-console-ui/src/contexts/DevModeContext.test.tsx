// Tests for the Dev Mode feature-flag context: the ENABLED flag loads from the server config,
// setEnabled persists via a read-modify-write, and REVEALED is a client-only toggle.
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, act } from '@testing-library/react';
import { DevModeProvider, useDevMode } from './DevModeContext';

const { getAdminConfig, saveRuntimeConfig } = vi.hoisted(() => ({
  getAdminConfig: vi.fn(),
  saveRuntimeConfig: vi.fn(),
}));

vi.mock('../api/client', () => ({ getAdminConfig, saveRuntimeConfig }));

function Probe() {
  const { enabled, revealed, loading, setEnabled, toggleRevealed } = useDevMode();
  return (
    <div>
      <span data-testid="enabled">{String(enabled)}</span>
      <span data-testid="revealed">{String(revealed)}</span>
      <span data-testid="loading">{String(loading)}</span>
      <button onClick={() => toggleRevealed()}>reveal</button>
      <button onClick={() => setEnabled(true)}>enable</button>
    </div>
  );
}

const RUNTIME = { isEnabled: true, conversationPolicy: {}, aiRuntime: {}, devModeEnabled: false };

describe('DevModeContext', () => {
  beforeEach(() => {
    localStorage.clear();
    getAdminConfig.mockReset();
    saveRuntimeConfig.mockReset();
  });

  it('loads the enabled flag from the server config', async () => {
    getAdminConfig.mockResolvedValue({ runtime: { ...RUNTIME, devModeEnabled: true } });
    render(<DevModeProvider><Probe /></DevModeProvider>);
    await waitFor(() => expect(screen.getByTestId('loading').textContent).toBe('false'));
    expect(screen.getByTestId('enabled').textContent).toBe('true');
  });

  it('defaults to OFF when the config load fails (fail-safe)', async () => {
    getAdminConfig.mockRejectedValue(new Error('boom'));
    render(<DevModeProvider><Probe /></DevModeProvider>);
    await waitFor(() => expect(screen.getByTestId('loading').textContent).toBe('false'));
    expect(screen.getByTestId('enabled').textContent).toBe('false');
  });

  it('toggleRevealed flips the client-only revealed flag without touching the server', async () => {
    getAdminConfig.mockResolvedValue({ runtime: RUNTIME });
    render(<DevModeProvider><Probe /></DevModeProvider>);
    await waitFor(() => expect(screen.getByTestId('loading').textContent).toBe('false'));

    expect(screen.getByTestId('revealed').textContent).toBe('false');
    await act(async () => { screen.getByText('reveal').click(); });
    expect(screen.getByTestId('revealed').textContent).toBe('true');
    expect(saveRuntimeConfig).not.toHaveBeenCalled();
  });

  it('setEnabled persists via read-modify-write and preserves other runtime settings', async () => {
    getAdminConfig.mockResolvedValue({ runtime: { ...RUNTIME, devModeEnabled: false } });
    saveRuntimeConfig.mockResolvedValue({ ...RUNTIME, devModeEnabled: true });
    render(<DevModeProvider><Probe /></DevModeProvider>);
    await waitFor(() => expect(screen.getByTestId('loading').textContent).toBe('false'));

    await act(async () => { screen.getByText('enable').click(); });

    expect(saveRuntimeConfig).toHaveBeenCalledWith(
      expect.objectContaining({ ...RUNTIME, devModeEnabled: true }),
    );
    await waitFor(() => expect(screen.getByTestId('enabled').textContent).toBe('true'));
  });
});
