// Mirrors backend/app/schemas/retrieval.py.
import type { SegmentKind } from "@/types/documents";

export interface RetrievalConfig {
  top_k: number;
  min_score: number;
  max_per_document: number | null;
}

export interface RetrievedChunk {
  rank: number;
  score: number;
  chunk_id: string;
  document_id: string;
  filename: string;
  location: string;
  kind: SegmentKind;
  page: number | null;
  section: string | null;
  row_start: number | null;
  row_end: number | null;
  text: string;
}

export interface SearchRequest {
  document_ids: string[];
  query: string;
  retrieval: RetrievalConfig;
}

export interface SearchResponse {
  kb_id: string;
  query: string;
  retrieval: RetrievalConfig;
  index_reused: boolean;
  elapsed_ms: number;
  results: RetrievedChunk[];
}
