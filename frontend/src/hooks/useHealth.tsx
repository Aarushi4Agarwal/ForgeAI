import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";

import { api, ApiError } from "@/services/api";
import type { HealthResponse } from "@/types/api";

interface HealthContextValue {
  health: HealthResponse | null;
  error: ApiError | null;
  loading: boolean;
  refresh: () => Promise<void>;
}

const HealthContext = createContext<HealthContextValue | null>(null);
const POLL_INTERVAL_MS = 15_000;

/**
 * Polls GET /api/health and shares the result app-wide, so the sidebar
 * indicator and the System Status page never disagree or double-poll.
 */
export function HealthProvider({ children }: { children: ReactNode }) {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const inFlight = useRef(false);

  const refresh = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    setLoading(true);
    try {
      setHealth(await api.health());
      setError(null);
    } catch (e) {
      setHealth(null);
      setError(e instanceof ApiError ? e : new ApiError(0, "unknown", String(e)));
    } finally {
      inFlight.current = false;
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const id = window.setInterval(() => void refresh(), POLL_INTERVAL_MS);
    return () => window.clearInterval(id);
  }, [refresh]);

  return <HealthContext.Provider value={{ health, error, loading, refresh }}>{children}</HealthContext.Provider>;
}

export function useHealth(): HealthContextValue {
  const ctx = useContext(HealthContext);
  if (!ctx) throw new Error("useHealth must be used inside <HealthProvider>");
  return ctx;
}
