import { ArrowRight, CircleAlert, Plus, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";

import { Button } from "@/components/Button";
import { RunScoresChart } from "@/components/charts/Charts";
import { PageHeader } from "@/components/PageHeader";
import { api, ApiError } from "@/services/api";
import type { DashboardOverview } from "@/types/report";
import { cn } from "@/utils/cn";
import { formatDateTime, humanize } from "@/utils/format";

const REFRESH_MS = 15_000;

function Stat({ label, value, note }: { label: string; value: ReactNode; note: string }) {
  return (
    <div className="bg-ivory px-5 py-4">
      <dt className="font-mono text-[10px] tracking-[0.14em] text-muted uppercase">{label}</dt>
      <dd className="mt-2 text-3xl font-semibold tracking-tight text-ink tabular-nums">{value}</dd>
      <p className="mt-1 text-[12px] leading-snug text-muted">{note}</p>
    </div>
  );
}

function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="min-w-0">
      <div className="mb-3 flex items-baseline justify-between gap-3 border-b border-line pb-2">
        <h2 className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

const STATUS_TONE: Record<string, string> = {
  completed: "text-status-good",
  certified: "text-status-good",
  failed: "text-status-bad",
  uncertified: "text-coral",
  running: "text-ink",
};

export function DashboardPage() {
  const [data, setData] = useState<DashboardOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await api.dashboard());
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [load]);

  const header = (
    <PageHeader
      eyebrow="Dashboard"
      title="Agent factory overview"
      description="Every figure on this page is computed from persisted runs, evaluations and events, and refreshes every 15 seconds."
      actions={
        <>
          <Button variant="ghost" onClick={() => void load()} disabled={loading}>
            <RefreshCw className={cn("size-3.5", loading && "animate-spin")} /> Refresh
          </Button>
          <Link to="/new"><Button variant="primary"><Plus className="size-3.5" /> New agent</Button></Link>
        </>
      }
    />
  );

  if (error && !data) {
    return (
      <div>
        {header}
        <p className="mt-8 border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm">{error}</p>
      </div>
    );
  }
  if (!data) return <div>{header}<p className="mt-8 font-mono text-[12px] text-muted">Loading figures…</p></div>;

  if (data.total_runs === 0) {
    return (
      <div>
        {header}
        <div className="mt-10 border border-dashed border-line px-8 py-12 text-center">
          <p className="text-lg font-medium text-ink">No factory runs yet</p>
          <p className="mx-auto mt-2 max-w-md text-[13px] text-muted">
            Upload documents, describe the assistant you need, and the factory will interview you, generate the agent,
            evaluate it and report honestly on the result.
          </p>
          <Link to="/new" className="mt-6 inline-block"><Button variant="primary"><Plus className="size-3.5" /> Build the first agent</Button></Link>
        </div>
      </div>
    );
  }

  const running = (data.runs_by_status.running ?? 0) + (data.runs_by_status.interviewing ?? 0) + (data.runs_by_status.awaiting_approval ?? 0);
  return (
    <div>
      {header}
      {error && <p className="mt-4 border-l-2 border-coral bg-coral/5 px-4 py-2 text-[13px]">Refresh failed: {error}</p>}

      <dl className="mt-8 grid gap-px border border-line bg-line sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Agents generated" value={data.total_agents}
          note={`${data.total_runs} factory run${data.total_runs === 1 ? "" : "s"} · ${running} in progress`} />
        <Stat label="Evaluation runs" value={data.evaluation_runs}
          note={`${data.evaluated_cases} case evaluations (baseline + every optimization iteration)`} />
        <Stat label="Average evaluation score" value={data.average_score == null ? "—" : data.average_score.toFixed(3)}
          note="mean case score of each run's latest evaluated version, averaged over runs" />
        <Stat label="Successful deployments" value={data.successful_deployments}
          note={`certified by stage 09 · ${data.agents_by_status.uncertified ?? 0} uncertified · ${data.agents_by_status.draft ?? 0} draft`} />
      </dl>

      <div className="mt-10 grid gap-10 xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="min-w-0 space-y-10">
          {data.run_scores.length > 0 && <RunScoresChart runs={data.run_scores} />}

          <Section title="Recent factory executions" action={<Link to="/runs" className="text-[12px] text-muted hover:text-ink">All runs</Link>}>
            <ul className="divide-y divide-line">
              {data.recent_runs.map((r) => (
                <li key={r.id}>
                  <Link to={`/runs/${r.id}`} className="group grid grid-cols-[1fr_auto] items-baseline gap-3 py-3 hover:bg-ivory-2/50">
                    <span className="min-w-0">
                      <span className="block truncate text-[14px] text-ink">{r.title}</span>
                      <span className="font-mono text-[11px] text-muted">{r.id} · {formatDateTime(r.created_at)}</span>
                    </span>
                    <span className="text-right font-mono text-[11px]">
                      <span className={cn("uppercase", STATUS_TONE[r.status] ?? "text-muted")}>{humanize(r.status)}</span>
                      <span className="block text-muted">
                        {r.final_score != null ? `final ${r.final_score.toFixed(2)}` : r.initial_score != null ? `baseline ${r.initial_score.toFixed(2)}` : "not evaluated"}
                      </span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </Section>

          <Section title="Latest failed evaluations">
            {data.latest_failures.length === 0 ? (
              <p className="text-[13px] text-muted">No evaluated case has failed.</p>
            ) : (
              <ul className="divide-y divide-line">
                {data.latest_failures.map((f) => (
                  <li key={`${f.run_id}-${f.iteration}-${f.case_key}`}>
                    <Link to={`/runs/${f.run_id}/evaluation?iteration=${f.iteration}#${f.case_key}`} className="flex gap-3 py-3 hover:bg-ivory-2/50">
                      <CircleAlert className={cn("mt-0.5 size-4 shrink-0", f.fixed_in_version ? "text-muted" : "text-status-bad")} />
                      <span className="min-w-0 flex-1">
                        <span className="block text-[13px] text-ink">{f.question}</span>
                        <span className="font-mono text-[11px] text-muted">
                          {f.case_key} · {humanize(f.category)} · v{f.agent_version} · score {f.final_score.toFixed(2)}
                          {f.failure_category ? ` · ${humanize(f.failure_category)}` : ""}
                        </span>
                        {f.fixed_in_version && (
                          <span className="mt-0.5 block font-mono text-[11px] text-status-good">fixed in v{f.fixed_in_version} by optimization</span>
                        )}
                        {f.reason && <span className="mt-0.5 block text-[12px] text-muted">{f.reason}</span>}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Section>

          <Section title="Recent generated agents" action={<Link to="/agents" className="text-[12px] text-muted hover:text-ink">All agents</Link>}>
            {data.recent_agents.length === 0 ? (
              <p className="text-[13px] text-muted">No agent has been generated yet.</p>
            ) : (
              <ul className="grid gap-3 md:grid-cols-2">
                {data.recent_agents.map((a) => (
                  <li key={a.agent_id}>
                    <Link to={`/agents/${a.agent_id}`} className="group block border border-line bg-ivory px-4 py-3 hover:border-ink">
                      <span className="flex items-center justify-between gap-2">
                        <span className="truncate text-[14px] font-medium text-ink">{a.name}</span>
                        <ArrowRight className="size-3.5 text-muted transition-transform group-hover:translate-x-0.5" />
                      </span>
                      <span className="mt-1 block font-mono text-[11px] text-muted">
                        <span className={cn("uppercase", STATUS_TONE[a.status] ?? "")}>{a.status}</span> · v{a.current_version}
                        {a.final_score != null ? ` · score ${a.final_score.toFixed(2)}` : ""} · tools {a.tools.join(", ") || "none"}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </div>

        <Section title="Activity">
          <ol className="space-y-3">
            {data.activity.map((e) => (
              <li key={e.id} className="border-l-2 pl-3 text-[12px]"
                style={{ borderColor: e.level === "error" ? "#c2382e" : e.level === "warning" ? "#D9785D" : "#DDDCD3" }}>
                <p className="text-ink">{e.message}</p>
                <p className="mt-0.5 font-mono text-[10px] text-muted">
                  {formatDateTime(e.created_at)} · <Link to={`/runs/${e.run_id}`} className="hover:text-ink" title={e.run_title}>{e.run_id}</Link>
                </p>
              </li>
            ))}
          </ol>
        </Section>
      </div>
    </div>
  );
}
