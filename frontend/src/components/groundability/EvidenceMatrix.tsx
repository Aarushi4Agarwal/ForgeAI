import type { CoverageReport } from "@/types/groundability";

const SCALE_MAX = 0.8;

/**
 * Topic × document heatmap of the best retrieved score (single sequential
 * hue, light → dark). Numbers are printed in every cell, so the colour is
 * never the only carrier of the value.
 */
export function EvidenceMatrix({ report }: { report: CoverageReport }) {
  const documents = [...new Set(report.topics.flatMap((t) => t.evidence.map((e) => e.filename)))].sort();
  const best = (topic: string, filename: string) =>
    report.topics
      .find((t) => t.topic === topic)!
      .evidence.filter((e) => e.filename === filename)
      .reduce<number | null>((max, e) => (max === null || e.score > max ? e.score : max), null);

  return (
    <div className="overflow-x-auto">
      <table className="w-full border-separate border-spacing-[2px] text-left">
        <thead>
          <tr>
            <th className="pr-3 font-mono text-[10px] font-normal tracking-[0.14em] text-muted uppercase">Topic</th>
            {documents.map((d) => (
              <th key={d} className="px-2 font-mono text-[10px] font-normal text-muted" title={d}>
                <span className="block max-w-36 truncate">{d}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {report.topics.map((topic) => (
            <tr key={topic.topic}>
              <td className="max-w-56 truncate pr-3 text-[12px] text-ink" title={topic.topic}>{topic.topic}</td>
              {documents.map((d) => {
                const score = best(topic.topic, d);
                const strength = score === null ? 0 : Math.max(0, Math.min(score, SCALE_MAX)) / SCALE_MAX;
                return (
                  <td
                    key={d}
                    title={score === null ? `${d}: not in the top ${report.thresholds.top_k} passages` : `${d}: best score ${score.toFixed(3)}`}
                    className="h-9 min-w-20 rounded-[3px] px-2 text-center font-mono text-[11px]"
                    style={{
                      backgroundColor: score === null ? "var(--color-ivory-2)" : `color-mix(in oklab, var(--color-status-good) ${Math.round(strength * 85)}%, var(--color-ivory))`,
                      color: strength > 0.55 ? "var(--color-ivory)" : "var(--color-ink)",
                    }}
                  >
                    {score === null ? "—" : score.toFixed(2)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-[12px] text-muted">Darker = stronger evidence in that document. "—" means none of its passages ranked in the top {report.thresholds.top_k}.</p>
    </div>
  );
}
