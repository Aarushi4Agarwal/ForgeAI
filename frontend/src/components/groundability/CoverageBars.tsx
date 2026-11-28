import type { CoverageReport } from "@/types/groundability";

import { COVERAGE, CoverageStatusBadge } from "./CoverageStatusBadge";

/** Visible scale: scores above ~0.8 are rare for MiniLM, so 0..0.8 keeps bars readable. */
const SCALE_MAX = 0.8;
const pct = (score: number) => `${(Math.min(score, SCALE_MAX) / SCALE_MAX) * 100}%`;

/**
 * Best evidence score per topic against the two decision thresholds.
 * The bar length is retrieval strength; the colour/icon/label is the final
 * status, which also depends on the verifier (so a long bar can still be
 * "unsupported" and the chart makes that visible).
 */
export function CoverageBars({ report }: { report: CoverageReport }) {
  const { weak_score: weak, strong_score: strong } = report.thresholds;
  return (
    <figure>
      <div className="grid grid-cols-[minmax(10rem,16rem)_1fr] gap-x-4">
        {/* threshold header */}
        <div />
        <div className="relative h-6 font-mono text-[10px] text-muted">
          <span className="absolute -translate-x-1/2" style={{ left: pct(weak) }}>weak {weak.toFixed(2)}</span>
          <span className="absolute -translate-x-1/2" style={{ left: pct(strong) }}>strong {strong.toFixed(2)}</span>
        </div>

        {report.topics.map((topic) => (
          <div key={topic.topic} className="contents">
            <div className="flex min-w-0 flex-col justify-center border-t border-line py-2.5">
              <span className="truncate text-[13px] text-ink" title={topic.topic}>{topic.topic}</span>
              <CoverageStatusBadge status={topic.status} className="mt-0.5 text-[10px]" />
            </div>
            <div
              className="group relative flex items-center border-t border-line py-2.5"
              title={`${topic.topic}\nbest score ${topic.best_score.toFixed(3)}\n${topic.decided_by}`}
            >
              {/* threshold rules */}
              <span aria-hidden className="absolute top-0 bottom-0 w-px border-l border-dashed border-muted/50" style={{ left: pct(weak) }} />
              <span aria-hidden className="absolute top-0 bottom-0 w-px border-l border-dashed border-ink/40" style={{ left: pct(strong) }} />
              <div className="relative flex w-full items-center gap-2">
                <div
                  className={`h-2.5 rounded-r-[4px] ${COVERAGE[topic.status].fill} transition-opacity group-hover:opacity-80`}
                  style={{ width: pct(topic.best_score) }}
                  role="img"
                  aria-label={`${topic.topic}: best score ${topic.best_score.toFixed(2)}, ${COVERAGE[topic.status].label}`}
                />
                <span className="font-mono text-[11px] text-ink">{topic.best_score.toFixed(2)}</span>
              </div>
            </div>
          </div>
        ))}
      </div>
      <figcaption className="mt-3 text-[12px] text-muted">
        Bar = best cosine similarity of any retrieved passage. Status combines this with the LLM verifier: similarity alone never makes a topic supported.
      </figcaption>
    </figure>
  );
}
