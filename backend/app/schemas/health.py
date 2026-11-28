from datetime import datetime
from typing import Literal

from pydantic import BaseModel

HealthState = Literal["ok", "degraded", "down"]


class ComponentStatus(BaseModel):
    name: str
    status: HealthState
    detail: str
    action: str | None = None  # actionable fix shown to the user when not ok


class RuntimeConfiguration(BaseModel):
    llm_provider: str
    ollama_base_url: str
    llm_model: str
    judge_model: str
    embedding_model: str
    max_upload_mb: int


class HealthResponse(BaseModel):
    status: HealthState
    app_name: str
    version: str
    environment: str
    checked_at: datetime
    components: list[ComponentStatus]
    configuration: RuntimeConfiguration
