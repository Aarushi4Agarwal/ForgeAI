import { ArrowLeft, BadgeCheck, CheckCircle2, Download, MessageSquareText, ShieldX, XCircle } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { Button } from "@/components/Button";
import { IterationComparisonChart, PassFailChart, ScoreProgressionChart } from "@/components/charts/Charts";
import { PageHeader } from "@/components/PageHeader";
import { api, ApiError } from "@/services/api";
import type { EvaluationSummary } from "@/types/evaluation";
import type { FinalReport } from "@/types/report";
import { cn } from "@/utils/cn";
import { formatDateTime, humanize } from "@/utils/format";

/** Never round a non-perfect rate up to 100 % (mirrors report_generator._pct). */
function pct(value: number): string {
  if (value >= 1) return "100%";
  const p = value * 100;
  return p > 99.4 ? `${Math.min(p, 99.9).toFixed(1)}%` : `${Math.round(p)}%`;
}

function Section({ n, title, children }: { n: number; title: string; children: ReactNode }) {
  return (
    <section id={`s${n}`} className="scroll-mt-20 border-t border-line pt-7">
      <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">{String(n).padStart(2, "0")}</p>
      <h2 className="mt-1 mb-4 text-lg font-semibold tracking-tight">{title}</h2>
      {children}
    </section>
  );
}

function Bullets({ items, empty = "None." }: { items: string[]; empty?: string }) {
  if (!items.length) return <p className="text-[13px] text-muted">{empty}</p>;
  return <ul className="list-disc space-y-1.5 pl-5 text-[13px] text-ink">{items.map((x) => <li key={x}>{x}</li>)}</ul>;
}

