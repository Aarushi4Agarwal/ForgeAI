import { AlertTriangle, ArrowLeft, CheckCircle2, Loader2, XCircle } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { IterationComparisonChart, ScoreProgressionChart } from "@/components/charts/Charts";
import { PageHeader } from "@/components/PageHeader";
import { api, ApiError } from "@/services/api";
import type { EvaluationSummary } from "@/types/evaluation";
import { CATEGORY_LABEL, type IterationRecord, type OptimizationOverview } from "@/types/optimization";
import { cn } from "@/utils/cn";

function Section({ eyebrow, title, children }: { eyebrow: string; title: string; children: ReactNode }) {
  return (
    <section className="border-t border-line pt-8">
      <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">{eyebrow}</p>
      <h2 className="mt-2 mb-5 text-lg font-semibold tracking-tight">{title}</h2>
      {children}
    </section>
  );
}

function CaseLinks({ runId, keys, iteration, tone }: { runId: string; keys: string[]; iteration: number; tone?: "good" | "bad" }) {
  if (!keys.length) return <span className="text-muted">none</span>;
  return (
    <span className="flex flex-wrap gap-1.5">
      {keys.map((k) => (
        <Link key={k} to={`/runs/${runId}/evaluation?iteration=${iteration}#${k}`}
          className={cn("border px-1.5 font-mono text-[11px] hover:border-ink",
            tone === "good" ? "border-status-good text-status-good" : tone === "bad" ? "border-status-bad text-status-bad" : "border-line text-ink")}>
          {k}
        </Link>
      ))}
    </span>
  );
}

/** Repair timeline: pass rate and mean score of every evaluated version, on a fixed 0..100 % scale. */
function RepairTimeline({ summaries, shipped }: { summaries: EvaluationSummary[]; shipped: number | null }) {
  const target = summaries[0]?.acceptance_pass_rate ?? 0.8;
  return (
    <figure>
      <div className="grid grid-cols-[11rem_1fr_7rem] gap-x-4">
        <div />
        <div className="relative h-6 font-mono text-[10px] text-muted">
          <span className="absolute -translate-x-1/2" style={{ left: `${target * 100}%` }}>target {Math.round(target * 100)}%</span>
        </div>
        <div />
        {summaries.map((s) => (
          <div key={s.iteration} className="contents">
            <div className="flex flex-col justify-center border-t border-line py-3">
              <span className="text-[13px] text-ink">{s.iteration === 0 ? "Baseline" : `Iteration ${s.iteration}`}</span>
              <span className="font-mono text-[11px] text-muted">
                agent v{s.agent_version}{shipped === s.agent_version ? " · shipped" : ""}
              </span>
            </div>
            <div className="relative flex flex-col justify-center gap-1.5 border-t border-line py-3">
              <span aria-hidden className="absolute top-0 bottom-0 w-px border-l border-dashed border-ink/40" style={{ left: `${target * 100}%` }} />
              <div className={cn("h-3 rounded-r-[4px]", s.pass_rate >= target ? "bg-status-good" : "bg-coral")}
                style={{ width: `${s.pass_rate * 100}%` }} role="img" aria-label={`pass rate ${Math.round(s.pass_rate * 100)}%`} />
              <div className="h-1.5 rounded-r-[3px] bg-steel" style={{ width: `${s.mean_score * 100}%` }}
                role="img" aria-label={`mean score ${s.mean_score.toFixed(2)}`} />
            </div>
            <div className="flex flex-col justify-center border-t border-line py-3 text-right font-mono text-[12px]">
              <span className="text-ink">{s.passed}/{s.total} · {Math.round(s.pass_rate * 100)}%</span>
              <span className="text-muted">mean {s.mean_score.toFixed(3)}</span>
            </div>
          </div>
        ))}
      </div>
      <figcaption className="mt-3 text-[12px] text-muted">
        Thick bar = pass rate (green at or above the target), thin bar = mean score. Every version is evaluated on the same cases.
      </figcaption>
    </figure>
  );
}

