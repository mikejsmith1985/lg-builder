// Provides adjustable root font-size across the whole app.
// Applied as `document.documentElement.style.fontSize` so every rem-based
// Tailwind class cascades automatically. Preference is persisted to localStorage.
import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';

const BASE_PX = 17;     // one notch up from the browser default (16px)
const MIN_STEP = -10;   // 7px at the extreme small end
const MAX_STEP = 10;    // 27px at the extreme large end
const STORAGE_KEY = 'dbai-font-size-step';

interface FontSizeContextValue {
  step: number;
  increase: () => void;
  decrease: () => void;
  reset: () => void;
}

const FontSizeContext = createContext<FontSizeContextValue>({
  step: 0,
  increase: () => {},
  decrease: () => {},
  reset: () => {},
});

export function FontSizeProvider({ children }: { children: React.ReactNode }) {
  const [step, setStep] = useState<number>(() => {
    const stored = localStorage.getItem(STORAGE_KEY);
    const parsed = stored !== null ? parseInt(stored, 10) : 0;
    return isNaN(parsed) ? 0 : Math.min(MAX_STEP, Math.max(MIN_STEP, parsed));
  });

  useEffect(() => {
    document.documentElement.style.fontSize = `${BASE_PX + step}px`;
    localStorage.setItem(STORAGE_KEY, String(step));
  }, [step]);

  const increase = useCallback(() => setStep((s) => Math.min(MAX_STEP, s + 1)), []);
  const decrease = useCallback(() => setStep((s) => Math.max(MIN_STEP, s - 1)), []);
  const reset = useCallback(() => setStep(0), []);

  return (
    <FontSizeContext.Provider value={{ step, increase, decrease, reset }}>
      {children}
    </FontSizeContext.Provider>
  );
}

export function useFontSize() {
  return useContext(FontSizeContext);
}

export { MIN_STEP, MAX_STEP };
