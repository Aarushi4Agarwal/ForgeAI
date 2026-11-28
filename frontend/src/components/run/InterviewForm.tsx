import { Loader2 } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/Button";
import type { InterviewAnswer, InterviewQuestion } from "@/types/factory";
import { cn } from "@/utils/cn";

interface InterviewFormProps {
  questions: InterviewQuestion[];
  submitting: boolean;
  onSubmit: (answers: InterviewAnswer[]) => void;
}

/** The intake interviewer's questions. Essential questions cannot be skipped (enforced server-side too). */
export function InterviewForm({ questions, submitting, onSubmit }: InterviewFormProps) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [skipped, setSkipped] = useState<Record<string, boolean>>({});

  const complete = questions.every((q) => skipped[q.id] || (answers[q.id] ?? "").trim().length > 0);

  const submit = () =>
    onSubmit(
      questions.map((q) =>
        skipped[q.id]
          ? { question_id: q.id, answer: null, skipped: true }
          : { question_id: q.id, answer: (answers[q.id] ?? "").trim(), skipped: false },
      ),
    );

  return (
    <div>
      <ol className="space-y-5">
        {questions.map((q) => (
          <li key={q.id} className={cn("border border-line bg-ivory px-5 py-4 transition-opacity", skipped[q.id] && "opacity-55")}>
            <div className="flex items-start justify-between gap-4">
              <label htmlFor={`answer-${q.id}`} className="text-[15px] font-medium text-ink">
                <span className="mr-2 font-mono text-[11px] text-muted">{q.id}</span>
                {q.question}
              </label>
              <span
                className={cn(
                  "shrink-0 border px-1.5 py-0.5 font-mono text-[10px] tracking-wider uppercase",
                  q.essential ? "border-brass bg-brass/15 text-ink" : "border-line text-muted",
                )}
              >
                {q.essential ? "Essential" : q.category.replace("_", " ")}
              </span>
            </div>
            <p className="mt-1 text-[12px] text-muted">Why: {q.why}</p>
            <textarea
              id={`answer-${q.id}`}
              rows={2}
              disabled={skipped[q.id] || submitting}
              value={answers[q.id] ?? ""}
              onChange={(e) => setAnswers((a) => ({ ...a, [q.id]: e.target.value }))}
              className="mt-3 w-full resize-y border border-line bg-ivory-2/40 px-3 py-2 text-sm text-ink focus:border-ink focus:outline-none disabled:cursor-not-allowed"
              placeholder={skipped[q.id] ? "Skipped: a conservative default will be used" : "Your answer"}
            />
            {!q.essential && (
              <label className="mt-2 inline-flex items-center gap-2 text-[12px] text-muted">
                <input
                  type="checkbox"
                  className="accent-harbor"
                  checked={!!skipped[q.id]}
                  disabled={submitting}
                  onChange={(e) => setSkipped((s) => ({ ...s, [q.id]: e.target.checked }))}
                />
                Skip this question
              </label>
            )}
          </li>
        ))}
      </ol>
      <div className="mt-6 flex items-center gap-4">
        <Button variant="primary" disabled={!complete || submitting} onClick={submit}>
          {submitting && <Loader2 className="size-3.5 animate-spin" />}
          Submit answers
        </Button>
        {!complete && <p className="text-[12px] text-muted">Answer or skip every question to continue.</p>}
      </div>
    </div>
  );
}