function Rows({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="divide-y divide-line border-y border-line">
      {rows.map(([k, v]) => (
        <div key={k} className="grid gap-2 py-2.5 sm:grid-cols-[13rem_1fr]">
          <dt className="text-[13px] text-muted">{k}</dt>
          <dd className="text-[13px] break-words text-ink">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function ReportPage() {
  const { runId = "" } = useParams();
  const [report, setReport] = useState<FinalReport | null>(null);
  const [error, setError] = useState<{ status: number; message: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    api.reports.get(runId)
      .then((r) => !cancelled && setReport(r))
      .catch((e) => !cancelled && setError(e instanceof ApiError ? { status: e.status, message: e.message } : { status: 0, message: String(e) }));
    return () => {
      cancelled = true;
    };
  }, [runId]);

  const back = (
    <Link to={`/runs/${runId}`} className="inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink">
      <ArrowLeft className="size-3.5" /> Back to run
    </Link>
  );
  if (error) {
    return (
      <div>
        {back}
        <div className={cn("mt-6 px-5 py-4 text-sm", error.status === 409 ? "border border-dashed border-line" : "border-l-2 border-coral bg-coral/5")}>
          <p className="text-ink">{error.status === 409 ? "The report is not ready yet." : "The report could not be loaded."}</p>
          <p className="mt-1 text-[13px] text-muted">{error.message}</p>
        </div>
      </div>
    );
  }
  if (!report) return <p className="font-mono text-[12px] text-muted">Loading report…</p>;

  const r = report;
  const c = r.certification;
  const certified = c.status === "certified";
  // Summaries for the charts: the per-iteration scorecards carried by the report.
  const summaries: EvaluationSummary[] = r.iterations.map((it) => ({
    ...r.initial, iteration: it.iteration, agent_version: it.agent_version, passed: it.passed, total: it.total,
    failed: it.total - it.passed, unscored: 0, pass_rate: it.pass_rate, mean_score: it.mean_score,
    by_category: it.by_category as EvaluationSummary["by_category"],
  }));

  return (
    <div>
      {back}
      <div className="mt-4">
        <PageHeader
          eyebrow={`Final Quality Report · ${r.run_id}`}
          title={r.agent.name}
          description={r.agent.purpose}
          actions={
            <>
              <a href={api.reports.downloadUrl(r.run_id, "markdown")} download><Button><Download className="size-3.5" /> Markdown</Button></a>
              <a href={api.reports.downloadUrl(r.run_id, "json")} download><Button><Download className="size-3.5" /> JSON</Button></a>
              <Link to={`/agents/${r.agent.agent_id}/playground`}><Button variant="primary"><MessageSquareText className="size-3.5" /> Playground</Button></Link>
            </>
          }
        />
      </div>

      {/* Certification verdict */}
      <div className={cn("mt-8 grid gap-6 border px-6 py-5 lg:grid-cols-[1fr_1.3fr]", certified ? "border-status-good/40 bg-status-good/5" : "border-coral/50 bg-coral/5")}>
        <div>
          <p className="flex items-center gap-2 font-mono text-[11px] tracking-[0.16em] uppercase">
            {certified ? <BadgeCheck className="size-4 text-status-good" /> : <ShieldX className="size-4 text-coral" />}
            <span className={certified ? "text-status-good" : "text-coral"}>{certified ? "Certified" : "Not certified"}</span>
          </p>
          <p className="mt-3 text-3xl font-semibold tracking-tight text-ink tabular-nums">
            {r.final.passed}/{r.final.total} <span className="text-lg text-muted">passed · {pct(c.final_pass_rate)}</span>
          </p>
          <p className="mt-1 font-mono text-[12px] text-muted">
            final score {c.final_score.toFixed(3)} · shipped v{c.final_version} · baseline {r.initial.mean_score.toFixed(3)} ({r.initial.passed}/{r.initial.total})
          </p>
          <p className="mt-3 text-[12px] text-muted">{c.rule}</p>
        </div>
        <ul className="space-y-2">
          {c.checks.map((ch) => (
            <li key={ch.name} className="flex gap-2 text-[13px]">
              {ch.passed ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-status-good" /> : <XCircle className="mt-0.5 size-4 shrink-0 text-status-bad" />}
              <span><span className="font-mono text-[12px] text-ink">{humanize(ch.name)}</span> <span className="text-muted">{ch.detail}</span></span>
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-8 grid gap-8 lg:grid-cols-2">
        <ScoreProgressionChart summaries={summaries} />
        <IterationComparisonChart summaries={summaries} />
      </div>
      <div className="mt-6"><PassFailChart summary={{ ...r.final }} /></div>

      <div className="mt-10 space-y-10">
        <Section n={1} title="Agent overview">
          <Rows rows={[
            ["Agent", `${r.agent.agent_id} · v${r.agent.version}`],
            ["Audience", r.agent.audience.join(", ")],
            ["Tone", r.agent.tone],
            ["Models", `agent ${r.agent.agent_model} · judge ${r.agent.judge_model}`],
            ["Brief", r.agent.brief ?? "-"],
          ]} />
        </Section>

        <Section n={2} title="Original requirements (approved)">
          <Rows rows={Object.entries(r.requirements).map(([k, v]) => [humanize(k), Array.isArray(v) ? v.join(" · ") || "none" : v])} />
        </Section>

        <Section n={3} title="Groundability assessment">
          <p className="mb-3 text-[13px] text-ink">
            Coverage {Math.round(r.groundability.summary.coverage_ratio * 100)}%: {r.groundability.summary.supported} supported,{" "}
            {r.groundability.summary.partially_supported} partial, {r.groundability.summary.unsupported} unsupported.
          </p>
          <table className="w-full text-left text-[13px]">
            <thead className="font-mono text-[10px] tracking-wider text-muted uppercase">
              <tr className="border-b border-line"><th className="py-2 font-normal">Topic</th><th className="py-2 font-normal">Status</th><th className="py-2 font-normal">Best score</th><th className="py-2 font-normal">Documents</th></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {r.groundability.topics.map((t) => (
                <tr key={t.topic}>
                  <td className="py-2 text-ink">{t.topic}</td>
                  <td className="py-2 font-mono text-[11px] uppercase">{humanize(t.status)}</td>
                  <td className="py-2 font-mono text-[12px]">{t.best_score.toFixed(2)}</td>
                  <td className="py-2 text-muted">{t.documents.join(", ") || "-"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>

        <Section n={4} title="Generated agent definition (shipped version)">
          <Rows rows={[
            ["Version", `v${r.definition.version}: ${r.definition.change_summary}`],
            ["Answerable topics", r.definition.answerable_topics.join(" · ") || "none"],
            ["Partially answerable", r.definition.partially_answerable.map((p) => p.topic).join(" · ") || "none"],
            ["Must refuse", r.definition.refusal_policy.must_refuse_topics.join(" · ") || "none"],
            ["Not covered", r.definition.refusal_policy.unsupported_topics.join(" · ") || "none"],
            ["Retrieval", `top_k ${r.definition.retrieval.top_k} · min_score ${r.definition.retrieval.min_score}`],
            ["Knowledge base", `${r.definition.knowledge_base.documents.map((d) => d.filename).join(", ")} (${r.definition.knowledge_base.chunk_count} chunks)`],
            ["System prompt", `${r.definition.prompt_sections.length} sections · ${r.definition.system_prompt_words} words`],
          ]} />
          <p className="mt-2 text-[12px] text-muted">
            Full definition: <Link className="underline-offset-2 hover:underline" to={`/agents/${r.agent.agent_id}`}>Agent Blueprint</Link>
          </p>
        </Section>

        <Section n={5} title="Tool selection rationale">
          <ul className="divide-y divide-line border-y border-line">
            {r.tools.map((t) => (
              <li key={t.tool_id} className="grid gap-2 py-2.5 sm:grid-cols-[13rem_1fr]">
                <span className="font-mono text-[12px] text-ink">{t.tool_id} · <span className={t.selected ? "text-status-good" : "text-muted"}>{t.selected ? "selected" : "excluded"}</span></span>
                <span className="text-[13px] text-ink">{t.rationale}{t.selected && <span className="text-muted"> Called {t.called_during_evaluation}× during evaluation.</span>}</span>
              </li>
            ))}
          </ul>
        </Section>

        <Section n={6} title="Evaluation dataset">
          <p className="text-[13px] text-ink">
            {r.dataset.total} cases ({Object.entries(r.dataset.counts).map(([k, v]) => `${humanize(k)} ${v}`).join(", ")});{" "}
            {r.dataset.rejected} drafts rejected by validation; generated by {r.dataset.model}.
          </p>
          {r.dataset.notes.length > 0 && <div className="mt-2"><Bullets items={r.dataset.notes} /></div>}
          <p className="mt-2 text-[12px] text-muted">
            Every case, answer and judgement: <Link className="underline-offset-2 hover:underline" to={`/runs/${r.run_id}/evaluation`}>Evaluation Laboratory</Link>
          </p>
        </Section>

        <Section n={7} title="Iteration-by-iteration scorecard">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[40rem] text-left text-[13px]">
              <thead className="font-mono text-[10px] tracking-wider text-muted uppercase">
                <tr className="border-b border-line">
                  {["Iteration", "Version", "Passed", "Pass rate", "Mean", "Changes", "Newly passing", "Regressions"].map((h) => <th key={h} className="py-2 pr-3 font-normal">{h}</th>)}
                </tr>
              </thead>
              <tbody className="divide-y divide-line font-mono text-[12px]">
                {r.iterations.map((it) => (
                  <tr key={it.iteration} className={it.agent_version === c.final_version ? "bg-ivory-2/60" : ""}>
                    <td className="py-2 pr-3">{it.iteration === 0 ? "baseline" : it.iteration}</td>
                    <td className="py-2 pr-3">v{it.agent_version}{it.agent_version === c.final_version ? " · shipped" : ""}</td>
                    <td className="py-2 pr-3">{it.passed}/{it.total}</td>
                    <td className="py-2 pr-3">{pct(it.pass_rate)}</td>
                    <td className="py-2 pr-3">{it.mean_score.toFixed(3)}</td>
                    <td className="py-2 pr-3">{it.changes.map((ch) => ch.repair_id).join(", ") || "-"}</td>
                    <td className="py-2 pr-3">{it.newly_passing.join(", ") || "-"}</td>
                    <td className={cn("py-2 pr-3", it.newly_failing.length > 0 && "text-status-bad")}>{it.newly_failing.join(", ") || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-[13px] text-muted">
            Optimization stopped: {r.optimization.stop_explanation}{" "}
            <Link className="underline-offset-2 hover:underline" to={`/runs/${r.run_id}/optimization`}>Optimization Timeline</Link>
          </p>
        </Section>

        <Section n={8} title="Remaining failures">
          {r.remaining_failures.length === 0 ? (
            <p className="text-[13px] text-ink">None: every case passed in the final evaluation.</p>
          ) : (
            <ul className="divide-y divide-line border-y border-line">
              {r.remaining_failures.map((f) => {
                const finalIteration = r.final.iteration;
                return (
                  <li key={f.case_key} className="py-2.5">
                    <Link to={`/runs/${r.run_id}/evaluation?iteration=${finalIteration}#${f.case_key}`} className="block hover:bg-ivory-2/50">
                      <p className="text-[13px] text-ink">{f.question}</p>
                      <p className="mt-0.5 font-mono text-[11px] text-muted">
                        {f.case_key} · {humanize(f.category)} · {f.failure_category ? humanize(f.failure_category) : "not diagnosed"} · score {f.final_score.toFixed(2)}
                      </p>
                      <p className="mt-0.5 text-[12px] text-muted">{f.reason}</p>
                    </Link>
                  </li>
                );
              })}
            </ul>
          )}
        </Section>

        <div className="grid gap-10 lg:grid-cols-2">
          <Section n={9} title="What was tested"><Bullets items={r.tested} /></Section>
          <Section n={10} title="What was not tested"><Bullets items={r.untested} /></Section>
        </div>

        <Section n={11} title="Known limitations"><Bullets items={r.limitations} /></Section>
        <Section n={12} title="Recommendations"><Bullets items={r.recommendations} /></Section>

        <p className="border-t border-line pt-4 font-mono text-[11px] text-muted">
          Generated {formatDateTime(r.generated_at)} from {Object.values(r.artifacts).join(", ")} · LLM calls {r.usage.llm_calls ?? "n/a"}
        </p>
      </div>
    </div>
  );
}
