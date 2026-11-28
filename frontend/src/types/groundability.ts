// Mirrors backend/app/schemas/groundability.py.

export type CoverageStatus = "supported" | "partially_supported" | "unsupported";

export interface EvidenceItem {
  label: string;
  chunk_id: string;
  document_id: string;
  filename: string;
  location: string;
  score: number;
  snippet: string;
  cited_by_verifier: boolean;
}

export interface TopicCoverage {
  topic: string;
  status: CoverageStatus;
  best_score: number;
  documents: string[];
  evidence: EvidenceItem[];
  verifier_verdict: "covered" | "partial" | "not_covered" | null;
  missing_aspects: string[];
  rationale: string;
  decided_by: string;
  recommendation: string;
}

export interface CoverageReport {
  knowledge_base_id: string;
  embedding_model: string;
  thresholds: { strong_score: number; weak_score: number; top_k: number; evidence_for_verifier: number };
  topics: TopicCoverage[];
  summary: { supported: number; partially_supported: number; unsupported: number; coverage_ratio: number };
  prompt_version: string;
  generated_at: string;
}

export interface GroundedScope {
  answerable_topics: string[];
  partially_answerable: { topic: string; caveat: string }[];
  unsupported_topics: string[];
  restrictions: string[];
}

export interface GroundabilityState {
  status: "not_started" | "running" | "ready";
  report: CoverageReport | null;
  scope: GroundedScope | null;
}
