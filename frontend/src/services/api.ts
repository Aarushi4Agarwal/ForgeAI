import type { ApiErrorBody, HealthResponse } from "@/types/api";
import type { DocumentChunks, DocumentDetail, DocumentRead } from "@/types/documents";
import type { SearchRequest, SearchResponse } from "@/types/retrieval";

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

const BASE = "/api";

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

export const api = {
  health: () => request<HealthResponse>("/health"),

  documents: {
    /** Uploads not yet attached to a factory run. */
    listUnattached: () => request<{ items: DocumentRead[] }>("/documents").then((r) => r.items),
    get: (id: string) => request<DocumentDetail>(`/documents/${encodeURIComponent(id)}`),
    chunks: (id: string) => request<DocumentChunks>(`/documents/${encodeURIComponent(id)}/chunks`),
    upload: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return request<DocumentRead>("/documents/upload", { method: "POST", body: form });
    },
    remove: (id: string) => request<null>(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" }),
  },

  retrieval: {
    search: (body: SearchRequest) =>
      request<SearchResponse>("/retrieval/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }),
  },
};
