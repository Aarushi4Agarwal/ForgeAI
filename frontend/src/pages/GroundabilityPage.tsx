import { ArrowLeft, Loader2 } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { CoverageBars } from "@/components/groundability/CoverageBars";
import { COVERAGE } from "@/components/groundability/CoverageStatusBadge";
import { EvidenceMatrix } from "@/components/groundability/EvidenceMatrix";
import { TopicDetail } from "@/components/groundability/TopicDetail";
import { PageHeader } from "@/components/PageHeader";
import { api, ApiError } from "@/services/api";
import type { CoverageStatus, GroundabilityState } from "@/types/groundability";

function Section({ eyebrow, title, children }: { eyebrow: string; title: string; children: ReactNode }) {
  return (
    <section className="border-t border-line pt-8">
      <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">{eyebrow}</p>
      <h2 className="mt-2 mb-5 text-lg font-semibold tracking-tight">{title}</h2>
      {children}
    </section>
  );
}

function StatTile({ status, count, total }: { status: CoverageStatus; count: number; total: number }) {
  const { label, icon: Icon, text } = COVERAGE[status];
  return (
    <div className="border border-line bg-ivory px-5 py-4">
      <p className={`flex items-center gap-1.5 font-mono text-[11px] tracking-wider uppercase ${text}`}>
        <Icon className="size-3.5" /> {label}
      </p>
      <p className="mt-2 text-3xl font-semibold tracking-tight text-ink">
        {count}
        <span className="ml-1 text-base font-normal text-muted">/ {total}</span>
      </p>
    </div>
  );
}

export function GroundabilityPage() {
  const { runId = "" } = useParams();
  const [state, setState] = useState<GroundabilityState | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      api.factory
        .groundability(runId)
        .then((s) => {
          if (cancelled) return;
          setState(s);
          if (s.status === "running") window.setTimeout(load, 3000);
        })
        .catch((e) => !cancelled && setError(e instanceof ApiError ? e.message : String(e)));
    void load();
    return () => {
      cancelled = true;
    };
  }, [runId]);

  const back = (
    <Link to={`/runs/${runId}`} className="inline-flex items-center gap-1.5 text-[13px] text-muted hover:text-ink">
      <ArrowLeft className="size-3.5" /> Back to run
    </Link>
  );

  if (error) return <p className="border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm">{error}</p>;
  if (!state) return <p className="font-mono text-[12px] text-muted">Loading…</p>;
  if (state.status !== "ready" || !state.report || !state.scope) {
    return (
      <div>
        {back}
        <p className="mt-8 flex items-center gap-2 text-sm text-muted">
          {state.status === "running" && <Loader2 className="size-4 animate-spin text-brass" />}
          {state.status === "running" ? "Stage 03 is checking each topic against the documents…" : "Groundability validation has not run for this run yet."}
        </p>
      </div>
    );
  }

  const { report, scope } = state;
  const total = report.topics.length;

  return (
    <div className="space-y-10">
      <div>
        {back}
        <div className="mt-4">
          <PageHeader
            eyebrow={`Stage 03 · ${report.knowledge_base_id}`}
            title="Groundability Radar"
            description="Every required topic, checked against retrieved evidence and a strict verifier. Unsupported topics are removed from the agent's answerable scope and turned into explicit restrictions."
          />
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-4">
        <StatTile status="supported" count={report.summary.supported} total={total} />
        <StatTile status="partially_supported" count={report.summary.partially_supported} total={total} />
        <StatTile status="unsupported" count={report.summary.unsupported} total={total} />
        <div className="border border-line bg-harbor px-5 py-4 text-ivory">
          <p className="font-mono text-[11px] tracking-wider text-ivory/60 uppercase">Coverage</p>
          <p className="mt-2 text-3xl font-semibold tracking-tight">{Math.round(report.summary.coverage_ratio * 100)}%</p>
          <p className="mt-0.5 font-mono text-[10px] text-ivory/50">supported + ½ partial</p>
        </div>
      </div>

      <Section eyebrow="Retrieval vs thresholds" title="Coverage by topic">
        <CoverageBars report={report} />
      </Section>

      <Section eyebrow="Where the evidence lives" title="Evidence matrix">
        <EvidenceMatrix report={report} />
      </Section>

      <Section eyebrow="Evidence ledger" title="Topic details">
        <ul className="border-t border-ink">
          {report.topics.map((t) => <TopicDetail key={t.topic} topic={t} />)}
        </ul>
      </Section>

      <Section eyebrow="Contract for agent generation" title="Grounded scope">
        <div className="grid gap-6 lg:grid-cols-3">
          <div>
            <p className="font-mono text-[11px] tracking-wider text-status-good uppercase">May answer</p>
            <ul className="mt-2 space-y-1 text-[13px] text-ink">
              {scope.answerable_topics.map((t) => <li key={t}>{t}</li>)}
              {scope.answerable_topics.length === 0 && <li className="text-muted">none</li>}
            </ul>
          </div>
          <div>
            <p className="font-mono text-[11px] tracking-wider text-status-warn uppercase">With caveat</p>
            <ul className="mt-2 space-y-2 text-[13px] text-ink">
              {scope.partially_answerable.map((p) => (
                <li key={p.topic}>
                  {p.topic}
                  <span className="block text-[12px] text-muted">{p.caveat}</span>
                </li>
              ))}
              {scope.partially_answerable.length === 0 && <li className="text-muted">none</li>}
            </ul>
          </div>
          <div>
            <p className="font-mono text-[11px] tracking-wider text-status-bad uppercase">Must say "not covered"</p>
            <ul className="mt-2 space-y-1 text-[13px] text-ink">
              {scope.unsupported_topics.map((t) => <li key={t}>{t}</li>)}
              {scope.unsupported_topics.length === 0 && <li className="text-muted">none</li>}
            </ul>
          </div>
        </div>
        <div className="mt-6">
          <p className="font-mono text-[11px] tracking-wider text-muted uppercase">Restrictions injected into the system prompt</p>
          <ol className="mt-2 list-decimal space-y-1 pl-5 text-[13px] text-ink">
            {scope.restrictions.map((r) => <li key={r}>{r}</li>)}
          </ol>
        </div>
        <p className="mt-6 font-mono text-[11px] text-muted">
          {report.embedding_model} · verifier prompt {report.prompt_version} · {new Date(report.generated_at).toLocaleString()}
        </p>
      </Section>
    </div>
  );
}
