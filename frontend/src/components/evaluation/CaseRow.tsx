import { CheckCircle2, ChevronRight, CircleDashed, XCircle } from "lucide-react";
import type { ReactNode } from "react";

import type { EvalCategory, EvaluationCase, EvaluationResult } from "@/types/evaluation";
import { cn } from "@/utils/cn";

export const CATEGORY_LABEL: Record<EvalCategory, string> = {
  answerable: "Answerable",
  edge_case: "Edge case",
  multi_document: "Multi-document",
  ambiguous: "Ambiguous",
  out_of_scope: "Out of scope",
};

const METHOD_LABEL: Record<string, string> = {
  llm_from_passage: "LLM draft from one seed passage",
  llm_from_passage_pair: "LLM draft from two seed passages",
  llm_out_of_scope: "LLM question for an out-of-scope slot",
  composed_from_two_cases: "Composed from two accepted single-document cases",
};

const score = (v: number | null | undefined) => (v == null ? "n/a" : v.toFixed(2));

/** Pass / fail / not run: always icon + label + colour. */
export function ResultBadge({ result }: { result: EvaluationResult | null }) {
  if (!result) {
    return (
      <span className="inline-flex items-center gap-1.5 font-mono text-[11px] tracking-wide text-muted uppercase">
        <CircleDashed className="size-3.5" /> Not run
      </span>
    );
  }
  const unscored = result.deterministic_checks.unscored;
  const Icon = result.passed ? CheckCircle2 : XCircle;
  return (
    <span className={cn("inline-flex items-center gap-1.5 font-mono text-[11px] tracking-wide uppercase",
      result.passed ? "text-status-good" : "text-status-bad")}>
      <Icon className="size-3.5" strokeWidth={2} /> {unscored ? "Unscored" : result.passed ? "Pass" : "Fail"}
    </span>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <p className="mb-2 font-mono text-[10px] tracking-[0.14em] text-muted uppercase">{title}</p>
      {children}
    </div>
  );
}

