// Mirrors backend/app/schemas/report.py and services/reporting/dashboard.py.
import type { AgentSummary } from "@/types/agent";
import type { EvaluationSummary } from "@/types/evaluation";
import type { RunSummary } from "@/types/factory";
import type { Change } from "@/types/optimization";

export interface CertificationCheck {
  name: string;
  passed: boolean;
  detail: string;
}

export interface Certification {
  status: "certified" | "uncertified";
  decided_at: string;
  rule: string;
  checks: CertificationCheck[];
  final_version: number;
  final_score: number;
  final_pass_rate: number;
}

export interface IterationLine {
  iteration: number;
  agent_version: number;
  passed: number;
  total: number;
  pass_rate: number;
  mean_score: number;
  by_category: Record<string, { passed: number; total: number; mean_score: number }>;
  changes: Change[];
  newly_passing: string[];
  newly_failing: string[];
}

export interface FinalReport {
  schema_version: string;
  run_id: string;
  generated_at: string;
  agent: {
    agent_id: string; name: string; purpose: string; audience: string[]; tone: string; version: number;
    status: string; agent_model: string; judge_model: string; title: string | null; brief: string | null;
  };
  certification: Certification;
  requirements: Record<string, string | string[]>;
  groundability: {
    summary: { supported: number; partially_supported: number; unsupported: number; coverage_ratio: number };
    topics: { topic: string; status: string; best_score: number; documents: string[]; recommendation: string }[];
  };
  definition: {
    version: number; change_summary: string; answerable_topics: string[];
    partially_answerable: { topic: string; caveat: string }[];
    refusal_policy: { must_refuse_topics: string[]; unsupported_topics: string[] };
    retrieval: { top_k: number; min_score: number; max_per_document: number | null };
    knowledge_base: { documents: { filename: string }[]; chunk_count: number };
    prompt_sections: string[]; system_prompt_words: number;
  };
  tools: { tool_id: string; selected: boolean; rationale: string; called_during_evaluation: number }[];
  dataset: { total: number; counts: Record<string, number>; rejected: number; notes: string[]; model: string };
  initial: EvaluationSummary;
  iterations: IterationLine[];
  final: EvaluationSummary;
  optimization: { stop_reason: string; stop_explanation: string; iterations_run: number; final_version: number; changes: number };
  remaining_failures: { case_key: string; category: string; question: string; final_score: number; failure_category: string | null; reason: string }[];
  tested: string[];
  untested: string[];
  limitations: string[];
  recommendations: string[];
  usage: { llm_calls?: number; prompt_tokens?: number; completion_tokens?: number };
  artifacts: Record<string, string>;
}

export interface DashboardOverview {
  total_runs: number;
  runs_by_status: Record<string, number>;
  total_agents: number;
  agents_by_status: Record<string, number>;
  evaluation_runs: number;
  evaluated_cases: number;
  average_score: number | null;
  successful_deployments: number;
  recent_runs: RunSummary[];
  recent_agents: AgentSummary[];
  latest_failures: {
    run_id: string; run_title: string; case_key: string; category: string; question: string; iteration: number;
    agent_version: number; final_score: number; failure_category: string | null; reason: string | null; fixed_in_version: number | null; created_at: string;
  }[];
  run_scores: { run_id: string; title: string; initial_score: number | null; latest_score: number | null; agent_status: string | null; created_at: string }[];
  activity: { id: number; run_id: string; run_title: string; event_type: string; level: string; stage: string | null; message: string; created_at: string }[];
}
