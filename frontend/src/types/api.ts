// Mirrors backend/app/schemas/health.py — keep in sync.

export type HealthState = "ok" | "degraded" | "down";

export interface ComponentStatus {
  name: string;
  status: HealthState;
  detail: string;
  action: string | null;
}

export interface RuntimeConfiguration {
  llm_provider: string;
  ollama_base_url: string;
  llm_model: string;
  judge_model: string;
  embedding_model: string;
  max_upload_mb: number;
}

export interface HealthResponse {
  status: HealthState;
  app_name: string;
  version: string;
  environment: string;
  checked_at: string;
  components: ComponentStatus[];
  configuration: RuntimeConfiguration;
}

/** Shape of every error body returned by the backend (app/core/exceptions.py). */
export interface ApiErrorBody {
  error: { code: string; message: string; details: Record<string, unknown> };
}
