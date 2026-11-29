// Mirrors backend/app/schemas/evaluation.py

export type EvalCategory = "answerable" | "out_of_scope" | "ambiguous" | "multi_document" | "edge_case";
export type EvaluationState = "not_started" | "generating" | "generated" | "evaluating" | "evaluated" | "failed";

export interface MetricMeans {
  groundedness: number | null;
  correctness: number | null;
  citation_score: number | null;
  completeness: number | null;
  refusal_accuracy: number | null;
}

export interface CategorySummary {
  total: number;
  passed: number;
  mean_score: number;
}

export interface EvaluationSummary {
  iteration: number;
  agent_version: number;
  total: number;
  passed: number;
  failed: number;
  unscored: number;
  pass_rate: number;
  mean_score: number;
  metrics: MetricMeans;
  by_category: Partial<Record<EvalCategory, CategorySummary>>;
  case_pass_threshold: number;
  acceptance_pass_rate: number;
  meets_acceptance: boolean;
  agent_model: string;
  judge_model: string;
  same_model_as_agent: boolean;
  started_at: string;
  finished_at: string;
  duration_seconds: number;
}

export interface EvaluationProgress {
  phase: "answering" | "judging" | "done";
  done: number;
  total: number;
  iteration: number;
}

export interface EvaluationOverview {
  run_id: string;
  status: EvaluationState;
  case_count: number;
  cases_by_category: Partial<Record<EvalCategory, number>>;
  rejected_count: number;
  dataset_notes: string[];
  progress: EvaluationProgress | null;
  latest: EvaluationSummary | null;
  iterations: EvaluationSummary[];
}

export interface ExpectedSource {
  document_id: string;
  filename: string;
  chunk_id: string;
  location: string;
  excerpt: string;
}

export interface EvidenceEntry {
  n: number;
  rank: number;
  score: number;
  chunk_id: string;
  document_id: string;
  filename: string;
  location: string;
  text: string;
  cited: boolean;
  expected: boolean;
}

export interface FactCheck {
  fact: string;
  matched: boolean;
  missing_numbers: string[];
  word_overlap: number;
  checkable: boolean;
}

export interface DeterministicChecks {
  word_count: number;
  max_words: number;
  over_length: boolean;
  citation_markers: number[];
  invalid_citations: number[];
  citation_present: boolean;
  cited_documents: string[];
  expected_documents: string[];
  expected_documents_cited: string[];
  expected_source_retrieved: boolean | null;
  expected_document_retrieved: boolean | null;
  retrieved_count: number;
  facts: FactCheck[];
  refusal_detected: boolean;
  refusal_signal: string | null;
  clarification_detected: boolean;
  numbers_in_answer: string[];
  unsupported_numbers: string[];
}

export interface JudgeRecord {
  facts: { id: string; verdict: "stated" | "contradicted" | "missing" }[];
  fact_verdicts: ("stated" | "contradicted" | "missing")[];
  unsupported_claims: string[];
  groundedness: "fully_supported" | "mostly_supported" | "unsupported";
  declined: boolean;
  asked_clarification: boolean;
  rationale: string;
  prompt_version: string;
  bias_controls: {
    fact_order_shown: number[];
    passage_order_shown: number[];
    shuffle_seed: string;
    agent_identity_hidden: boolean;
    citations_and_sources_removed: boolean;
    judge_model: string;
    agent_model: string;
    same_model_as_agent: boolean;
  };
}

export interface ResultDetails {
  checks: DeterministicChecks;
  judge: JudgeRecord | null;
  judge_error: string | null;
  unscored: boolean;
  score_reasons: string[];
  agent: { model: string; prompt_version: string; duration_ms: number; completion_tokens: number };
}

export interface EvaluationResult {
  iteration: number;
  agent_version: number;
  actual_response: string;
  retrieved_evidence: EvidenceEntry[];
  groundedness: number | null;
  correctness: number | null;
  citation_score: number | null;
  completeness: number | null;
  refusal_correct: boolean | null;
  final_score: number;
  passed: boolean;
  failure_category: string | null;
  judge_rationale: string | null;
  deterministic_checks: ResultDetails;
  created_at: string;
}

export interface CaseGeneration {
  method: "llm_from_passage" | "llm_from_passage_pair" | "llm_out_of_scope" | "composed_from_two_cases";
  seed_chunk_ids: string[];
  focus: string;
  target_topic: string | null;
  prompt_name: string;
  prompt_version: string;
  validation_checks: string[];
  notes: string[];
}

export interface EvaluationCase {
  case_key: string;
  category: EvalCategory;
  question: string;
  expected_behavior: string;
  expected_answer: string | null;
  expected_facts: string[];
  expected_sources: ExpectedSource[];
  should_refuse: boolean;
  generation: CaseGeneration | null;
  result: EvaluationResult | null;
}

export interface EvaluationCaseList {
  run_id: string;
  iteration: number | null;
  total: number;
  items: EvaluationCase[];
}
