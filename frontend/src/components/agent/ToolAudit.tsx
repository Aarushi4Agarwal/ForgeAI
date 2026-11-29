import { CheckCircle2, MinusCircle } from "lucide-react";

import type { AgentDefinition } from "@/types/agent";
import { cn } from "@/utils/cn";

/** Tool Fit Audit: every registry tool, selected or excluded, with the evidence. */
export function ToolAudit({ definition }: { definition: AgentDefinition }) {
  const selected = new Map(definition.tools.map((t) => [t.tool_id, t]));
  return (
    <ul className="divide-y divide-line border-y border-line">
      {definition.tool_audit.map((decision) => {
        const tool = selected.get(decision.tool_id);
        const Icon = decision.selected ? CheckCircle2 : MinusCircle;
        return (
          <li key={decision.tool_id} className="grid gap-x-6 gap-y-1 py-4 sm:grid-cols-[12rem_1fr]">
            <div>
              <p className={cn("flex items-center gap-1.5 text-sm font-medium", decision.selected ? "text-ink" : "text-muted")}>
                <Icon className={cn("size-4", decision.selected ? "text-status-good" : "text-muted")} strokeWidth={2} />
                {decision.name}
              </p>
              <p className="mt-0.5 font-mono text-[10px] tracking-wider text-muted uppercase">
                {decision.tool_id} · {decision.selected ? "selected" : "excluded"}
              </p>
            </div>
            <div className="min-w-0 text-[13px]">
              <p className="text-ink">{decision.rationale}</p>
              {decision.evidence.length > 0 && (
                <p className="mt-1 font-mono text-[11px] text-muted">evidence: {decision.evidence.join(" · ")}</p>
              )}
              {tool && (
                <details className="mt-2">
                  <summary className="cursor-pointer text-[12px] text-muted hover:text-ink">Restrictions and schemas</summary>
                  <ul className="mt-2 list-disc pl-5 text-[12px] text-ink">
                    {tool.usage_restrictions.map((r) => <li key={r}>{r}</li>)}
                  </ul>
                  <pre className="mt-2 max-h-48 overflow-auto bg-harbor px-3 py-2 font-mono text-[11px] text-ivory/85">
                    {JSON.stringify({ input: tool.input_schema, output: tool.output_schema }, null, 2)}
                  </pre>
                </details>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
