import { CheckCircle2, CircleDashed, XCircle } from "lucide-react";

import type { CoverageStatus } from "@/types/groundability";
import { cn } from "@/utils/cn";

/** Status always ships as icon + label + colour, never colour alone. */
export const COVERAGE: Record<CoverageStatus, { label: string; icon: typeof CheckCircle2; text: string; fill: string }> = {
  supported: { label: "Supported", icon: CheckCircle2, text: "text-status-good", fill: "bg-status-good" },
  partially_supported: { label: "Partial", icon: CircleDashed, text: "text-status-warn", fill: "bg-status-warn" },
  unsupported: { label: "Unsupported", icon: XCircle, text: "text-status-bad", fill: "bg-status-bad" },
};

export function CoverageStatusBadge({ status, className }: { status: CoverageStatus; className?: string }) {
  const { label, icon: Icon, text } = COVERAGE[status];
  return (
    <span className={cn("inline-flex items-center gap-1.5 font-mono text-[11px] tracking-wide uppercase", text, className)}>
      <Icon className="size-3.5" strokeWidth={2} />
      {label}
    </span>
  );
}