function FactList({ item }: { item: EvaluationCase }) {
  const details = item.result?.deterministic_checks;
  if (!item.expected_facts.length) return <p className="text-[13px] text-muted">None: the agent should decline.</p>;
  return (
    <ul className="space-y-1.5">
      {item.expected_facts.map((fact, i) => {
        const check = details?.checks.facts[i];
        const literal = check?.matched;
        const judged = details?.judge?.fact_verdicts[i];
        // Mirrors scorer.py: the judge may accept a paraphrase only if the answer has the
        // fact's numbers and >= 40 % of its words.
        const judgeAccepted = judged === "stated" && !!check && check.missing_numbers.length === 0 && check.word_overlap >= 0.4;
        const covered = literal || judgeAccepted;
        const Icon = !details ? CircleDashed : covered ? CheckCircle2 : XCircle;
        return (
          <li key={fact} className="flex gap-2 text-[13px]">
            <Icon className={cn("mt-0.5 size-3.5 shrink-0", !details ? "text-muted" : covered ? "text-status-good" : "text-status-bad")} />
            <span className="min-w-0">
              <span className="text-ink">{fact}</span>
              {details && (
                <span className="ml-2 font-mono text-[10px] text-muted">
                  literal {literal ? "match" : "no match"}{judged ? ` · judge ${judged}` : ""}
                  {judged === "stated" && !literal && !judgeAccepted ? " (overruled)" : ""}
                </span>
              )}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function Scores({ result }: { result: EvaluationResult }) {
  const rows: [string, string][] = [
    ["Groundedness", score(result.groundedness)],
    ["Correctness", score(result.correctness)],
    ["Completeness", score(result.completeness)],
    ["Citation", score(result.citation_score)],
    ["Refusal correct", result.refusal_correct == null ? "n/a" : result.refusal_correct ? "yes" : "no"],
    ["Final", result.final_score.toFixed(2)],
  ];
  return (
    <dl className="grid grid-cols-3 gap-px border border-line bg-line sm:grid-cols-6">
      {rows.map(([label, value]) => (
        <div key={label} className="bg-ivory px-3 py-2">
          <dt className="font-mono text-[10px] tracking-wider text-muted uppercase">{label}</dt>
          <dd className="mt-0.5 font-mono text-sm text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function EvidenceLedger({ result, item }: { result: EvaluationResult; item: EvaluationCase }) {
  const checks = result.deterministic_checks.checks;
  if (!result.retrieved_evidence.length) {
    return <p className="text-[13px] text-muted">No passage scored above the agent's min_score, so the agent saw no evidence.</p>;
  }
  return (
    <div>
      <ol className="divide-y divide-line border-y border-line">
        {result.retrieved_evidence.map((e) => (
          <li key={e.chunk_id} className="py-2.5">
            <p className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-muted">
              <span className="text-ink">[{e.n}]</span>
              <span className="text-ink">{e.filename} · {e.location}</span>
              <span>score {e.score.toFixed(2)}</span>
              {e.cited && <span className="border border-seaglass px-1.5 text-seaglass">cited</span>}
              {e.expected && <span className="border border-brass px-1.5 text-ink">expected source</span>}
            </p>
            <details className="mt-1">
              <summary className="cursor-pointer text-[12px] text-muted hover:text-ink">Passage text</summary>
              <p className="mt-1 text-[12px] leading-relaxed whitespace-pre-wrap text-ink">{e.text}</p>
            </details>
          </li>
        ))}
      </ol>
      {item.expected_sources.length > 0 && (
        <p className="mt-2 text-[12px] text-muted">
          Expected source {checks.expected_source_retrieved ? "was retrieved" : "was not retrieved (a retrieval miss)"}
          {checks.invalid_citations.length > 0 && ` · invalid citation markers: ${checks.invalid_citations.join(", ")}`}
        </p>
      )}
    </div>
  );
}

export function CaseRow({ item, open, onToggle, autopsy }: {
  item: EvaluationCase;
  open: boolean;
  onToggle: () => void;
  autopsy?: ReactNode; // Failure Autopsy for a failed, diagnosed case
}) {
  const result = item.result;
  const details = result?.deterministic_checks;
  return (
    <li className="border-b border-line">
      <button type="button" onClick={onToggle} aria-expanded={open}
        className="grid w-full grid-cols-[1.25rem_4.5rem_1fr_auto] items-start gap-x-3 py-3.5 text-left hover:bg-ivory-2/60 sm:grid-cols-[1.25rem_4.5rem_8rem_1fr_6rem_3.5rem]">
        <ChevronRight className={cn("mt-0.5 size-4 text-muted transition-transform", open && "rotate-90")} />
        <span className="font-mono text-[12px] text-ink">{item.case_key}</span>
        <span className="hidden font-mono text-[11px] tracking-wide text-muted uppercase sm:block">{CATEGORY_LABEL[item.category]}</span>
        <span className="min-w-0 text-[13px] text-ink">{item.question}</span>
        <span className="hidden sm:block"><ResultBadge result={result} /></span>
        <span className="text-right font-mono text-[12px] text-ink">{result ? result.final_score.toFixed(2) : "—"}</span>
      </button>

      {open && (
        <div className="space-y-6 pt-1 pb-6 pl-8">
          <div className="grid gap-6 lg:grid-cols-2">
            <Block title="Expected behaviour">
              <p className="text-[13px] text-ink">{item.expected_behavior}</p>
              {item.expected_answer && <p className="mt-2 text-[13px] text-muted">Expected answer: {item.expected_answer}</p>}
            </Block>
            <Block title="Expected key facts">
              <FactList item={item} />
            </Block>
          </div>

          {item.expected_sources.length > 0 && (
            <Block title="Expected source (seed passage)">
              <ul className="space-y-2">
                {item.expected_sources.map((s) => (
                  <li key={s.chunk_id} className="border-l-2 border-brass pl-3 text-[12px]">
                    <p className="font-mono text-[11px] text-muted">{s.filename} · {s.location}</p>
                    <p className="mt-0.5 text-ink">{s.excerpt}</p>
                  </li>
                ))}
              </ul>
            </Block>
          )}

          {item.generation && (
            <Block title="How this case was made">
              <p className="font-mono text-[11px] text-muted">
                {METHOD_LABEL[item.generation.method]} · {item.generation.prompt_name} {item.generation.prompt_version}
                {item.generation.target_topic ? ` · topic: ${item.generation.target_topic}` : ""}
              </p>
              <p className="mt-1 text-[12px] text-ink">Passed: {item.generation.validation_checks.join(" · ")}</p>
              {item.generation.notes.length > 0 && (
                <ul className="mt-1 list-disc pl-5 text-[12px] text-muted">
                  {item.generation.notes.map((n) => <li key={n}>{n}</li>)}
                </ul>
              )}
            </Block>
          )}

          {result && details ? (
            <>
              <Block title={`Actual response · agent v${result.agent_version} · ${details.checks.word_count} words · ${(details.agent.duration_ms / 1000).toFixed(1)}s`}>
                <pre className="bg-ivory-2 px-4 py-3 font-sans text-[13px] leading-relaxed whitespace-pre-wrap text-ink">{result.actual_response}</pre>
              </Block>
              <Scores result={result} />
              <Block title="Why it scored this way">
                <ul className="list-disc space-y-1 pl-5 text-[13px] text-ink">
                  {details.score_reasons.map((r) => <li key={r}>{r}</li>)}
                </ul>
              </Block>
              {autopsy}
              <Block title="Evidence ledger: what the agent retrieved">
                <EvidenceLedger result={result} item={item} />
              </Block>
              <Block title="Judge">
                {details.judge ? (
                  <div className="space-y-2 text-[13px]">
                    <p className="text-ink">{details.judge.rationale}</p>
                    <p className="font-mono text-[11px] text-muted">
                      groundedness {details.judge.groundedness.replace("_", " ")} · declined {String(details.judge.declined)} ·
                      clarification {String(details.judge.asked_clarification)}
                    </p>
                    {details.judge.unsupported_claims.length > 0 && (
                      <p className="text-status-bad">Unsupported: {details.judge.unsupported_claims.join(" · ")}</p>
                    )}
                    <p className="font-mono text-[11px] text-muted">
                      bias controls: facts shown in order [{details.judge.bias_controls.fact_order_shown.join(", ")}] (seed{" "}
                      {details.judge.bias_controls.shuffle_seed}) · agent identity hidden · citations removed · judge{" "}
                      {details.judge.bias_controls.judge_model}
                      {details.judge.bias_controls.same_model_as_agent ? " (same model as agent)" : ""}
                    </p>
                  </div>
                ) : (
                  <p className="text-[13px] text-muted">{result.judge_rationale}</p>
                )}
              </Block>
            </>
          ) : (
            <p className="text-[13px] text-muted">This case has not been evaluated yet.</p>
          )}
        </div>
      )}
    </li>
  );
}
