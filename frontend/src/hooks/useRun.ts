import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError } from "@/services/api";
import type { RunEvent, RunStatusResponse } from "@/types/factory";

const ACTIVE_POLL_MS = 1500;
const IDLE_POLL_MS = 6000;

/**
 * Live view of a factory run: polls /status and incrementally fetches
 * /events (only ids newer than the last one seen). Polls fast while a
 * background job owns the run and slowly otherwise.
 */
export function useRun(runId: string) {
  const [run, setRun] = useState<RunStatusResponse | null>(null);
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [error, setError] = useState<ApiError | null>(null);
  const lastEventId = useRef(0);

  const refresh = useCallback(async () => {
    try {
      const [status, newEvents] = await Promise.all([api.factory.status(runId), api.factory.events(runId, lastEventId.current)]);
      setRun(status);
      if (newEvents.items.length) {
        lastEventId.current = newEvents.next_after_id;
        setEvents((all) => [...all, ...newEvents.items]);
      }
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, "unknown", String(e)));
    }
  }, [runId]);

  useEffect(() => {
    lastEventId.current = 0;
    setEvents([]);
    setRun(null);
  }, [runId]);

  const busy = run?.active_job != null || run?.status === "created";
  const terminal = run?.status === "completed" || run?.status === "failed" || run?.status === "cancelled";

  useEffect(() => {
    void refresh();
    if (terminal) return;
    const id = window.setInterval(() => void refresh(), busy ? ACTIVE_POLL_MS : IDLE_POLL_MS);
    return () => window.clearInterval(id);
  }, [refresh, busy, terminal]);

  return { run, events, error, refresh, busy };
}
