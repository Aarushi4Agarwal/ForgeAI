import { ArrowRight, Stethoscope } from "lucide-react";

import { CATEGORY_LABEL, type Change, type Diagnosis, type IterationRecord } from "@/types/optimization";

function Value({ value }: { value: unknown }) {
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 2);
  return <pre className="max-h-48 overflow-auto bg-ivory-2 px-3 py-2 font-mono text-[11px] leading-relaxed whitespace-pre-wrap text-ink">{text}</pre>;
}

/** Score of one case across iterations, from the iteration records. */
function scoreHistory(caseKey: string, iterations: IterationRecord[]) {
  const points: { label: string; score: number }[] = [];
  iterations.forEach((it, i) => {
    const pair = it.case_scores[caseKey];
    if (!pair) return;
    if (i === 0) points.push({ label: `v${it.agent_version_before}`, score: pair[0] });
    points.push({ label: `v${it.agent_version_after}`, score: pair[1] });
  });
  return points;
}

export function FailureAutopsy({ diagnosis, iterations }: { diagnosis: Diagnosis; iterations: IterationRecord[] }) {
  const applied: (Change & { iteration: number })[] = iterations.flatMap((it) =>
    it.changes.filter((c) => c.addresses.includes(diagnosis.case_key)).map((c) => ({ ...c, iteration: it.number })),
  );
  const history = scoreHistory(diagnosis.case_key, iterations);

  return (
    <div className="border-l-2 border-coral bg-coral/5 px-5 py-4">
      <p className="flex items-center gap-2 font-mono text-[11px] tracking-[0.14em] text-ink uppercase">
        <Stethoscope className="size-3.5 text-coral" /> Failure autopsy · iteration {diagnosis.iteration}
      </p>
      <p className="mt-2 text-sm font-semibold text-ink">
        {CATEGORY_LABEL[diagnosis.category]}
        {diagnosis.secondary.length > 0 && (
          <span className="ml-2 text-[12px] font-normal text-muted">also: {diagnosis.secondary.map((c) => CATEGORY_LABEL[c]).join(", ")}</span>
        )}
      </p>
      <p className="font-mono text-[11px] text-muted">rule: {diagnosis.decided_by}</p>

      <div className="mt-4 grid gap-5 lg:grid-cols-2">
        <div>
          <p className="mb-1 font-mono text-[10px] tracking-[0.14em] text-muted uppercase">Root cause</p>
          {diagnosis.root_cause ? (
            <p className="text-[13px] text-ink">{diagnosis.root_cause}</p>
          ) : (
            <p className="text-[13px] text-muted">The critic's explanation is unavailable ({diagnosis.critic_error ?? "not run"}); the evidence below is deterministic.</p>
          )}
          {diagnosis.recommended_repair && <p className="mt-2 text-[13px] text-muted">Critic recommends: {diagnosis.recommended_repair}</p>}
        </div>
        <div>
          <p className="mb-1 font-mono text-[10px] tracking-[0.14em] text-muted uppercase">Evidence</p>
          <ul className="list-disc space-y-0.5 pl-5 text-[12px] text-ink">{diagnosis.evidence.map((e) => <li key={e}>{e}</li>)}</ul>
          {diagnosis.missing_evidence.length > 0 && (
            <>
              <p className="mt-3 mb-1 font-mono text-[10px] tracking-[0.14em] text-muted uppercase">Missing evidence</p>
              <ul className="list-disc space-y-0.5 pl-5 text-[12px] text-ink">{diagnosis.missing_evidence.map((m) => <li key={m}>{m}</li>)}</ul>
            </>
          )}
        </div>
      </div>

      <div className="mt-5">
        <p className="mb-1 font-mono text-[10px] tracking-[0.14em] text-muted uppercase">
          Targeted repairs {applied.length ? "applied" : "recommended"}
        </p>
        {applied.length === 0 ? (
          <p className="text-[12px] text-muted">
            {diagnosis.repairs.length ? diagnosis.repairs.join(" · ") : "None available"}
            {diagnosis.repairs.length > 0 && " (not applied: see the optimization timeline for why the loop stopped)"}
          </p>
        ) : (
          <ul className="space-y-3">
            {applied.map((c) => (
              <li key={`${c.iteration}-${c.repair_id}`} className="text-[12px]">
                <p className="text-ink">
                  <span className="font-mono">iteration {c.iteration} · {c.repair_id}</span> on <span className="font-mono">{c.component}</span>: {c.description}
                </p>
                <details className="mt-1">
                  <summary className="cursor-pointer text-muted hover:text-ink">Before and after</summary>
                  <div className="mt-2 grid gap-2 lg:grid-cols-2"><Value value={c.before} /><Value value={c.after} /></div>
                </details>
              </li>
            ))}
          </ul>
        )}
      </div>

      {history.length > 1 && (
        <p className="mt-4 flex flex-wrap items-center gap-2 font-mono text-[12px] text-ink">
          Score:
          {history.map((p, i) => (
            <span key={p.label} className="inline-flex items-center gap-2">
              {i > 0 && <ArrowRight className="size-3 text-muted" />}
              {p.label} {p.score.toFixed(2)}
            </span>
          ))}
        </p>
      )}
    </div>
  );
}
