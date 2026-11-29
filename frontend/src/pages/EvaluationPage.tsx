import { AlertTriangle, ArrowLeft, Loader2 } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { CATEGORY_LABEL, CaseRow } from "@/components/evaluation/CaseRow";
import { FailureAutopsy } from "@/components/evaluation/FailureAutopsy";
import { PageHeader } from "@/components/PageHeader";
import { api, ApiError } from "@/services/api";
import type { EvalCategory, EvaluationCase, EvaluationOverview, EvaluationSummary } from "@/types/evaluation";
import type { OptimizationOverview } from "@/types/optimization";
import { cn } from "@/utils/cn";

const CATEGORIES: EvalCategory[] = ["answerable", "edge_case", "multi_document", "ambiguous", "out_of_scope"];
type StatusFilter = "all" | "passed" | "failed";

function Section({ eyebrow, title, children }: { eyebrow: string; title: string; children: ReactNode }) {
  return (
    <section className="border-t border-line pt-8">
      <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">{eyebrow}</p>
      <h2 className="mt-2 mb-5 text-lg font-semibold tracking-tight">{title}</h2>
      {children}
    </section>
  );
}

function Tile({ label, value, sub, tone }: { label: string; value: string; sub: string; tone?: "good" | "bad" }) {
  return (
    <div className="border border-line bg-ivory px-5 py-4">
      <p className="font-mono text-[11px] tracking-wider text-muted uppercase">{label}</p>
      <p className={cn("mt-2 text-3xl font-semibold tracking-tight",
        tone === "good" ? "text-status-good" : tone === "bad" ? "text-status-bad" : "text-ink")}>{value}</p>
      <p className="mt-1 text-[12px] text-muted">{sub}</p>
    </div>
  );
}

/** A 0..1 metric as a bar on a fixed full-width scale (no truncated axis). */
function MetricBar({ label, value, hint }: { label: string; value: number | null; hint: string }) {
  return (
    <div className="grid grid-cols-[9rem_1fr_3rem] items-center gap-3 border-t border-line py-2.5" title={hint}>
      <span className="text-[13px] text-ink">{label}</span>
      <div className="h-2.5 bg-ivory-2" role="img" aria-label={`${label}: ${value == null ? "not applicable" : value.toFixed(2)}`}>
        {value != null && <div className="h-full rounded-r-[4px] bg-steel" style={{ width: `${value * 100}%` }} />}
      </div>
      <span className="text-right font-mono text-[12px] text-ink">{value == null ? "n/a" : value.toFixed(2)}</span>
    </div>
  );
}

function Summary({ summary }: { summary: EvaluationSummary }) {
  const target = summary.acceptance_pass_rate;
  return (
    <div className="space-y-8">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Tile label="Pass rate" value={`${Math.round(summary.pass_rate * 100)}%`}
          sub={`${summary.passed} of ${summary.total} cases · target ${Math.round(target * 100)}% ${summary.meets_acceptance ? "met" : "not met"}`}
          tone={summary.meets_acceptance ? "good" : "bad"} />
        <Tile label="Mean score" value={summary.mean_score.toFixed(2)} sub={`a case passes at ≥ ${summary.case_pass_threshold.toFixed(2)} and all hard gates`} />
        <Tile label="Failed" value={String(summary.failed)}
          sub={summary.unscored ? `${summary.unscored} unscored (judge failed, counted as 0)` : "every failure has a written reason"} />
        <Tile label="Run time" value={`${Math.round(summary.duration_seconds / 60)} min`}
          sub={`agent ${summary.agent_model} · judge ${summary.judge_model}`} />
      </div>

      <div className="grid gap-10 lg:grid-cols-2">
        <div>
          <p className="mb-2 font-mono text-[11px] tracking-[0.14em] text-muted uppercase">Mean per metric</p>
          <MetricBar label="Groundedness" value={summary.metrics.groundedness} hint="Judge label, capped when the answer has numbers found in no passage" />
          <MetricBar label="Correctness" value={summary.metrics.correctness} hint="1 − (contradicted facts + unsupported numbers) / expected facts" />
          <MetricBar label="Completeness" value={summary.metrics.completeness} hint="Expected facts covered (literal match or judge 'stated')" />
          <MetricBar label="Citation" value={summary.metrics.citation_score} hint="Valid citations + expected source documents cited" />
          <MetricBar label="Refusal accuracy" value={summary.metrics.refusal_accuracy} hint="Declined exactly when it should" />
        </div>
        <div>
          <p className="mb-2 font-mono text-[11px] tracking-[0.14em] text-muted uppercase">Passed per category</p>
          {CATEGORIES.filter((c) => summary.by_category[c]).map((c) => {
            const cat = summary.by_category[c]!;
            return (
              <div key={c} className="grid grid-cols-[9rem_1fr_3rem] items-center gap-3 border-t border-line py-2.5">
                <span className="text-[13px] text-ink">{CATEGORY_LABEL[c]}</span>
                <div className="flex h-2.5 gap-px" role="img" aria-label={`${CATEGORY_LABEL[c]}: ${cat.passed} of ${cat.total} passed`}>
                  {Array.from({ length: cat.total }, (_, i) => (
                    <span key={i} className={cn("h-full flex-1", i < cat.passed ? "bg-status-good" : "bg-status-bad/70")} />
                  ))}
                </div>
                <span className="text-right font-mono text-[12px] text-ink">{cat.passed}/{cat.total}</span>
              </div>
            );
          })}
          <p className="mt-3 text-[12px] text-muted">Green segments passed, red failed. One segment per case.</p>
        </div>
      </div>

      {summary.same_model_as_agent && (
        <p className="border-l-2 border-brass bg-brass/10 px-4 py-3 text-[13px] text-ink">
          The judge runs on the same model as the agent ({summary.judge_model}). To limit self-preference it never sees the
          agent's name or prompt, judges facts one at a time in a shuffled order, and its verdicts are combined with
          deterministic checks. Set FORGE_JUDGE_MODEL to use a different judge.
        </p>
      )}
    </div>
  );
}

