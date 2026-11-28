"""Importing this package registers every ORM model on ``Base.metadata``."""

from app.models.agent import Agent, AgentVersion
from app.models.document import Document
from app.models.evaluation import EvaluationCase, EvaluationResult
from app.models.factory_run import FactoryRun, RunEvent, RunStage
from app.models.iteration import OptimizationIteration

__all__ = [
    "Agent",
    "AgentVersion",
    "Document",
    "EvaluationCase",
    "EvaluationResult",
    "FactoryRun",
    "OptimizationIteration",
    "RunEvent",
    "RunStage",
]
