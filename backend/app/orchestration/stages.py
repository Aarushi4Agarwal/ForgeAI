"""Canonical definition of the nine factory stages (order matters)."""

from dataclasses import dataclass

from app.models.enums import StageKey


@dataclass(frozen=True)
class StageDefinition:
    key: StageKey
    number: int
    title: str
    description: str


STAGES: tuple[StageDefinition, ...] = (
    StageDefinition(StageKey.DOCUMENT_INSPECTION, 1, "Document Inspection",
                    "Extract, chunk and index the uploaded knowledge documents."),
    StageDefinition(StageKey.REQUIREMENTS_ANALYSIS, 2, "Requirements Analysis",
                    "Interview the requester and build the structured requirements."),
    StageDefinition(StageKey.GROUNDABILITY_VALIDATION, 3, "Groundability Validation",
                    "Check every required topic against retrieved document evidence."),
    StageDefinition(StageKey.AGENT_GENERATION, 4, "Agent Generation",
                    "Generate the declarative agent definition and select tools."),
    StageDefinition(StageKey.EVALUATION_GENERATION, 5, "Evaluation Generation",
                    "Generate a validated evaluation dataset from the documents."),
    StageDefinition(StageKey.AUTOMATED_EVALUATION, 6, "Automated Evaluation",
                    "Run the agent on every case and judge each response."),
    StageDefinition(StageKey.FAILURE_DIAGNOSIS, 7, "Failure Diagnosis",
                    "Classify the root cause of every failed case."),
    StageDefinition(StageKey.TARGETED_OPTIMIZATION, 8, "Targeted Optimization",
                    "Apply targeted fixes and re-evaluate (maximum three iterations)."),
    StageDefinition(StageKey.FINAL_CERTIFICATION, 9, "Final Certification",
                    "Compute the final scorecard and write the quality report."),
)

STAGE_BY_KEY: dict[StageKey, StageDefinition] = {stage.key: stage for stage in STAGES}
