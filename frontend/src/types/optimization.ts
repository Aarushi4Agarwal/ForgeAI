// Mirrors backend/app/schemas/optimization.py
import type { EvaluationSummary } from "@/types/evaluation";

export type FailureCategory = "retrieval_miss" | "prompt_defect" | "hallucination" | "wrong_refusal";
export type StopReason =
  | "no_failures"
  | "acceptance_reached"
  | "max_iterations"
  | "budget_exhausted"
  | "no_improvement"
  | "no_applicable_repair";

export interface Diagnosis {
  case_key: string;
  iteration: number;
  question: string;
  category: FailureCategory;
  secondary: FailureCategory[];
  decided_by: string;
  evidence: string[];
  missing_evidence: string[];
  repairs: string[];
  root_cause: string | null;
  recommended_repair: string | null;
  explained_by: "critic_llm" | "unavailable";
  critic_error: string | null;
}

export interface Change {
  repair_id: string;
  category: FailureCategory;
  component: string;
  description: string;
  reason: string;
  before: unknown;
  after: unknown;
  addresses: string[];
}

export interface IterationRecord {
  number: number;
  agent_version_before: number;
  agent_version_after: number;
  failures_analyzed: string[];
  classifications: Record<string, FailureCategory>;
  changes: Change[];
  score_before: number;
  score_after: number;
  pass_rate_before: number;
  pass_rate_after: number;
  newly_passing: string[];
  newly_failing: string[];
  remaining_failures: string[];
  improved: boolean;
  case_scores: Record<string, [number, number]>;
  started_at: string;
  completed_at: string;
}

export interface OptimizationOutcome {
  run_id: string;
  agent_id: string;
  stop_reason: StopReason;
  stop_explanation: string;
  iterations_run: number;
  baseline_version: number;
  final_version: number;
  baseline: EvaluationSummary;
  final: EvaluationSummary;
  accepted: boolean;
  acceptance_rule: string;
  change_log: (Change & { iteration: number; agent_version: number; score_before: number; score_after: number;
    pass_rate_before: number; pass_rate_after: number })[];
}

export interface OptimizationOverview {
  run_id: string;
  status: "not_started" | "diagnosing" | "diagnosed" | "optimizing" | "completed" | "failed";
  diagnoses: Record<string, Diagnosis[]>;
  iterations: IterationRecord[];
  outcome: OptimizationOutcome | null;
  summaries: EvaluationSummary[];
}

export const CATEGORY_LABEL: Record<FailureCategory, string> = {
  retrieval_miss: "Retrieval miss",
  prompt_defect: "Prompt defect",
  hallucination: "Hallucination",
  wrong_refusal: "Wrong refusal",
};
