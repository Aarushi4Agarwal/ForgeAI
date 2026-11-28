// Mirrors backend/app/schemas/document.py and schemas/ingestion.py.

export type DocumentType = "pdf" | "docx" | "txt" | "csv";
export type DocumentStatus = "uploaded" | "processing" | "processed" | "failed";
export type SegmentKind = "page" | "section" | "row" | "text";

export interface DocumentRead {
  id: string;
  run_ids: string[]; // factory runs that used this document
  filename: string;
  file_type: DocumentType;
  content_type: string | null;
  size_bytes: number;
  sha256: string;
  status: DocumentStatus;
  char_count: number | null;
  chunk_count: number | null;
  extraction_meta: Record<string, unknown>;
  error_message: string | null;
  created_at: string;
  processed_at: string | null;
}

export interface DocumentDetail extends DocumentRead {
  preview: string;
  preview_truncated: boolean;
}

export interface ChunkingConfig {
  chunk_size: number;
  chunk_overlap: number;
  csv_rows_per_chunk: number;
}

export interface ChunkRead {
  chunk_id: string;
  index: number;
  text: string;
  kind: SegmentKind;
  page: number | null;
  section: string | null;
  row_start: number | null;
  row_end: number | null;
  location: string;
  char_count: number;
}

export interface DocumentChunks {
  document_id: string;
  chunking: ChunkingConfig;
  items: ChunkRead[];
}

export const SUPPORTED_EXTENSIONS = [".pdf", ".docx", ".txt", ".csv"] as const;
