import { Loader2 } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/Button";
import type { RequirementsDocument } from "@/types/factory";

type ListField = "audience" | "scope" | "must_answer_topics" | "must_refuse_topics" | "groundability_constraints";
type TextField = "agent_name" | "purpose" | "tone" | "output_format";

const TEXT_FIELDS: { key: TextField; label: string; multiline?: boolean }[] = [
  { key: "agent_name", label: "Agent name" },
  { key: "purpose", label: "Purpose", multiline: true },
  { key: "tone", label: "Tone" },
  { key: "output_format", label: "Output format", multiline: true },
];

const LIST_FIELDS: { key: ListField; label: string; hint: string }[] = [
  { key: "audience", label: "Audience", hint: "One user group per line" },
  { key: "scope", label: "Scope", hint: "One area per line" },
  { key: "must_answer_topics", label: "Must answer", hint: "Topics the agent must handle. Each is checked against the documents in stage 03" },
  { key: "must_refuse_topics", label: "Must refuse", hint: "Topics the agent must decline" },
  { key: "groundability_constraints", label: "Grounding constraints", hint: "Rules that keep answers grounded" },
];

const toLines = (items: string[]) => items.join("\n");
const fromLines = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);

interface RequirementsEditorProps {
  initial: RequirementsDocument;
  notes: string[];
  submitting: boolean;
  onApprove: (requirements: RequirementsDocument) => void;
}

/** Human approval checkpoint: review, optionally edit, then approve. */
export function RequirementsEditor({ initial, notes, submitting, onApprove }: RequirementsEditorProps) {
  const [text, setText] = useState<Record<TextField, string>>({
    agent_name: initial.agent_name,
    purpose: initial.purpose,
    tone: initial.tone,
    output_format: initial.output_format,
  });
  const [lists, setLists] = useState<Record<ListField, string>>({
    audience: toLines(initial.audience),
    scope: toLines(initial.scope),
    must_answer_topics: toLines(initial.must_answer_topics),
    must_refuse_topics: toLines(initial.must_refuse_topics),
    groundability_constraints: toLines(initial.groundability_constraints),
  });

  const document: RequirementsDocument = {
    ...text,
    audience: fromLines(lists.audience),
    scope: fromLines(lists.scope),
    must_answer_topics: fromLines(lists.must_answer_topics),
    must_refuse_topics: fromLines(lists.must_refuse_topics),
    groundability_constraints: fromLines(lists.groundability_constraints),
  };
  const valid =
    document.agent_name.trim().length >= 3 &&
    document.purpose.trim().length >= 10 &&
    document.audience.length > 0 &&
    document.scope.length > 0 &&
    document.must_answer_topics.length > 0;

  const inputClass = "w-full border border-line bg-ivory px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none";

  return (
    <div>
      {notes.length > 0 && (
        <div className="mb-6 border-l-2 border-brass bg-brass/10 px-4 py-3">
          <p className="font-mono text-[11px] tracking-wider text-muted uppercase">Automatic normalisation</p>
          <ul className="mt-1 list-disc pl-5 text-[13px] text-ink">
            {notes.map((n) => <li key={n}>{n}</li>)}
          </ul>
        </div>
      )}
      <div className="grid gap-5 md:grid-cols-2">
        {TEXT_FIELDS.map(({ key, label, multiline }) => (
          <label key={key} className={multiline ? "md:col-span-2" : ""}>
            <span className="font-mono text-[11px] tracking-wider text-muted uppercase">{label}</span>
            {multiline ? (
              <textarea rows={2} value={text[key]} onChange={(e) => setText((t) => ({ ...t, [key]: e.target.value }))} className={`mt-1.5 ${inputClass}`} />
            ) : (
              <input value={text[key]} onChange={(e) => setText((t) => ({ ...t, [key]: e.target.value }))} className={`mt-1.5 ${inputClass}`} />
            )}
          </label>
        ))}
        {LIST_FIELDS.map(({ key, label, hint }) => (
          <label key={key}>
            <span className="font-mono text-[11px] tracking-wider text-muted uppercase">{label}</span>
            <textarea
              rows={Math.max(3, lists[key].split("\n").length)}
              value={lists[key]}
              onChange={(e) => setLists((l) => ({ ...l, [key]: e.target.value }))}
              className={`mt-1.5 ${inputClass}`}
            />
            <span className="mt-1 block text-[11px] text-muted">{hint}</span>
          </label>
        ))}
      </div>
      <div className="mt-8 flex items-center gap-4 border-t border-line pt-6">
        <Button variant="primary" disabled={!valid || submitting} onClick={() => onApprove(document)}>
          {submitting && <Loader2 className="size-3.5 animate-spin" />}
          Approve requirements
        </Button>
        <p className="text-[12px] text-muted">Nothing is generated until you approve. Your edits are recorded in approval.json.</p>
      </div>
    </div>
  );
}
