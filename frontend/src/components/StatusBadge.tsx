import type { HealthState } from "@/types/api";
import { cn } from "@/utils/cn";

const STYLES: Record<HealthState | "unknown", { label: string; dot: string; chip: string }> = {
  ok: { label: "Operational", dot: "bg-seaglass", chip: "border-seaglass/40 bg-seaglass/10 text-ink" },
  degraded: { label: "Degraded", dot: "bg-coral", chip: "border-coral/40 bg-coral/10 text-ink" },
  down: { label: "Down", dot: "bg-coral", chip: "border-coral bg-coral text-ivory" },
  unknown: { label: "Unknown", dot: "bg-muted", chip: "border-line bg-ivory-2 text-muted" },
};

export function StatusDot({ status, className }: { status: HealthState | "unknown"; className?: string }) {
  return <span aria-hidden className={cn("inline-block size-2 shrink-0 rounded-full", STYLES[status].dot, className)} />;
}

export function StatusBadge({ status, label }: { status: HealthState | "unknown"; label?: string }) {
  const style = STYLES[status];
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-sm border px-2 py-0.5 font-mono text-[11px] uppercase tracking-wider", style.chip)}>
      <StatusDot status={status} className={status === "down" ? "bg-ivory" : undefined} />
      {label ?? style.label}
    </span>
  );
}
