// Mirrors backend/app/schemas/agent_definition.py and schemas/agent.py.
import type { ChunkingConfig } from "@/types/documents";
import type { RetrievalConfig } from "@/types/retrieval";

export interface ToolDecision {
  tool_id: string;
  name: string;
  selected: boolean;
  rationale: string;
  evidence: string[];
}

export interface SelectedTool {
  tool_id: string;
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  output_schema: Record<string, unknown>;
  usage_restrictions: string[];
  requires_network: boolean;
}

export interface AgentDefinition {
  schema_version: string;
  agent_id: string;
  version: number;
  name: string;
  source_run_id: string;
  created_at: string;
  purpose: string;
  audience: string[];
  tone: string;
  scope: string[];
  answerable_topics: string[];
  partially_answerable: { topic: string; caveat: string }[];
  refusal_policy: { must_refuse_topics: string[]; unsupported_topics: string[]; refusal_message: string; not_covered_message: string };
  knowledge_base: {
    knowledge_base_id: string;
    embedding_model: string;
    documents: { document_id: string; filename: string; sha256: string; file_type: string }[];
    chunk_count: number;
  };
  chunking: ChunkingConfig;
  retrieval: RetrievalConfig;
  tools: SelectedTool[];
  tool_audit: ToolDecision[];
  output_contract: { format: string; structure: string[]; max_words: number; requester_format: string };
  citation_policy: { required: boolean; format: string; rule: string };
  groundability_restrictions: string[];
  prompt_sections: Record<string, string>;
  system_prompt: string;
  generation: { model: string; prompt_name: string; prompt_version: string; temperature: number; seed: number; generated_at: string };
  change_summary: string;
}

export interface AgentSummary {
  agent_id: string;
  name: string;
  run_id: string;
  status: "draft" | "certified" | "uncertified";
  current_version: number;
  final_score: number | null;
  tools: string[];
  answerable_topics: number;
  created_at: string;
  updated_at: string;
}

export interface AgentDetail extends AgentSummary {
  versions: { version: number; created_at: string; change_summary: string | null }[];
}
