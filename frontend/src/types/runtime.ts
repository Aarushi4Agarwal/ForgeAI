// Mirrors backend/app/schemas/runtime.py.

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface ChatRequest {
  message: string;
  history: ChatTurn[];
  version?: number;
}

export interface SourceRef {
  n: number;
  kind: "passage" | "tool";
  label: string;
  text: string;
  cited: boolean;
  chunk_id: string | null;
  document_id: string | null;
  filename: string | null;
  location: string | null;
  score: number | null;
  tool_id: string | null;
}

export interface ToolCallTrace {
  tool_id: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  output: Record<string, unknown> | null;
  error: string | null;
  duration_ms: number;
  source_n: number | null;
}

export interface GuardDecision {
  action: "none" | "refused" | "not_covered";
  rule: "none" | "topic_guard" | "no_evidence" | string;
  detail: string;
  topic: string | null;
  similarity: number | null;
}

export interface ContractCheck {
  name: string;
  passed: boolean;
  detail: string;
}

export interface ChatResponse {
  agent_id: string;
  agent_name: string;
  version: number;
  answer: string;
  body: string;
  sources: SourceRef[];
  tool_plan: { planned: boolean; reason: string; error: string | null };
  tool_calls: ToolCallTrace[];
  guard: GuardDecision;
  contract: ContractCheck[];
  contract_satisfied: boolean;
  retrieval_query: string;
  repaired: boolean;
  model: string | null;
  prompt_version: string | null;
  llm_calls: number;
  duration_ms: number;
}
