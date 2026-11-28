from fastapi import APIRouter, Response, status

from app.api.dependencies import OllamaClientDep, SettingsDep
from app.schemas.health import HealthResponse
from app.services.system.health_service import build_health_report

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", response_model=HealthResponse)
def get_health(settings: SettingsDep, ollama: OllamaClientDep, response: Response) -> HealthResponse:
    report = build_health_report(settings, ollama)
    # "degraded" still returns 200: the API itself is serving. Only an
    # unusable database makes the service genuinely unavailable.
    if report.status == "down":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