function IterationCard({ runId, record }: { runId: string; record: IterationRecord }) {
  return (
    <article className="border border-line bg-ivory px-5 py-5">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-base font-semibold">
          Iteration {record.number}: v{record.agent_version_before} → v{record.agent_version_after}
        </h3>
        <span className={cn("inline-flex items-center gap-1.5 font-mono text-[11px] tracking-wide uppercase",
          record.improved ? "text-status-good" : "text-status-bad")}>
          {record.improved ? <CheckCircle2 className="size-3.5" /> : <XCircle className="size-3.5" />}
          {record.improved ? "Improved" : "No meaningful improvement"}
        </span>
      </header>
      <p className="mt-1 font-mono text-[12px] text-ink">
        pass rate {Math.round(record.pass_rate_before * 100)}% → {Math.round(record.pass_rate_after * 100)}% · mean score{" "}
        {record.score_before.toFixed(3)} → {record.score_after.toFixed(3)}
      </p>

      <dl className="mt-4 grid gap-x-6 gap-y-2 text-[13px] sm:grid-cols-[11rem_1fr]">
        <dt className="text-muted">Failures analysed</dt>
        <dd className="flex flex-wrap gap-x-3 gap-y-1">
          {record.failures_analyzed.map((k) => (
            <span key={k} className="font-mono text-[12px]">
              <Link to={`/runs/${runId}/evaluation?iteration=${record.number - 1}#${k}`} className="underline decoration-line underline-offset-4 hover:decoration-ink">{k}</Link>{" "}
              <span className="text-muted">{CATEGORY_LABEL[record.classifications[k]]}</span>
            </span>
          ))}
        </dd>
        <dt className="text-muted">Newly passing</dt><dd><CaseLinks runId={runId} keys={record.newly_passing} iteration={record.number} tone="good" /></dd>
        <dt className="text-muted">Regressions</dt><dd><CaseLinks runId={runId} keys={record.newly_failing} iteration={record.number} tone="bad" /></dd>
        <dt className="text-muted">Still failing</dt><dd><CaseLinks runId={runId} keys={record.remaining_failures} iteration={record.number} /></dd>
      </dl>

      <p className="mt-5 mb-2 font-mono text-[10px] tracking-[0.14em] text-muted uppercase">Targeted changes</p>
      <ol className="divide-y divide-line border-y border-line">
        {record.changes.map((c) => (
          <li key={c.repair_id} className="py-3 text-[13px]">
            <p className="text-ink">
              <span className="font-mono text-[12px]">{c.repair_id}</span> · <span className="font-mono text-[12px] text-muted">{c.component}</span>
            </p>
            <p className="mt-0.5 text-ink">{c.description}</p>
            <p className="mt-0.5 text-[12px] text-muted">Why: {c.reason}</p>
            <details className="mt-1.5">
              <summary className="cursor-pointer text-[12px] text-muted hover:text-ink">Before and after</summary>
              <div className="mt-2 grid gap-2 lg:grid-cols-2">
                {[c.before, c.after].map((v, i) => (
                  <pre key={i} className="max-h-56 overflow-auto bg-ivory-2 px-3 py-2 font-mono text-[11px] leading-relaxed whitespace-pre-wrap">
                    {typeof v === "string" ? v : JSON.stringify(v, null, 2)}
                  </pre>
                ))}
              </div>
            </details>
          </li>
        ))}
      </ol>
    </article>
  );
}

