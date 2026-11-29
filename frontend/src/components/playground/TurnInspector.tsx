import { CheckCircle2, ShieldAlert, Wrench, XCircle } from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";

import type { ChatResponse } from "@/types/runtime";
import { cn } from "@/utils/cn";

function Block({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-t border-line pt-4">
      <h3 className="mb-2.5 font-mono text-[10px] tracking-[0.14em] text-muted uppercase">{title}</h3>
      {children}
    </section>
  );
}

const GUARD_TEXT: Record<string, string> = {
  none: "No refusal rule applied: the model answered.",
  topic_guard: "Topic guard: refused before retrieval, model not called.",
  no_evidence: "No-evidence rule: nothing to ground an answer in, model not called.",
};

/** Everything the runtime did for one answer: sources, tools, guard, output contract. */
export function TurnInspector({ response, focus }: { response: ChatResponse; focus: number | null }) {
  const focused = useRef<HTMLLIElement | null>(null);
  useEffect(() => {
    focused.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [focus, response]);

  return (
    <div className="space-y-5 text-[13px]">
      <Block title={`Sources given to the model (${response.sources.length})`}>
        {response.sources.length === 0 ? (
          <p className="text-muted">None. {response.guard.action !== "none" ? "The turn was declined before any source was used." : ""}</p>
        ) : (
          <ol className="space-y-2">
            {response.sources.map((s) => (
              <li key={s.n} ref={s.n === focus ? focused : undefined}
                className={cn("border-l-2 pl-3 transition-colors", s.n === focus ? "border-brass bg-brass/10" : s.cited ? "border-seaglass" : "border-line")}>
                <p className="flex flex-wrap items-center gap-x-2 gap-y-1 font-mono text-[11px] text-muted">
                  <span className="text-ink">[{s.n}]</span>
                  <span className="text-ink">{s.label}</span>
                  {s.score != null && <span>score {s.score.toFixed(2)}</span>}
                  {s.kind === "tool" && <span className="border border-steel/40 px-1">tool result</span>}
                  {s.cited ? <span className="border border-seaglass px-1 text-seaglass">cited</span> : <span>not cited</span>}
                </p>
                <details open={s.n === focus} className="mt-1">
                  <summary className="cursor-pointer text-[12px] text-muted hover:text-ink">Text</summary>
                  <p className="mt-1 max-h-56 overflow-auto text-[12px] leading-relaxed whitespace-pre-wrap text-ink">{s.text}</p>
                </details>
              </li>
            ))}
          </ol>
        )}
        <p className="mt-2 font-mono text-[11px] text-muted">retrieval query: “{response.retrieval_query}”</p>
      </Block>

      <Block title="Tools">
        {!response.tool_plan.planned ? (
          <p className="text-muted">{response.tool_plan.reason}</p>
        ) : (
          <div className="space-y-2">
            <p className="text-ink"><span className="text-muted">Planner: </span>{response.tool_plan.reason}</p>
            {response.tool_plan.error && <p className="text-status-bad">{response.tool_plan.error} Answered without tools.</p>}
            {response.tool_calls.length === 0 && !response.tool_plan.error && <p className="text-muted">No tool was called.</p>}
            {response.tool_calls.map((c, i) => (
              <div key={i} className="border border-line bg-ivory-2/50 px-3 py-2">
                <p className="flex items-center gap-2 font-mono text-[11px]">
                  <Wrench className="size-3.5 text-steel" />
                  <span className="text-ink">{c.tool_id}</span>
                  <span className={c.ok ? "text-status-good" : "text-status-bad"}>{c.ok ? "ok" : "failed"}</span>
                  <span className="text-muted">{c.duration_ms} ms{c.source_n ? ` · source [${c.source_n}]` : ""}</span>
                </p>
                <pre className="mt-1 overflow-auto font-mono text-[11px] text-muted">{JSON.stringify(c.arguments)}</pre>
                {c.error && <p className="mt-1 text-[12px] text-status-bad">{c.error}</p>}
              </div>
            ))}
          </div>
        )}
      </Block>

      <Block title="Refusal guard">
        <p className="flex items-start gap-2">
          <ShieldAlert className={cn("mt-0.5 size-3.5 shrink-0", response.guard.action === "none" ? "text-muted" : "text-coral")} />
          <span className="text-ink">{GUARD_TEXT[response.guard.rule] ?? response.guard.rule}</span>
        </p>
        {response.guard.action !== "none" && <p className="mt-1 text-[12px] text-muted">{response.guard.detail}</p>}
      </Block>

      <Block title="Output contract">
        <ul className="space-y-1.5">
          {response.contract.map((c) => (
            <li key={c.name} className="flex gap-2">
              {c.passed ? <CheckCircle2 className="mt-0.5 size-3.5 shrink-0 text-status-good" /> : <XCircle className="mt-0.5 size-3.5 shrink-0 text-status-bad" />}
              <span>
                <span className="font-mono text-[11px] text-ink">{c.name.replaceAll("_", " ")}</span>
                <span className="ml-2 text-[12px] text-muted">{c.detail}</span>
              </span>
            </li>
          ))}
        </ul>
        {response.repaired && (
          <p className="mt-2 text-[12px] text-muted">
            The first answer broke the contract, so it was regenerated once with the violations as feedback.
          </p>
        )}
      </Block>

      <Block title="Execution">
        <p className="font-mono text-[11px] leading-relaxed text-muted">
          agent v{response.version} · {response.model ?? "model not called"}
          {response.prompt_version ? ` · prompt ${response.prompt_version}` : ""} · {response.llm_calls} LLM call
          {response.llm_calls === 1 ? "" : "s"} · {(response.duration_ms / 1000).toFixed(1)} s
        </p>
      </Block>
    </div>
  );
}
