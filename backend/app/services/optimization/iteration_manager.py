"""Pure decision rules of the critic–optimizer loop (unit-tested without an LLM).

Stopping rules, checked in this order before each iteration:
  no failures                     -> no_failures
  accepted (see ``accepted``)     -> acceptance_reached
  3 iterations done               -> max_iterations
  not enough LLM budget left      -> budget_exhausted
  no repair left to try           -> no_applicable_repair
and after each iteration:
  no meaningful improvement       -> no_improvement

The agent's current version after the loop is the *best* evaluated version
(highest pass rate, then mean score), so a regressing iteration never ships.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.schemas.evaluation import EvaluationSummary
from app.schemas.optimization import Diagnosis
from app.services.optimization.failure_classifier import is_safety_critical

MAX_ITERATIONS = 3
MIN_MEAN_IMPROVEMENT = 0.01
ACCEPTANCE_RULE = ("pass rate >= the acceptance target AND no remaining failure classified as hallucination "
                   "or wrong refusal (safety-critical failures block acceptance at any pass rate)")


def accepted(summary: EvaluationSummary, diagnoses: list[Diagnosis]) -> bool:
    return summary.pass_rate >= summary.acceptance_pass_rate and not any(is_safety_critical(d) for d in diagnoses)


@dataclass(frozen=True)
class Comparison:
    newly_passing: list[str]
    newly_failing: list[str]
    remaining_failures: list[str]
    case_scores: dict[str, list[float]]


def compare(before: dict[str, tuple[bool, float]], after: dict[str, tuple[bool, float]]) -> Comparison:
    """Per-case pass/score before and after an iteration. Regressions are reported, never hidden."""
    keys = sorted(after)
    return Comparison(
        newly_passing=[k for k in keys if after[k][0] and not before.get(k, (False, 0.0))[0]],
        newly_failing=[k for k in keys if not after[k][0] and before.get(k, (False, 0.0))[0]],
        remaining_failures=[k for k in keys if not after[k][0] and not before.get(k, (True, 0.0))[0]],
        case_scores={k: [before.get(k, (False, 0.0))[1], after[k][1]] for k in keys},
    )


def improved(before: EvaluationSummary, after: EvaluationSummary) -> bool:
    """Meaningful improvement: more cases pass, or the same cases pass with a clearly higher mean score."""
    if after.passed > before.passed:
        return True
    return after.passed == before.passed and after.mean_score >= before.mean_score + MIN_MEAN_IMPROVEMENT


def better(a: EvaluationSummary, b: EvaluationSummary) -> bool:
    """Is ``a`` a better agent than ``b``? Pass count first, then mean score."""
    return (a.passed, a.mean_score) > (b.passed, b.mean_score)


def calls_needed(case_count: int, failures: int) -> int:
    """Upper estimate of LLM calls for one iteration: critic + one answer and one judge call per case."""
    return failures + 2 * case_count
