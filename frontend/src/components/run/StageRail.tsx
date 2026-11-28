import { Check, Loader2, Minus, X } from "lucide-react";

import type { Stage, StageStatus } from "@/types/factory";
import { cn } from "@/utils/cn";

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

/** Vertical timeline of the nine factory stages, driven entirely by backend state. */
export function StageRail({ stages }: { stages: Stage[] }) {
  return (
    <ol className="relative">
      {stages.map((stage, i) => (
        <li key={stage.key} className="relative flex gap-3 pb-5 last:pb-0">
          {i < stages.length - 1 && (
            <span aria-hidden className={cn("absolute top-6 left-3 h-full w-px", stage.status === "completed" ? "bg-seaglass" : "bg-line")} />
          )}
          <Marker status={stage.status} number={stage.number} />
          <div className="min-w-0 pt-0.5">
            <p className={cn("text-[13px] leading-tight", stage.status === "pending" ? "text-muted" : "font-medium text-ink")}>
              <span className="font-mono text-[11px] text-muted">{String(stage.number).padStart(2, "0")}</span> {stage.title}
            </p>
            <p className="mt-0.5 font-mono text-[10px] tracking-wide text-muted uppercase">
              {stage.status}
              {stage.duration_ms != null && ` · ${formatDuration(stage.duration_ms)}`}
            </p>
            {stage.summary && stage.status !== "pending" && <p className="mt-1 text-[12px] leading-snug text-muted">{stage.summary}</p>}
            {stage.error_message && <p className="mt-1 text-[12px] leading-snug text-coral">{stage.error_message}</p>}
          </div>
        </li>
      ))}
    </ol>
  );
}
