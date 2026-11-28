import { Factory } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { PageHeader } from "@/components/PageHeader";
import { api, ApiError } from "@/services/api";
import type { RunSummary } from "@/types/factory";
import { cn } from "@/utils/cn";

const STATUS_STYLE: Record<RunSummary["status"], string> = {
  created: "text-muted",
  interviewing: "text-brass",
  awaiting_approval: "text-brass",
  running: "text-seaglass",
  completed: "text-seaglass",
  failed: "text-coral",
  cancelled: "text-muted",
};

export function RunsPage() {
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.factory
      .runs()
      .then((r) => setRuns(r.items))
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, []);

  return (
    <div>
      <PageHeader eyebrow="FAC · Runs" title="Factory Runs" description="Every factory execution is persisted with its stages, events and artifacts." />
      {error && <p className="mt-8 border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm">{error}</p>}
      {runs && runs.length === 0 && (
        <div className="mt-10 flex flex-col items-center py-14 text-center">
          <Factory className="size-6 text-muted" strokeWidth={1.5} />
          <p className="mt-3 text-sm font-medium">No factory runs yet</p>
          <Link to="/new" className="mt-2 text-[13px] text-ink underline decoration-brass underline-offset-4">Start one from New Agent</Link>
        </div>
      )}
      {runs && runs.length > 0 && (
        <table className="mt-8 w-full border-collapse text-left">
          <thead>
            <tr className="border-b border-ink font-mono text-[10px] tracking-[0.14em] text-muted uppercase">
              <th className="py-2.5 pr-4 font-normal">Run</th>
              <th className="py-2.5 pr-4 font-normal">Status</th>
              <th className="py-2.5 pr-4 font-normal">Current stage</th>
              <th className="py-2.5 font-normal">Created</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr key={run.id} className="border-b border-line">
                <td className="py-3.5 pr-4">
                  <Link to={`/runs/${run.id}`} className="text-sm font-medium text-ink hover:underline hover:decoration-brass hover:underline-offset-4">{run.title}</Link>
                  <p className="font-mono text-[11px] text-muted">{run.id}</p>
                </td>
                <td className={cn("py-3.5 pr-4 font-mono text-[11px] tracking-wide uppercase", STATUS_STYLE[run.status])}>
                  {run.status.replace("_", " ")}{run.active_job ? " · working" : ""}
                </td>
                <td className="py-3.5 pr-4 font-mono text-[12px] text-ink">{run.current_stage?.replace(/_/g, " ") ?? "—"}</td>
                <td className="py-3.5 font-mono text-[12px] text-muted">{new Date(run.created_at).toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
