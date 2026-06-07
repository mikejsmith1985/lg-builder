// Dev Mode feature-flag context.
//
// Dev Mode is the single master switch that reveals builder/demo-only features (SimHITL controls,
// the Config "Test" tab, and manual + assistant agent/playbook creation). The ENABLED state is the
// server's source of truth (RuntimeExperienceConfig.dev_mode_enabled) so the backend assistant
// gates on the same value; the REVEALED state (is the toggle even visible?) is client-only and
// flipped by a hidden keyboard shortcut, so the switch stays out of sight during a normal demo.
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import { getAdminConfig, saveRuntimeConfig } from '../api/client';

const REVEALED_STORAGE_KEY = 'dbai-dev-mode-revealed';

interface DevModeContextValue {
  /** Server-persisted: are the gated features active? */
  enabled: boolean;
  /** Client-only: is the Dev Mode switch currently shown (revealed via the hotkey)? */
  revealed: boolean;
  /** True until the initial server flag load resolves. */
  loading: boolean;
  /** Persist a new enabled state to the server (read-modify-write; preserves other runtime settings). */
  setEnabled: (next: boolean) => Promise<void>;
  /** Show/hide the Dev Mode switch (does not change the enabled state). */
  toggleRevealed: () => void;
}

const DevModeContext = createContext<DevModeContextValue | undefined>(undefined);

export function DevModeProvider({ children }: { children: ReactNode }) {
  const [enabled, setEnabledState] = useState(false);
  const [revealed, setRevealed] = useState<boolean>(() => {
    try {
      return localStorage.getItem(REVEALED_STORAGE_KEY) === 'true';
    } catch {
      return false;
    }
  });
  const [loading, setLoading] = useState(true);

  // Load the server flag once on mount. Fail-safe: any error leaves Dev Mode OFF.
  useEffect(() => {
    let cancelled = false;
    getAdminConfig()
      .then((config) => {
        if (!cancelled) setEnabledState(Boolean(config.runtime?.devModeEnabled));
      })
      .catch(() => {
        /* fail-safe: Dev Mode stays off */
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const setEnabled = useCallback(async (next: boolean) => {
    // Read-modify-write the full runtime config so toggling Dev Mode never clobbers other
    // runtime settings (the AI key round-trips via its stored-sentinel and is preserved server-side).
    const config = await getAdminConfig();
    const saved = await saveRuntimeConfig({ ...config.runtime, devModeEnabled: next });
    setEnabledState(Boolean(saved.devModeEnabled));
  }, []);

  const toggleRevealed = useCallback(() => {
    setRevealed((previous) => {
      const next = !previous;
      try {
        localStorage.setItem(REVEALED_STORAGE_KEY, String(next));
      } catch {
        /* ignore storage failures (private mode etc.) */
      }
      return next;
    });
  }, []);

  return (
    <DevModeContext.Provider value={{ enabled, revealed, loading, setEnabled, toggleRevealed }}>
      {children}
    </DevModeContext.Provider>
  );
}

export function useDevMode(): DevModeContextValue {
  const context = useContext(DevModeContext);
  if (context === undefined) {
    throw new Error('useDevMode must be used within a DevModeProvider');
  }
  return context;
}

// A no-op fallback so components (and tests) can render outside a DevModeProvider: Dev Mode is
// simply off and the controls are inert. Mirrors the useOptionalChat pattern used by Layout.
const NOOP_DEV_MODE: DevModeContextValue = {
  enabled: false,
  revealed: false,
  loading: false,
  setEnabled: async () => {},
  toggleRevealed: () => {},
};

export function useOptionalDevMode(): DevModeContextValue {
  return useContext(DevModeContext) ?? NOOP_DEV_MODE;
}

/**
 * Read just the enabled flag. Safe outside a provider (returns false) so feature-gated components
 * can be unit-tested in isolation without wrapping them in DevModeProvider.
 */
export function useDevModeEnabled(): boolean {
  const context = useContext(DevModeContext);
  return context?.enabled ?? false;
}
