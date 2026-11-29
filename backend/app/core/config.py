"""Application configuration.

All runtime configuration is read from environment variables (prefixed with
``FORGE_``) or from ``backend/.env``. Nothing model- or provider-specific is
hardcoded anywhere else in the codebase: services receive a ``Settings``
instance through dependency injection.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/ directory (this file lives in backend/app/core/config.py)
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        env_prefix="FORGE_",
        extra="ignore",
    )

    # --- Application -------------------------------------------------------
    app_name: str = "ForgeAI"
    app_version: str = "0.1.0"
    environment: str = "development"
    log_level: str = "INFO"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    # --- Persistence -------------------------------------------------------
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'forgeai.db').as_posix()}"
    artifacts_dir: Path = BACKEND_DIR / "app" / "artifacts"

    # --- LLM runtime -------------------------------------------------------
    llm_provider: str = "ollama"
    # 127.0.0.1, not localhost: on Windows "localhost" tries IPv6 ::1 first and
    # Ollama listens on IPv4 only, adding ~2 s to every request.
    ollama_base_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen2.5:3b"
    # A separate judge model reduces self-preference bias. It defaults to the
    # same model; the judge compensates by hiding agent identity and
    # randomising comparison order (see services/evaluation/judge.py).
    judge_model: str = "qwen2.5:3b"
    llm_timeout_seconds: float = 300.0
    llm_health_timeout_seconds: float = 3.0
    # Low temperature + fixed seed make factory runs reproducible.
    llm_temperature: float = 0.2
    llm_seed: int = 42
    llm_num_ctx: int = 8192  # Ollama defaults to a small context; prompts include document digests
    llm_max_retries: int = 2  # extra attempts after an invalid structured output

    # --- Execution budget ----------------------------------------------------
    max_llm_calls_per_run: int = 400
    max_interview_questions: int = 5
    digest_chars_per_document: int = 700
    digest_max_chars: int = 6000

    # --- Groundability guard -----------------------------------------------
    # Calibrated on all-MiniLM-L6-v2 (Milestone 04): relevant passages score
    # ~0.45-0.60, unrelated text < 0.25.
    groundability_strong_score: float = 0.45
    groundability_weak_score: float = 0.30
    groundability_top_k: int = 5
    groundability_evidence_for_verifier: int = 3

    # --- Evaluation (stages 05-06) -------------------------------------------
    # Cases per category. The defaults sum to 20, the minimum the factory
    # requires (``eval_min_cases``); generation stops with an error below it.
    eval_answerable_cases: int = 6
    eval_edge_cases: int = 3
    eval_multi_document_cases: int = 3
    eval_ambiguous_cases: int = 3
    eval_out_of_scope_cases: int = 5
    eval_min_cases: int = 20
    eval_case_pass_threshold: float = 0.7  # final score a case needs to pass
    eval_acceptance_pass_rate: float = 0.8  # share of passing cases for certification (stage 09)
    agent_max_answer_tokens: int = 400  # hard cap on generated answer length
    judge_max_tokens: int = 300

    # --- Agent runtime (Milestone 10) ------------------------------------------
    # Topic guard: refuse deterministically when the question is this similar
    # (MiniLM cosine) to a must-refuse / not-covered topic AND closer to it
    # than to any answerable topic by the margin.
    runtime_refusal_similarity: float = 0.55
    runtime_refusal_margin: float = 0.05
    runtime_max_tool_calls: int = 3  # per chat turn
    runtime_contract_retries: int = 1  # regenerations when the output contract is violated
    runtime_max_llm_calls_per_turn: int = 8  # planner (with retries) + answer + repair

    # --- Tools (agent runtime) ----------------------------------------------
    tool_timezone: str = "UTC"  # IANA name used by the current_date tool
    tool_http_timeout_seconds: float = 10.0
    weather_geocoding_url: str = "https://geocoding-api.open-meteo.com/v1/search"
    weather_forecast_url: str = "https://api.open-meteo.com/v1/forecast"

    # --- Embeddings --------------------------------------------------------
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_device: str = "cpu"
    embedding_batch_size: int = 32

    # --- Default retrieval (agents may override; the optimizer may tune) ---
    default_top_k: int = 5
    default_min_score: float = 0.2

    # --- Uploads -----------------------------------------------------------
    max_upload_mb: int = 20

    # --- Default chunking (agents may override; the optimizer may tune) ----
    default_chunk_size: int = 800
    default_chunk_overlap: int = 120
    default_csv_rows_per_chunk: int = 1

    @property
    def runs_dir(self) -> Path:
        return self.artifacts_dir / "runs"

    @property
    def uploads_dir(self) -> Path:
        """Documents uploaded before a run exists; copied into the run on start."""
        return self.artifacts_dir / "uploads"

    @property
    def indexes_dir(self) -> Path:
        """Content-addressed FAISS knowledge bases (safe to delete; rebuilt on demand)."""
        return self.artifacts_dir / "indexes"

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings (cached; override in tests via DI)."""
    return Settings()