export function OptimizationPage() {
  const { runId = "" } = useParams();
  const [data, setData] = useState<OptimizationOverview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const load = () =>
      api.optimization
        .overview(runId)
        .then((o) => {
          if (cancelled) return;
          setData(o);
          if (o.status === "diagnosing" || o.status === "optimizing") timer = window.setTimeout(load, 5000);
        })
        .catch((e) => !cancelled && setError(e instanceof ApiError ? e.message : String(e)));
    void load();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [runId]);

  const back = (
    <Link to={`/runs/${runId}`} className="inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink">
      <ArrowLeft className="size-3.5" /> Back to run
    </Link>
  );
  if (error) return <div>{back}<p className="mt-6 border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm">{error}</p></div>;
  if (!data) return <div>{back}<p className="mt-6 font-mono text-[12px] text-muted">Loading optimization…</p></div>;

  const outcome = data.outcome;
  const baselineFailures = data.diagnoses["0"] ?? [];

  return (
    <div>
      {back}
      <div className="mt-4">
        <PageHeader
          eyebrow={`Optimization timeline · ${runId}`}
          title="Critic and targeted optimization"
          description="Every failed case is classified by a deterministic rule and explained by a critic. Each iteration applies targeted changes to one agent component, creates a new agent version and re-runs every case. At most three iterations."
        />
      </div>

      <div className="mt-10 space-y-10">
        {data.status === "not_started" && <p className="text-[13px] text-muted">Optimization starts after the baseline evaluation (stage 06).</p>}
        {(data.status === "diagnosing" || data.status === "optimizing") && (
          <p className="flex items-center gap-2 text-[13px] text-ink">
            <Loader2 className="size-4 animate-spin text-steel" />
            {data.status === "diagnosing" ? "Diagnosing failed cases…" : "Applying repairs and re-evaluating every case…"} Follow the run's execution log.
          </p>
        )}
        {data.status === "failed" && (
          <p className="flex gap-2 border-l-2 border-coral bg-coral/5 px-4 py-3 text-[13px]">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-coral" /> A stage failed; the run page shows the reason.
          </p>
        )}

        {outcome && (
          <div className={cn("border-l-2 px-5 py-4", outcome.accepted ? "border-status-good bg-status-good/5" : "border-coral bg-coral/5")}>
            <p className="text-sm font-semibold text-ink">
              {outcome.accepted ? "Accepted" : "Not accepted"}: shipped agent v{outcome.final_version} after {outcome.iterations_run} iteration(s)
            </p>
            <p className="mt-1 text-[13px] text-ink">
              {outcome.baseline.passed}/{outcome.baseline.total} → {outcome.final.passed}/{outcome.final.total} cases passing · mean score{" "}
              {outcome.baseline.mean_score.toFixed(3)} → {outcome.final.mean_score.toFixed(3)}
            </p>
            <p className="mt-2 text-[12px] text-muted">Stopped: {outcome.stop_explanation}</p>
            {outcome.stop_reason !== "acceptance_reached" && (
              <p className="text-[12px] text-muted">Acceptance rule: {outcome.acceptance_rule}.</p>
            )}
          </div>
        )}

        {data.summaries.length > 0 && (
          <Section eyebrow="Repair timeline" title="Score before and after every iteration">
            {data.summaries.length > 1 && (
              <div className="mb-8 grid gap-8 lg:grid-cols-2">
                <ScoreProgressionChart summaries={data.summaries} />
                <IterationComparisonChart summaries={data.summaries} />
              </div>
            )}
            <RepairTimeline summaries={data.summaries} shipped={outcome?.final_version ?? null} />
          </Section>
        )}

        {baselineFailures.length > 0 && (
          <Section eyebrow="Stage 07 · failure diagnosis" title={`Baseline failures (${baselineFailures.length})`}>
            <ul className="divide-y divide-line border-y border-line">
              {baselineFailures.map((d) => (
                <li key={d.case_key} className="grid gap-x-6 py-3 text-[13px] sm:grid-cols-[6rem_9rem_1fr]">
                  <Link to={`/runs/${runId}/evaluation?iteration=0#${d.case_key}`} className="font-mono text-[12px] underline decoration-line underline-offset-4 hover:decoration-ink">{d.case_key}</Link>
                  <span className="font-mono text-[11px] tracking-wide text-coral uppercase">{CATEGORY_LABEL[d.category]}</span>
                  <span className="text-ink">{d.root_cause ?? d.decided_by}</span>
                </li>
              ))}
            </ul>
          </Section>
        )}

        {data.iterations.length > 0 && (
          <Section eyebrow="Stage 08 · targeted optimization" title="Iterations">
            <div className="space-y-4">{data.iterations.map((r) => <IterationCard key={r.number} runId={runId} record={r} />)}</div>
          </Section>
        )}

        {outcome && outcome.change_log.length > 0 && (
          <Section eyebrow="Change log" title="Every modification">
            <table className="w-full border-collapse text-left text-[12px]">
              <thead>
                <tr className="border-b border-ink font-mono text-[10px] tracking-[0.14em] text-muted uppercase">
                  <th className="py-2 pr-3 font-normal">Iter.</th><th className="py-2 pr-3 font-normal">Version</th>
                  <th className="py-2 pr-3 font-normal">Change</th><th className="py-2 pr-3 font-normal">Addresses</th>
                  <th className="py-2 font-normal">Mean score</th>
                </tr>
              </thead>
              <tbody>
                {outcome.change_log.map((c) => (
                  <tr key={`${c.iteration}-${c.repair_id}`} className="border-b border-line align-top">
                    <td className="py-2 pr-3 font-mono">{c.iteration}</td>
                    <td className="py-2 pr-3 font-mono">v{c.agent_version}</td>
                    <td className="py-2 pr-3"><span className="font-mono">{c.repair_id}</span> · {c.component}</td>
                    <td className="py-2 pr-3 font-mono">{c.addresses.join(", ")}</td>
                    <td className="py-2 font-mono">{c.score_before.toFixed(3)} → {c.score_after.toFixed(3)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        )}
      </div>
    </div>
  );
}
