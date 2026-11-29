import type { AgentDefinition, AgentDetail, AgentSummary } from "@/types/agent";
import type { ApiErrorBody, HealthResponse } from "@/types/api";
import type { DocumentChunks, DocumentDetail, DocumentRead } from "@/types/documents";
import type {
  InterviewAnswer,
  InterviewState,
  RequirementsDocument,
  RequirementsState,
  RunEvent,
  RunStatusResponse,
  RunSummary,
} from "@/types/factory";
import type { EvalCategory, EvaluationCaseList, EvaluationOverview } from "@/types/evaluation";
import type { GroundabilityState } from "@/types/groundability";
import type { OptimizationOverview } from "@/types/optimization";
import type { SearchRequest, SearchResponse } from "@/types/retrieval";
import type { DashboardOverview, FinalReport } from "@/types/report";
import type { ChatRequest, ChatResponse } from "@/types/runtime";

/** Error raised for any failed API call, carrying the backend's error code. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

// Same-origin "/api" (Vite dev proxy) by default; set VITE_API_BASE to call a
// backend on another origin directly (it must allow that origin via FORGE_CORS_ORIGINS).
export const BASE: string = import.meta.env.VITE_API_BASE ?? "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, init);
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the ForgeAI backend. Is uvicorn running on port 8000?");
  }

  const body: unknown = await response.json().catch(() => null);
  if (!response.ok && !isHealthPayload(body)) {
    const err = (body as ApiErrorBody | null)?.error;
    // Vite's proxy answers 5xx with an empty body when the backend is down.
    if (!err && response.status >= 500) {
      throw new ApiError(response.status, "backend_unreachable", "The ForgeAI backend is not responding on port 8000.");
    }
    throw new ApiError(response.status, err?.code ?? "http_error", err?.message ?? `Request failed (${response.status}).`);
  }
  return body as T;
}

// /api/health returns a full report even with HTTP 503, so surface it.
function isHealthPayload(body: unknown): boolean {
  return typeof body === "object" && body !== null && "components" in body;
}

function post<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

export const api = {
  health: () => request<HealthResponse>("/health"),

  documents: {
    /** The document library (reusable across runs). */
    list: () => request<{ items: DocumentRead[] }>("/documents").then((r) => r.items),
    get: (id: string) => request<DocumentDetail>(`/documents/${encodeURIComponent(id)}`),
    chunks: (id: string) => request<DocumentChunks>(`/documents/${encodeURIComponent(id)}/chunks`),
    upload: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return request<DocumentRead>("/documents/upload", { method: "POST", body: form });
    },
    remove: (id: string) => request<null>(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" }),
  },

  factory: {
    start: (body: { brief: string; document_ids: string[]; title?: string }) => post<RunStatusResponse>("/factory/start", body),
    runs: () => request<{ items: RunSummary[]; total: number }>("/factory/runs?limit=100"),
    status: (runId: string) => request<RunStatusResponse>(`/factory/${runId}/status`),
    events: (runId: string, afterId: number) =>
      request<{ items: RunEvent[]; next_after_id: number }>(`/factory/${runId}/events?after_id=${afterId}`),
    stageEvents: (runId: string, stage: string) =>
      request<{ items: RunEvent[]; next_after_id: number }>(`/factory/${runId}/events?stage=${stage}&limit=1000`),
    artifactUrl: (runId: string, path: string) => `${BASE}/factory/${runId}/artifact?path=${encodeURIComponent(path)}`,
    interview: (runId: string) => request<InterviewState>(`/factory/${runId}/interview`),
    answer: (runId: string, answers: InterviewAnswer[]) => post<RunStatusResponse>(`/factory/${runId}/answer`, { answers }),
    requirements: (runId: string) => request<RequirementsState>(`/factory/${runId}/requirements`),
    approve: (runId: string, requirements: RequirementsDocument) =>
      post<RunStatusResponse>(`/factory/${runId}/approve`, { requirements }),
    groundability: (runId: string) => request<GroundabilityState>(`/factory/${runId}/groundability`),
  },

  agents: {
    list: () => request<{ items: AgentSummary[] }>("/agents").then((r) => r.items),
    get: (agentId: string) => request<AgentDetail>(`/agents/${encodeURIComponent(agentId)}`),
    definition: (agentId: string, version?: number) =>
      request<AgentDefinition>(`/agents/${encodeURIComponent(agentId)}/definition${version ? `?version=${version}` : ""}`),
    downloadUrl: (agentId: string, version: number) =>
      `${BASE}/agents/${encodeURIComponent(agentId)}/definition?version=${version}&download=true`,
    chat: (agentId: string, body: ChatRequest) => post<ChatResponse>(`/agents/${encodeURIComponent(agentId)}/chat`, body),
  },

  evaluations: {
    overview: (runId: string) => request<EvaluationOverview>(`/evaluations/${runId}`),
    cases: (runId: string, filters: { category?: EvalCategory; passed?: boolean; iteration?: number } = {}) => {
      const params = new URLSearchParams();
      if (filters.category) params.set("category", filters.category);
      if (filters.passed !== undefined) params.set("passed", String(filters.passed));
      if (filters.iteration !== undefined) params.set("iteration", String(filters.iteration));
      const query = params.toString();
      return request<EvaluationCaseList>(`/evaluations/${runId}/cases${query ? `?${query}` : ""}`);
    },
  },

  reports: {
    get: (runId: string) => request<FinalReport>(`/reports/${runId}`),
    downloadUrl: (runId: string, format: "json" | "markdown") => `${BASE}/reports/${runId}/download?format=${format}`,
  },

  dashboard: () => request<DashboardOverview>("/dashboard"),

  optimization: {
    overview: (runId: string) => request<OptimizationOverview>(`/optimization/${runId}`),
  },

  retrieval: {
    search: (body: SearchRequest) => post<SearchResponse>("/retrieval/search", body),
  },
};
