"""Domain exceptions and their HTTP translation.

Services raise ``ForgeError`` subclasses; they never import FastAPI. The
handlers registered here translate them into a consistent JSON error body:

    {"error": {"code": "...", "message": "...", "details": {...}}}

Unexpected exceptions are logged with their stack trace server-side, but the
client only ever receives a generic message (no internal traces leak).
"""

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.logging import get_logger

logger = get_logger(__name__)


class ForgeError(Exception):
    status_code: int = 500
    code: str = "internal_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFoundError(ForgeError):
    status_code = 404
    code = "not_found"


class ValidationFailedError(ForgeError):
    status_code = 422
    code = "validation_failed"


class ConflictError(ForgeError):
    """The request conflicts with the current state of a resource."""

    status_code = 409
    code = "conflict"


class UnsupportedFileTypeError(ForgeError):
    status_code = 415
    code = "unsupported_file_type"


class DocumentProcessingError(ForgeError):
    """A file passed validation but its content could not be extracted."""

    status_code = 422
    code = "document_processing_failed"


class InvalidStateTransitionError(ForgeError):
    """An operation is not legal in the run's/stage's current state."""

    status_code = 409
    code = "invalid_state_transition"


class PayloadTooLargeError(ForgeError):
    status_code = 413
    code = "payload_too_large"


class LLMUnavailableError(ForgeError):
    """The configured LLM runtime/model cannot be reached. Never mocked around."""

    status_code = 503
    code = "llm_unavailable"


class LLMOutputError(ForgeError):
    """The model kept returning output that fails schema validation."""

    status_code = 502
    code = "llm_invalid_output"


class BudgetExceededError(ForgeError):
    """The run's execution budget (e.g. LLM calls) is exhausted."""

    status_code = 409
    code = "budget_exhausted"


class ExecutionError(ForgeError):
    status_code = 500
    code = "execution_error"


def _error_body(code: str, message: str, details: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(ForgeError)
    async def handle_forge_error(_: Request, exc: ForgeError) -> JSONResponse:
        logger.warning(exc.message, extra={"context": {"code": exc.code, **exc.details}})
        return JSONResponse(
            status_code=exc.status_code, content=_error_body(exc.code, exc.message, exc.details)
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=_error_body(
                "invalid_request", "Request validation failed.", {"errors": exc.errors()}
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server error")
        return JSONResponse(
            status_code=500,
            content=_error_body("internal_error", "An unexpected server error occurred."),
        )
