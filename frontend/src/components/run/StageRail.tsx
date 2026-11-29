import { Check, ChevronRight, ExternalLink, Loader2, Minus, X } from "lucide-react";
import { useEffect, useState } from "react";

import { api, ApiError } from "@/services/api";
import type { RunEvent, Stage, StageStatus } from "@/types/factory";
import { cn } from "@/utils/cn";
import { formatDateTime, formatTime } from "@/utils/format";

function formatDuration(ms: number | null): string {
  if (ms == null) return "";
  if (ms < 1000) return `${ms} ms`;
  const seconds = ms / 1000;
  return seconds < 60 ? `${seconds.toFixed(1)} s` : `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`;
}

const MARKER: Record<StageStatus, string> = {
  pending: "border-line bg-ivory text-muted",
  running: "border-brass bg-brass/15 text-ink",
  completed: "border-seaglass bg-seaglass text-ivory",
  failed: "border-coral bg-coral text-ivory",
  skipped: "border-line bg-ivory-2 text-muted",
};

function Marker({ status, number }: { status: StageStatus; number: number }) {
  const icon = {
    running: <Loader2 className="size-3 animate-spin" />,
    completed: <Check className="size-3" strokeWidth={3} />,
    failed: <X className="size-3" strokeWidth={3} />,
    skipped: <Minus className="size-3" />,
    pending: <span className="font-mono text-[10px]">{String(number).padStart(2, "0")}</span>,
  }[status];
  return <span className={cn("grid size-6 shrink-0 place-items-center rounded-full border", MARKER[status])}>{icon}</span>;
}

/** One stage's execution record: timestamps, artifact and its own log lines (fetched on open). */
function StageDetails({ runId, stage }: { runId: string; stage: Stage }) {
  const [events, setEvents] = useState<RunEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    api.factory.stageEvents(runId, stage.key)
      .then((r) => !cancelled && setEvents(r.items))
      .catch((e) => !cancelled && setError(e instanceof ApiError ? e.message : String(e)));
    return () => {
      cancelled = true;
    };
  }, [runId, stage.key, stage.status, stage.completed_at]);

  const logs = (events ?? []).filter((e) => e.event_type !== "llm_call");
  const llmCalls = (events ?? []).length - logs.length;
  return (
    <div className="mt-2 space-y-2 border-l border-line pl-3 font-mono text-[11px] text-muted">
      <p>
        started {stage.started_at ? formatDateTime(stage.started_at) : "-"} · completed {stage.completed_at ? formatDateTime(stage.completed_at) : "-"}
        {stage.duration_ms != null && ` · ${formatDuration(stage.duration_ms)}`}
      </p>
      {stage.output_artifact && (
        <a href={api.factory.artifactUrl(runId, stage.output_artifact)} target="_blank" rel="noreferrer"
          className="inline-flex items-center gap-1 text-ink underline-offset-2 hover:underline">
          {stage.output_artifact} <ExternalLink className="size-3" />
        </a>
      )}
      {error && <p className="text-coral">{error}</p>}
      {events === null && !error && <p>Loading stage logs…</p>}
      {events !== null && (
        <>
          <p>{logs.length} log line{logs.length === 1 ? "" : "s"}{llmCalls ? ` · ${llmCalls} LLM call(s)` : ""}</p>
          <ol className="max-h-56 space-y-1 overflow-auto pr-1 font-sans text-[12px] leading-snug">
            {logs.slice(-40).map((e) => (
              <li key={e.id} className={cn(e.level === "error" ? "text-coral" : e.level === "warning" ? "text-ink" : "text-muted")}>
                <span className="font-mono text-[10px] text-muted">{formatTime(e.created_at)}</span> {e.message}
              </li>
            ))}
          </ol>
        </>
      )}
    </div>
  );
}

/** Vertical timeline of the nine factory stages, driven entirely by backend state. */
export function StageRail({ stages, runId }: { stages: Stage[]; runId?: string }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <ol className="relative">
      {stages.map((stage, i) => (
        <li key={stage.key} className="relative flex gap-3 pb-5 last:pb-0">
          {i < stages.length - 1 && (
            <span aria-hidden className={cn("absolute top-6 left-3 h-full w-px", stage.status === "completed" ? "bg-seaglass" : "bg-line")} />
          )}
          <Marker status={stage.status} number={stage.number} />
          <div className="min-w-0 flex-1 pt-0.5">
            <p className={cn("text-[13px] leading-tight", stage.status === "pending" ? "text-muted" : "font-medium text-ink")}>
              <span className="font-mono text-[11px] text-muted">{String(stage.number).padStart(2, "0")}</span> {stage.title}
            </p>
            <p className="mt-0.5 font-mono text-[10px] tracking-wide text-muted uppercase">
              {stage.status}
              {stage.duration_ms != null && ` · ${formatDuration(stage.duration_ms)}`}
            </p>
            {stage.summary && stage.status !== "pending" && <p className="mt-1 text-[12px] leading-snug text-muted">{stage.summary}</p>}
            {stage.error_message && <p className="mt-1 text-[12px] leading-snug text-coral">{stage.error_message}</p>}
            {runId && stage.status !== "pending" && (
              <button type="button" onClick={() => setOpen(open === stage.key ? null : stage.key)} aria-expanded={open === stage.key}
                className="mt-1 inline-flex items-center gap-1 font-mono text-[10px] tracking-wide text-muted uppercase hover:text-ink">
                <ChevronRight className={cn("size-3 transition-transform", open === stage.key && "rotate-90")} /> details & logs
              </button>
            )}
            {runId && open === stage.key && <StageDetails runId={runId} stage={stage} />}
          </div>
        </li>
      ))}
    </ol>
  );
}
