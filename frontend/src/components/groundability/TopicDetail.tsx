import { ChevronRight } from "lucide-react";
import { useState } from "react";

import type { TopicCoverage } from "@/types/groundability";
import { cn } from "@/utils/cn";

import { CoverageStatusBadge } from "./CoverageStatusBadge";

/** Expandable evidence ledger for one required topic. */
export function TopicDetail({ topic }: { topic: TopicCoverage }) {
  const [open, setOpen] = useState(topic.status !== "supported");
  return (
    <li className="border-b border-line">
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="flex w-full items-center gap-3 py-3.5 text-left">
        <ChevronRight className={cn("size-4 shrink-0 text-muted transition-transform", open && "rotate-90")} />
        <span className="min-w-0 flex-1 text-sm font-medium text-ink">{topic.topic}</span>
        <span className="font-mono text-[11px] text-muted">{topic.best_score.toFixed(2)}</span>
        <CoverageStatusBadge status={topic.status} className="w-32 justify-end" />
      </button>
      {open && (
        <div className="space-y-4 pb-5 pl-7">
          <dl className="grid gap-x-6 gap-y-2 text-[13px] sm:grid-cols-[8rem_1fr]">
            <dt className="font-mono text-[11px] tracking-wider text-muted uppercase">Decided by</dt>
            <dd className="text-ink">{topic.decided_by}</dd>
            <dt className="font-mono text-[11px] tracking-wider text-muted uppercase">Verifier</dt>
            <dd className="text-ink">{topic.verifier_verdict ? `${topic.verifier_verdict.replace("_", " ")}: ${topic.rationale}` : topic.rationale}</dd>
            {topic.missing_aspects.length > 0 && (
              <>
                <dt className="font-mono text-[11px] tracking-wider text-muted uppercase">Not covered</dt>
                <dd className="text-ink">{topic.missing_aspects.join(" · ")}</dd>
              </>
            )}
            <dt className="font-mono text-[11px] tracking-wider text-muted uppercase">Recommendation</dt>
            <dd className="text-ink">{topic.recommendation}</dd>
          </dl>
          <ol className="space-y-2">
            {topic.evidence.map((e) => (
              <li key={e.chunk_id} className={cn("border px-3 py-2", e.cited_by_verifier ? "border-status-good/50 bg-status-good/5" : "border-line bg-ivory-2/40")}>
                <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-muted">
                  <span>
                    <span className="text-ink">{e.label}</span> · {e.filename} · {e.location}
                  </span>
                  <span>
                    {e.cited_by_verifier && <span className="mr-2 text-status-good">cited by verifier</span>}
                    score {e.score.toFixed(3)}
                  </span>
                </div>
                <p className="mt-1 text-[12.5px] leading-relaxed whitespace-pre-wrap text-ink/85">{e.snippet}</p>
              </li>
            ))}
          </ol>
        </div>
      )}
    </li>
  );
}
