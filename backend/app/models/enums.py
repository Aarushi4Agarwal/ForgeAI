"""Domain enumerations shared by ORM models, schemas and services.

``str`` mix-in makes members JSON-serialisable and comparable to plain strings
(Python 3.10 has no ``StrEnum``).
"""

from enum import Enum


class RunStatus(str, Enum):
    CREATED = "created"
    INTERVIEWING = "interviewing"
    AWAITING_APPROVAL = "awaiting_approval"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return self in {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.CANCELLED}


class StageKey(str, Enum):
    """The nine factory stages, in execution order."""

    DOCUMENT_INSPECTION = "document_inspection"
    REQUIREMENTS_ANALYSIS = "requirements_analysis"
    GROUNDABILITY_VALIDATION = "groundability_validation"
    AGENT_GENERATION = "agent_generation"
    EVALUATION_GENERATION = "evaluation_generation"
    AUTOMATED_EVALUATION = "automated_evaluation"
    FAILURE_DIAGNOSIS = "failure_diagnosis"
    TARGETED_OPTIMIZATION = "targeted_optimization"
    FINAL_CERTIFICATION = "final_certification"


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class EventLevel(str, Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class DocumentType(str, Enum):
    PDF = "pdf"
    DOCX = "docx"
    TXT = "txt"
    CSV = "csv"


class DocumentStatus(str, Enum):
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    PROCESSED = "processed"
    FAILED = "failed"


class AgentStatus(str, Enum):
    DRAFT = "draft"
    CERTIFIED = "certified"  # met the acceptance threshold
    UNCERTIFIED = "uncertified"  # evaluated, but below threshold


class EvalCategory(str, Enum):
    ANSWERABLE = "answerable"
    OUT_OF_SCOPE = "out_of_scope"
    AMBIGUOUS = "ambiguous"
    MULTI_DOCUMENT = "multi_document"
    EDGE_CASE = "edge_case"


class FailureCategory(str, Enum):
    RETRIEVAL_MISS = "retrieval_miss"
    PROMPT_DEFECT = "prompt_defect"
    HALLUCINATION = "hallucination"
    WRONG_REFUSAL = "wrong_refusal"
