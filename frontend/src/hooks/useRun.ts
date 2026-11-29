import { useCallback, useEffect, useRef, useState } from "react";

import { api, ApiError } from "@/services/api";
import type { RunEvent, RunStatusResponse } from "@/types/factory";

const ACTIVE_POLL_MS = 1500;
const IDLE_POLL_MS = 6000;
const EVENT_PAGE_SIZE = 200; // the backend's default /events page size
const MAX_PAGES_PER_REFRESH = 50;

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
  const inFlight = useRef(false);

  const refresh = useCallback(async () => {
    if (inFlight.current) return; // overlapping refreshes would fetch the same event pages twice
    inFlight.current = true;
    try {
      const status = await api.factory.status(runId);
      // Drain every new page: a finished run is not polled again, so one page per
      // refresh would silently truncate long runs (the API returns <= 200 per page).
      const fresh: RunEvent[] = [];
      for (let page = 0; page < MAX_PAGES_PER_REFRESH; page++) {
        const batch = await api.factory.events(runId, lastEventId.current);
        if (!batch.items.length) break;
        lastEventId.current = batch.next_after_id;
        fresh.push(...batch.items);
        if (batch.items.length < EVENT_PAGE_SIZE) break;
      }
      setRun(status);
      if (fresh.length) setEvents((all) => [...all, ...fresh]);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, "unknown", String(e)));
    } finally {
      inFlight.current = false;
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
