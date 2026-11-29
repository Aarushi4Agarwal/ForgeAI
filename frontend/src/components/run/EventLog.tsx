import { useEffect, useRef } from "react";

import type { RunEvent } from "@/types/factory";
import { cn } from "@/utils/cn";
import { formatTime } from "@/utils/format";

const MAX_SHOWN = 600; // long runs log thousands of events; per-stage logs are in the stage rail

const LEVEL_STYLE: Record<RunEvent["level"], string> = {
  debug: "text-ivory/40",
  info: "text-seaglass",
  warning: "text-brass",
  error: "text-coral",
};

/** Persisted execution log (run_events), auto-scrolling as new events arrive. */
export function EventLog({ events }: { events: RunEvent[] }) {
  const endRef = useRef<HTMLDivElement>(null);
  // Block body on purpose: an effect must return nothing or a cleanup function,
  // and newer browsers make scrollIntoView() return a Promise.
  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "nearest" });
  }, [events.length]);

  return (
    <div className="max-h-80 overflow-y-auto bg-harbor px-4 py-3 font-mono text-[11.5px] leading-relaxed text-ivory/80">
      {events.length === 0 && <p className="text-ivory/40">Waiting for events…</p>}
      {events.length > MAX_SHOWN && (
        <p className="pb-1 text-ivory/40">
          Showing the last {MAX_SHOWN} of {events.length} events. Open a stage's “details & logs” for its full log.
        </p>
      )}
      {events.slice(-MAX_SHOWN).map((event) => (
        <div key={event.id} className="grid grid-cols-[4.5rem_4.5rem_1fr] gap-2">
          <span className="text-ivory/40">{formatTime(event.created_at)}</span>
          <span className={cn("uppercase", LEVEL_STYLE[event.level])}>{event.level}</span>
          <span className="break-words">{event.message}</span>
        </div>
      ))}
      <div ref={endRef} />
    </div>
  );
}
