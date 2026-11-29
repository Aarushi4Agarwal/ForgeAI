import { AlertTriangle, ArrowRight, Bot, CheckCircle2, FileText, FlaskConical, Loader2, MessageSquareText, PauseCircle, Radar, Wrench } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { PageHeader } from "@/components/PageHeader";
import { EventLog } from "@/components/run/EventLog";
import { InterviewForm } from "@/components/run/InterviewForm";
import { RequirementsEditor } from "@/components/run/RequirementsEditor";
import { StageRail } from "@/components/run/StageRail";
import { useToast } from "@/components/Toast";
import { useRun } from "@/hooks/useRun";
import { api, ApiError } from "@/services/api";
import type { InterviewAnswer, InterviewState, RequirementsDocument, RequirementsState, RunStatusResponse } from "@/types/factory";
import { cn } from "@/utils/cn";
import { formatCount } from "@/utils/format";

const STATUS_LABEL: Record<RunStatusResponse["status"], string> = {
  created: "Created",
  interviewing: "Interviewing",
  awaiting_approval: "Awaiting approval",
  running: "Running",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

function Panel({ eyebrow, title, children }: { eyebrow: string; title: string; children: ReactNode }) {
  return (
    <section>
      <p className="font-mono text-[11px] tracking-[0.16em] text-muted uppercase">{eyebrow}</p>
      <h2 className="mt-2 text-xl font-semibold tracking-tight">{title}</h2>
      <div className="mt-5">{children}</div>
    </section>
  );
}

function Working({ message }: { message: string }) {
  return (
    <div className="flex items-start gap-3 border border-line bg-ivory-2/50 px-5 py-4">
      <Loader2 className="mt-0.5 size-4 shrink-0 animate-spin text-brass" />
      <div>
        <p className="text-sm font-medium text-ink">{message}</p>
        <p className="mt-0.5 text-[12px] text-muted">The local model generates a few tokens per second on CPU. Live progress appears in the execution log below.</p>
      </div>
    </div>
  );
}

function RequirementsSummary({ state }: { state: RequirementsState }) {
  const doc = state.approved!;
  const rows: [string, string | string[]][] = [
    ["Purpose", doc.purpose],
    ["Audience", doc.audience],
    ["Must answer", doc.must_answer_topics],
    ["Must refuse", doc.must_refuse_topics],
    ["Tone", doc.tone],
    ["Output format", doc.output_format],
    ["Grounding", doc.groundability_constraints],
  ];
  return (
    <dl className="divide-y divide-line border-y border-line">
      {rows.map(([label, value]) => (
        <div key={label} className="grid gap-2 py-3 sm:grid-cols-[9rem_1fr]">
          <dt className="font-mono text-[11px] tracking-wider text-muted uppercase">{label}</dt>
          <dd className="text-[13px] text-ink">
            {Array.isArray(value) ? (value.length ? value.join(" · ") : <span className="text-muted">none</span>) : value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function RunPage() {
  const { runId = "" } = useParams();
  const { run, events, error, refresh } = useRun(runId);
  const { notify } = useToast();
  const [interview, setInterview] = useState<InterviewState | null>(null);
  const [requirements, setRequirements] = useState<RequirementsState | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Re-read the phase artifacts whenever the run's state changes.
  const phaseKey = run ? `${run.status}:${run.active_job}` : "";
  const loadPhase = useCallback(async () => {
    if (!runId) return;
    const [i, r] = await Promise.all([api.factory.interview(runId), api.factory.requirements(runId)]);
    setInterview(i);
    setRequirements(r);
  }, [runId]);
  useEffect(() => {
    if (phaseKey) void loadPhase();
  }, [phaseKey, loadPhase]);

  const act = async (action: () => Promise<unknown>, success: string) => {
    setSubmitting(true);
    try {
      await action();
      notify("success", success);
      await refresh();
    } catch (e) {
      notify("error", "Request failed", e instanceof ApiError ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  };

  if (error && !run) {
    return <p className="border-l-2 border-coral bg-coral/5 px-4 py-3 text-sm">{error.message}</p>;
  }
  if (!run) return <p className="font-mono text-[12px] text-muted">Loading run…</p>;

  const pausedAfterApproval = run.status === "running" && !run.active_job && requirements?.status === "approved";
  const nextStage = run.stages.find((s) => s.status === "pending");
  const groundabilityDone = run.stages.some((s) => s.key === "groundability_validation" && s.status === "completed");

  let phase: ReactNode = null;
  if (run.status === "failed") {
    phase = (
      <div className="flex gap-3 border-l-2 border-coral bg-coral/5 px-5 py-4">
        <AlertTriangle className="mt-0.5 size-4 shrink-0 text-coral" />
        <div>
          <p className="text-sm font-medium text-ink">The run failed</p>
          <p className="mt-1 text-[13px] text-ink/80">{run.error_message}</p>
          <p className="mt-2 text-[12px] text-muted">Its documents remain in the library. Fix the cause and start a new run from New Agent.</p>
        </div>
      </div>
    );
  } else if (run.active_job === "intake") {
    phase = <Working message={run.current_stage === "document_inspection" ? "Inspecting and indexing documents…" : "The interviewer is reading the brief and documents…"} />;
  } else if (run.active_job === "requirements") {
    phase = <Working message="Drafting the requirements document from your answers…" />;
  } else if (run.active_job === "pipeline") {
    const current = run.stages.find((s) => s.status === "running");
    phase = <Working message={current ? `${String(current.number).padStart(2, "0")} ${current.title}: ${current.description}` : "Running the pipeline…"} />;
  } else if (run.status === "interviewing" && interview?.status === "awaiting_answers" && interview.interview) {
    phase = (
      <Panel eyebrow="Stage 02 · Intake interview" title={`${interview.interview.questions.length} clarification question${interview.interview.questions.length === 1 ? "" : "s"}`}>
        <InterviewForm
          questions={interview.interview.questions}
          submitting={submitting}
          onSubmit={(answers: InterviewAnswer[]) => void act(() => api.factory.answer(runId, answers), "Answers submitted")}
        />
      </Panel>
    );
  } else if (run.status === "awaiting_approval" && requirements?.draft) {
    phase = (
      <Panel eyebrow="Human checkpoint" title="Review and approve the requirements">
        <RequirementsEditor
          key={requirements.draft.generated_at}
          initial={requirements.draft.requirements}
          notes={requirements.draft.normalization_notes}
          submitting={submitting}
          onApprove={(doc: RequirementsDocument) => void act(() => api.factory.approve(runId, doc), "Requirements approved")}
        />
      </Panel>
    );
  } else if (pausedAfterApproval && requirements) {
    phase = (
      <Panel eyebrow="Requirements approved" title={requirements.approved!.agent_name}>
        <div className="mb-6 flex gap-3 border-l-2 border-brass bg-brass/10 px-5 py-4">
          <PauseCircle className="mt-0.5 size-4 shrink-0 text-brass" />
          <p className="text-[13px] text-ink">
            The pipeline is paused before{" "}
            <strong>{nextStage ? `${String(nextStage.number).padStart(2, "0")} ${nextStage.title}` : "the next stage"}</strong>, which is not implemented in this
            build yet. Everything up to here is saved in the run's artifacts.
          </p>
        </div>
        <RequirementsSummary state={requirements} />
        {requirements.approval && (
          <p className="mt-3 flex items-center gap-1.5 font-mono text-[11px] text-muted">
            <CheckCircle2 className="size-3.5 text-seaglass" />
            approved {new Date(requirements.approval.approved_at).toLocaleString()} ·{" "}
            {requirements.approval.edited ? `edited: ${requirements.approval.changed_fields.join(", ")}` : "no edits"}
          </p>
        )}
      </Panel>
    );
  }

  const radarLink = groundabilityDone ? (
    <Link
      to={`/runs/${runId}/groundability`}
      className="group flex items-center gap-4 border border-line bg-ivory px-5 py-4 transition-colors hover:border-ink"
    >
      <Radar className="size-5 shrink-0 text-steel" strokeWidth={1.5} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-ink">Groundability Radar</p>
        <p className="text-[12px] text-muted">{run.stages.find((s) => s.key === "groundability_validation")?.summary}</p>
      </div>
      <ArrowRight className="size-4 text-muted transition-transform group-hover:translate-x-0.5" />
    </Link>
  ) : null;

  const blueprintLink = run.agent_id ? (
    <Link
      to={`/agents/${run.agent_id}`}
      className="group flex items-center gap-4 border border-line bg-ivory px-5 py-4 transition-colors hover:border-ink"
    >
      <Bot className="size-5 shrink-0 text-steel" strokeWidth={1.5} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-ink">Agent Blueprint</p>
        <p className="text-[12px] text-muted">{run.stages.find((s) => s.key === "agent_generation")?.summary}</p>
      </div>
      <ArrowRight className="size-4 text-muted transition-transform group-hover:translate-x-0.5" />
    </Link>
  ) : null;

  const playgroundLink = run.agent_id ? (
    <Link
      to={`/agents/${run.agent_id}/playground`}
      className="group flex items-center gap-4 border border-line bg-ivory px-5 py-4 transition-colors hover:border-ink"
    >
      <MessageSquareText className="size-5 shrink-0 text-steel" strokeWidth={1.5} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-ink">Agent Playground</p>
        <p className="text-[12px] text-muted">Chat with the generated agent and inspect the evidence behind each answer.</p>
      </div>
      <ArrowRight className="size-4 text-muted transition-transform group-hover:translate-x-0.5" />
    </Link>
  ) : null;

  const certification = run.stages.find((s) => s.key === "final_certification");
  const reportLink = certification?.status === "completed" ? (
    <Link
      to={`/runs/${runId}/report`}
      className="group flex items-center gap-4 border border-line bg-ivory px-5 py-4 transition-colors hover:border-ink"
    >
      <FileText className="size-5 shrink-0 text-steel" strokeWidth={1.5} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-ink">Final Quality Report</p>
        <p className="text-[12px] text-muted">{certification.summary}</p>
      </div>
      <ArrowRight className="size-4 text-muted transition-transform group-hover:translate-x-0.5" />
    </Link>
  ) : null;

  const evalStages = run.stages.filter((s) => s.key === "evaluation_generation" || s.key === "automated_evaluation");
  const evalStarted = evalStages.some((s) => s.status !== "pending");
  const evalSummary = evalStages.find((s) => s.key === "automated_evaluation" && s.summary)?.summary
    ?? evalStages.find((s) => s.summary)?.summary
    ?? "Generating and running the evaluation…";
  const evaluationLink = evalStarted ? (
    <Link
      to={`/runs/${runId}/evaluation`}
      className="group flex items-center gap-4 border border-line bg-ivory px-5 py-4 transition-colors hover:border-ink"
    >
      <FlaskConical className="size-5 shrink-0 text-steel" strokeWidth={1.5} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-ink">Evaluation Laboratory</p>
        <p className="text-[12px] text-muted">{evalSummary}</p>
      </div>
      <ArrowRight className="size-4 text-muted transition-transform group-hover:translate-x-0.5" />
    </Link>
  ) : null;

  const optStages = run.stages.filter((s) => s.key === "failure_diagnosis" || s.key === "targeted_optimization");
  const optimizationLink = optStages.some((s) => s.status !== "pending") ? (
    <Link
      to={`/runs/${runId}/optimization`}
      className="group flex items-center gap-4 border border-line bg-ivory px-5 py-4 transition-colors hover:border-ink"
    >
      <Wrench className="size-5 shrink-0 text-steel" strokeWidth={1.5} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-ink">Optimization timeline</p>
        <p className="text-[12px] text-muted">
          {optStages.find((s) => s.key === "targeted_optimization" && s.summary)?.summary
            ?? optStages.find((s) => s.summary)?.summary ?? "Diagnosing failures…"}
        </p>
      </div>
      <ArrowRight className="size-4 text-muted transition-transform group-hover:translate-x-0.5" />
    </Link>
  ) : null;

  return (
    <div>
      <PageHeader
        eyebrow={`RUN · ${run.id}`}
        title={run.title}
        description={run.brief}
        actions={
          <span
            className={cn(
              "border px-2.5 py-1 font-mono text-[11px] tracking-wider uppercase",
              run.status === "failed" ? "border-coral bg-coral text-ivory" : run.active_job ? "border-brass bg-brass/15" : "border-line",
            )}
          >
            {STATUS_LABEL[run.status]}
            {run.active_job ? " · working" : ""}
          </span>
        }
      />

      <div className="mt-10 grid gap-10 lg:grid-cols-[17rem_1fr]">
        <aside>
          <p className="mb-4 font-mono text-[11px] tracking-[0.16em] text-muted uppercase">Execution stages</p>
          <StageRail stages={run.stages} runId={run.id} />
          <dl className="mt-8 space-y-1 border-t border-line pt-4 font-mono text-[11px] text-muted">
            <div className="flex justify-between"><dt>documents</dt><dd className="text-ink">{run.document_count}</dd></div>
            <div className="flex justify-between"><dt>llm calls</dt><dd className="text-ink">{run.usage.llm_calls}</dd></div>
            <div className="flex justify-between"><dt>tokens in / out</dt><dd className="text-ink">{formatCount(run.usage.prompt_tokens)} / {formatCount(run.usage.completion_tokens)}</dd></div>
            {run.knowledge_base_id && <div className="flex justify-between"><dt>knowledge base</dt><dd className="text-ink">{run.knowledge_base_id}</dd></div>}
          </dl>
        </aside>

        <div className="min-w-0 space-y-10">
          {(radarLink || blueprintLink || evaluationLink || optimizationLink || reportLink || playgroundLink) && (
            <div className="grid gap-3 xl:grid-cols-2">
              {radarLink}
              {blueprintLink}
              {evaluationLink}
              {optimizationLink}
              {reportLink}
              {playgroundLink}
            </div>
          )}
          {phase}
          <section>
            <p className="mb-3 font-mono text-[11px] tracking-[0.16em] text-muted uppercase">Execution log · {events.length} events</p>
            <EventLog events={events} />
          </section>
        </div>
      </div>
    </div>
  );
}
