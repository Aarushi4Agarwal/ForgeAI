// Mirrors backend/app/schemas/factory.py and schemas/requirements.py.

export type RunStatus = "created" | "interviewing" | "awaiting_approval" | "running" | "completed" | "failed" | "cancelled";
export type StageStatus = "pending" | "running" | "completed" | "failed" | "skipped";
export type EventLevel = "debug" | "info" | "warning" | "error";

export interface Stage {
  key: string;
  number: number;
  title: string;
  description: string;
  status: StageStatus;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  output_artifact: string | null;
  summary: string | null;
  error_message: string | null;
}

export interface RunSummary {
  id: string;
  title: string;
  status: RunStatus;
  current_stage: string | null;
  active_job: string | null;
  knowledge_base_id: string | null;
  initial_score: number | null;
  final_score: number | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface RunStatusResponse extends RunSummary {
  brief: string;
  stages: Stage[];
  usage: { llm_calls: number; prompt_tokens: number; completion_tokens: number };
  document_count: number;
  agent_id: string | null;
}

export interface RunEvent {
  id: number;
  run_id: string;
  stage: string | null;
  level: EventLevel;
  event_type: string;
  message: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export type QuestionCategory = "audience" | "scope" | "tone" | "refusal" | "output_format" | "other";

export interface InterviewQuestion {
  id: string;
  question: string;
  category: QuestionCategory;
  why: string;
  essential: boolean;
}

export interface InterviewAnswer {
  question_id: string;
  answer: string | null;
  skipped: boolean;
}

export interface InterviewState {
  status: "not_started" | "generating" | "awaiting_answers" | "answered";
  interview: {
    questions: InterviewQuestion[];
    answers: InterviewAnswer[];
    prompt_version: string;
    generated_at: string;
    answered_at: string | null;
  } | null;
}

export interface RequirementsDocument {
  agent_name: string;
  purpose: string;
  audience: string[];
  scope: string[];
  must_answer_topics: string[];
  must_refuse_topics: string[];
  tone: string;
  output_format: string;
  groundability_constraints: string[];
}

export interface RequirementsState {
  status: "not_started" | "generating" | "draft" | "approved";
  draft: { requirements: RequirementsDocument; normalization_notes: string[]; prompt_version: string; generated_at: string } | null;
  approved: RequirementsDocument | null;
  approval: { approved_at: string; edited: boolean; changed_fields: string[] } | null;
}