export function EvaluationPage() {
  const { runId = "" } = useParams();
  const [overview, setOverview] = useState<EvaluationOverview | null>(null);
  const [cases, setCases] = useState<EvaluationCase[] | null>(null);
  const [category, setCategory] = useState<EvalCategory | "all">("all");
  const [status, setStatus] = useState<StatusFilter>("all");
  // Deep link: /runs/{id}/evaluation#TC-012 opens that case.
  const [open, setOpen] = useState<string | null>(() => window.location.hash.slice(1) || null);
  const [error, setError] = useState<string | null>(null);
  const [optimization, setOptimization] = useState<OptimizationOverview | null>(null);
  // null = latest; deep link: /runs/{id}/evaluation?iteration=0#TC-012
  const [iteration, setIteration] = useState<number | null>(() => {
    const value = new URLSearchParams(window.location.search).get("iteration");
    return value === null || Number.isNaN(Number(value)) ? null : Number(value);
  });

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const load = () =>
      api.evaluations
        .overview(runId)
        .then((o) => {
          if (cancelled) return;
          setOverview(o);
          if (o.status === "generating" || o.status === "evaluating") timer = window.setTimeout(load, 4000);
          if (o.status === "evaluated") void api.optimization.overview(runId).then((x) => !cancelled && setOptimization(x));
        })
        .catch((e) => !cancelled && setError(e instanceof ApiError ? e.message : String(e)));
    void load();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [runId]);

  const ready = overview?.status;
  useEffect(() => {
    if (!ready || ready === "not_started" || ready === "generating") return;
    let cancelled = false;
    api.evaluations
      .cases(runId, {
        category: category === "all" ? undefined : category,
        passed: status === "all" ? undefined : status === "passed",
        iteration: iteration ?? undefined,
      })
      .then((list) => !cancelled && setCases(list.items))
      .catch((e) => !cancelled && setError(e instanceof ApiError ? e.message : String(e)));
    return () => {
      cancelled = true;
    };
  }, [runId, ready, category, status, iteration, overview?.progress?.done]);

  const back = (
    <Link to={`/runs/${runId}`} className="inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink">
      <ArrowLeft className="size-3.5" /> Back to run
    </Link>
  );
  if (error) return <div>{back}<p className="mt-6 border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm">{error}</p></div>;
  if (!overview) return <div>{back}<p className="mt-6 font-mono text-[12px] text-muted">Loading evaluation…</p></div>;

  const latest = iteration == null ? overview.latest : overview.iterations.find((s) => s.iteration === iteration) ?? null;
  const progress = overview.progress;
  const shownIteration = latest?.iteration ?? 0;
  const diagnosisFor = (key: string) => optimization?.diagnoses[String(shownIteration)]?.find((d) => d.case_key === key);

  return (
    <div>
      {back}
      <div className="mt-4">
        <PageHeader
          eyebrow={`Evaluation Laboratory · ${runId}`}
          title="Evaluation results"
          description="Every case was generated from the documents, answered by the generated agent, then checked deterministically and by an LLM judge. Expand a case to see why it passed or failed."
        />
      </div>

      <div className="mt-10 space-y-10">
        {overview.status === "not_started" && (
          <p className="text-[13px] text-muted">Evaluation starts after stage 04 (agent generation) has completed.</p>
        )}
        {overview.status === "generating" && (
          <p className="flex items-center gap-2 text-[13px] text-ink">
            <Loader2 className="size-4 animate-spin text-steel" /> Generating test cases from the documents. Each case is
            validated before it is accepted; follow the run's execution log for every draft.
          </p>
        )}
        {overview.status === "evaluating" && progress && (
          <div>
            <p className="flex items-center gap-2 text-[13px] text-ink">
              <Loader2 className="size-4 animate-spin text-steel" />
              {progress.phase === "answering" ? "The agent is answering" : "Checking and judging"} case {progress.done} of {progress.total}
            </p>
            <div className="mt-2 h-1.5 bg-ivory-2" role="progressbar" aria-valuemin={0} aria-valuemax={progress.total * 2}
              aria-valuenow={progress.done + (progress.phase === "judging" ? progress.total : 0)}>
              <div className="h-full bg-seaglass transition-[width]"
                style={{ width: `${((progress.done + (progress.phase === "judging" ? progress.total : 0)) / (progress.total * 2)) * 100}%` }} />
            </div>
          </div>
        )}
        {overview.status === "failed" && (
          <p className="flex gap-2 border-l-2 border-coral bg-coral/5 px-4 py-3 text-[13px]">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-coral" />
            Evaluation failed. The run page shows the stage error and the execution log shows every attempt.
          </p>
        )}

        {overview.iterations.length > 1 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="mr-1 font-mono text-[11px] tracking-wider text-muted uppercase">Show iteration</span>
            {overview.iterations.map((s) => (
              <button key={s.iteration} type="button" onClick={() => setIteration(s.iteration)}
                aria-pressed={shownIteration === s.iteration}
                className={cn("border px-2.5 py-1 font-mono text-[11px]",
                  shownIteration === s.iteration ? "border-ink bg-ink text-ivory" : "border-line text-muted hover:border-ink hover:text-ink")}>
                {s.iteration === 0 ? "baseline" : `iteration ${s.iteration}`} · v{s.agent_version} · {s.passed}/{s.total}
              </button>
            ))}
            <Link to={`/runs/${runId}/optimization`} className="ml-2 text-[12px] text-muted underline decoration-brass underline-offset-4 hover:text-ink">
              Optimization timeline
            </Link>
          </div>
        )}

        {latest && (
          <Section eyebrow={`Iteration ${latest.iteration} · agent v${latest.agent_version}`} title="Scorecard">
            <Summary summary={latest} />
          </Section>
        )}

        {overview.case_count > 0 && (
          <Section eyebrow={`${overview.case_count} generated cases${overview.rejected_count ? ` · ${overview.rejected_count} drafts rejected` : ""}`} title="Test suite">
            {overview.dataset_notes.length > 0 && (
              <ul className="mb-4 list-disc pl-5 text-[12px] text-muted">{overview.dataset_notes.map((n) => <li key={n}>{n}</li>)}</ul>
            )}
            <div className="mb-4 flex flex-wrap items-center gap-2">
              {(["all", ...CATEGORIES] as const).map((c) => (
                <button key={c} type="button" onClick={() => setCategory(c)} aria-pressed={category === c}
                  className={cn("border px-2.5 py-1 font-mono text-[11px] tracking-wide uppercase",
                    category === c ? "border-ink bg-ink text-ivory" : "border-line text-muted hover:border-ink hover:text-ink")}>
                  {c === "all" ? "All" : CATEGORY_LABEL[c]}
                  {c !== "all" && overview.cases_by_category[c] ? ` · ${overview.cases_by_category[c]}` : ""}
                </button>
              ))}
              <span className="mx-2 h-4 w-px bg-line" />
              {(["all", "passed", "failed"] as const).map((s) => (
                <button key={s} type="button" onClick={() => setStatus(s)} aria-pressed={status === s} disabled={!latest}
                  className={cn("border px-2.5 py-1 font-mono text-[11px] tracking-wide uppercase disabled:opacity-40",
                    status === s ? "border-ink bg-ink text-ivory" : "border-line text-muted hover:border-ink hover:text-ink")}>
                  {s}
                </button>
              ))}
            </div>
            {cases === null ? (
              <p className="font-mono text-[12px] text-muted">Loading cases…</p>
            ) : cases.length === 0 ? (
              <p className="text-[13px] text-muted">No case matches these filters.</p>
            ) : (
              <ul className="border-t border-ink">
                {cases.map((c) => (
                  <CaseRow key={c.case_key} item={c} open={open === c.case_key}
                    onToggle={() => setOpen(open === c.case_key ? null : c.case_key)}
                    autopsy={(() => {
                      const d = c.result && !c.result.passed ? diagnosisFor(c.case_key) : undefined;
                      return d ? <FailureAutopsy diagnosis={d} iterations={optimization?.iterations ?? []} /> : undefined;
                    })()} />
                ))}
              </ul>
            )}
          </Section>
        )}
      </div>
    </div>
  );
}
