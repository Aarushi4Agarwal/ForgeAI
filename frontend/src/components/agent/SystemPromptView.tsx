import { Check, Copy } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/Button";
import { cn } from "@/utils/cn";

// Mirrors SECTION_TITLES in backend/app/services/generation/prompt_generator.py.
const TITLES: Record<string, string> = {
  role: "Role",
  audience_tone: "Audience and tone",
  answerable_scope: "What you can answer",
  caveats: "Answer only partially",
  refusals: "You must refuse",
  not_covered: "Not covered by your documents",
  grounding_rules: "Grounding rules",
  citations: "Citations",
  tools: "Tools",
  output_format: "Output format",
  guidelines: "Answering guidelines",
};
const LLM_WRITTEN = new Set(["role", "guidelines"]);

/** The system prompt by named section, marking which parts the LLM wrote. */
export function SystemPromptView({ sections, assembled }: { sections: Record<string, string>; assembled: string }) {
  const [raw, setRaw] = useState(false);
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    await navigator.clipboard.writeText(assembled);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div>
      <div className="mb-3 flex items-center justify-between gap-3">
        <p className="text-[12px] text-muted">
          <span className="mr-1.5 inline-block size-2 rounded-full bg-brass align-middle" />
          written by the LLM. Every other section is assembled from approved requirements and the groundability guard.
        </p>
        <div className="flex shrink-0 gap-2">
          <Button variant="ghost" onClick={() => setRaw(!raw)}>{raw ? "By section" : "Raw text"}</Button>
          <Button onClick={() => void copy()}>
            {copied ? <Check className="size-3.5" /> : <Copy className="size-3.5" />}
            {copied ? "Copied" : "Copy"}
          </Button>
        </div>
      </div>
      {raw ? (
        <pre className="max-h-[32rem] overflow-auto bg-harbor px-4 py-3 font-mono text-[12px] leading-relaxed whitespace-pre-wrap text-ivory/85">{assembled}</pre>
      ) : (
        <ol className="divide-y divide-line border-y border-line">
          {Object.entries(sections).map(([key, body]) => (
            <li key={key} className="grid gap-x-6 gap-y-1 py-3 sm:grid-cols-[12rem_1fr]">
              <p className="flex items-start gap-1.5 font-mono text-[11px] tracking-wider text-muted uppercase">
                <span className={cn("mt-1 inline-block size-2 shrink-0 rounded-full", LLM_WRITTEN.has(key) ? "bg-brass" : "bg-line")} />
                {TITLES[key] ?? key}
              </p>
              <p className="text-[13px] leading-relaxed whitespace-pre-wrap text-ink">{body}</p>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
